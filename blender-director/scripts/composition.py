"""Camera checks for authored points and polylines. No render or Blender import needed."""
from bisect import bisect_right
from dataclasses import dataclass
from math import dist, isfinite
from typing import Callable


TYPES = ('screen_contact', 'framing', 'tangency')
MAX_RUNS = 64


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(x):
    return max(0., min(x, 1.))


def segment_distance(a, b, c, d):
    """Minimum distance of closed segments AB and CD, in either 2D or 3D."""
    u = tuple(y - x for x, y in zip(a, b))
    v = tuple(y - x for x, y in zip(c, d))
    w = tuple(x - y for x, y in zip(a, c))
    uu, uv, vv = _dot(u, u), _dot(u, v), _dot(v, v)
    uw, vw = _dot(u, w), _dot(v, w)
    # Minimize |w + s*u - t*v|. Refit s along the edge if t lands outside CD.
    det = uu * vv - uv * uv
    s = _unit((uv * vw - vv * uw) / det) if det > 1e-14 * uu * vv else 0.
    t = (uv * s + vw) / vv if vv else 0.
    if not vv or t < 0 or t > 1:
        t = _unit(t)
        s = _unit((uv * t - uw) / uu) if uu else 0.
    return dist([x + s * dx for x, dx in zip(a, u)], [x + t * dx for x, dx in zip(c, v)])


def _segments(points):
    if len(points) == 1:
        return [(points[0], points[0])]
    return list(zip(points, points[1:]))


def _gap(a, b):
    return min(segment_distance(p, q, r, s) for p, q in a for r, s in b)


@dataclass(frozen=True)
class View:
    """project(point) returns homogeneous (u*w, v*w, positive depth, w)."""
    project: Callable
    near: float
    far: float
    aspect: float
    metres: float = 1.

    def visible(self, points):
        """Clip before dividing by w, retaining crossings with both ends off screen."""
        result = []
        for a, b in _segments(points):
            def planes(p):
                x, y, z, w = p
                return x, w - x, y, w - y, z - self.near, self.far - z

            lo, hi = 0., 1.
            for p, q in zip(planes(a), planes(b)):
                if p < 0 and q < 0:
                    break
                if p < 0:
                    lo = max(lo, p / (p - q))
                if q < 0:
                    hi = min(hi, p / (p - q))
            else:
                if lo <= hi:
                    def screen(t):
                        x, y, _, w = (u + t * (v - u) for u, v in zip(a, b))
                        return self.aspect * x / w, y / w
                    result.append((screen(lo), screen(hi)))
        return result


def blender_view(scene, camera):
    """Use the evaluated Blender view frame, including lens shift and pixel aspect."""
    if camera.type != 'CAMERA' or camera.data.type not in ('ORTHO', 'PERSP'):
        raise ValueError('Screen checks require an orthographic or perspective camera')
    if scene.render.use_border or scene.render.use_multiview:
        raise ValueError('Screen checks require a single uncropped camera view')
    data = camera.data
    inv = camera.matrix_world.normalized().inverted()
    perspective = data.type == 'PERSP'
    frame = data.view_frame(scene=scene)
    if perspective:
        frame = [p / -p.z for p in frame]
    left, right = min(p.x for p in frame), max(p.x for p in frame)
    bottom, top = min(p.y for p in frame), max(p.y for p in frame)

    def project(point):
        x, y, z = inv @ point
        w = -z if perspective else 1.
        return (x - left * w) / (right - left), (y - bottom * w) / (top - bottom), -z, w

    return View(project, data.clip_start, data.clip_end, (right - left) / (top - bottom),
                scene.unit_settings.scale_length or 1.)


def _number(value, key):
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError(f'{key} must be a finite nonnegative number')
    return value


class Check:
    """Accumulate camera-specific runs without joining evidence across edits."""

    def __init__(self, rule, cuts=()):
        kind = rule['type']
        if kind not in TYPES:
            raise ValueError(f'Unknown camera check {kind}')
        self.kind = kind
        cuts = tuple(cuts)
        if any(type(f) is not int for f in cuts):
            raise ValueError('Cuts must be integer frame numbers')
        self.allow = rule.get('allow', [])
        for window in self.allow:
            if (not isinstance(window, (list, tuple)) or len(window) != 2 or
                    any(type(f) is not int for f in window) or window[0] > window[1]):
                raise ValueError('Each allow window needs inclusive first and last frames')
        self.boundaries = sorted(set(cuts).union(lo for lo, hi in self.allow))
        self.minimum = rule.get('min_samples', 1)
        if type(self.minimum) is not int or self.minimum <= 0:
            raise ValueError('min_samples must be a positive integer')
        if kind == 'framing':
            self.margin = _number(rule.get('margin', .03), 'margin')
            if self.margin >= .5:
                raise ValueError('Use margin below 0.5')
            self.width = _number(rule.get('min_width', 0.), 'min_width')
            self.height = _number(rule.get('min_height', 0.), 'min_height')
            if max(self.width, self.height) > 1 - 2 * self.margin:
                raise ValueError('Requested framing cannot fit inside the margins')
        else:
            for key in ('a', 'b'):
                if isinstance(rule.get(key), dict) and rule[key].get('bounds'):
                    raise ValueError('Use a point or polyline for proximity checks')
            self.clearance = _number(rule.get('clearance', .01), 'clearance')
            self.gap_m = _number(rule.get('gap_m', .03), 'gap_m')
        self.pending = None
        self.previous = None
        self.report = dict(type=kind, sampled=0, allowed=0, offscreen=0, failed=0,
                           worst=None, frame=None, minima={}, run_count=0, runs=[])
        if 'name' in rule:
            self.report['name'] = rule['name']

    def _minimum(self, key, value):
        metrics = self.report['minima']
        value = round(value, 6)
        if key not in metrics or metrics[key]['value'] > value:
            metrics[key] = dict(value=value, frame=self.previous)

    def _framing(self, view, pts):
        if any(not view.near <= p[2] <= view.far for p in pts):
            return 1., dict(reason='depth_clip')
        xs = [x / w for x, y, z, w in pts]
        ys = [y / w for x, y, z, w in pts]
        edge = min(min(xs), min(ys), 1 - max(xs), 1 - max(ys))
        width, height = max(xs) - min(xs), max(ys) - min(ys)
        self._minimum('margin', edge)
        self._minimum('width', width)
        self._minimum('height', height)
        severity, reason = max((self.margin - edge, 'edge'),
                               (self.width - width, 'too_narrow'),
                               (self.height - height, 'too_short'))
        # Single-precision camera transforms can put a marker just outside a fitted edge.
        if severity > 1e-6:
            return severity, dict(reason=reason, margin=round(edge, 6),
                                  width=round(width, 6), height=round(height, 6))

    def _measure(self, view, a, b):
        def project(points):
            if not points:
                raise ValueError('Camera checks need at least one point per feature')
            result = [view.project(p) for p in points]
            if not all(isfinite(x) for p in result for x in p):
                raise ValueError('Nonfinite camera projection')
            return result

        pa = project(a)
        if self.kind == 'framing':
            return self._framing(view, pa)
        va, vb = view.visible(pa), view.visible(project(b))
        if not va or not vb:
            self.report['offscreen'] += 1
            return None
        distance = _gap(va, vb)
        self._minimum('screen_gap', distance)
        if distance > self.clearance + 1e-8:
            return None
        detail = dict(screen_gap=round(distance, 6))
        if self.kind == 'tangency':
            return max(0., self.clearance - distance), detail
        gap = view.metres * _gap(_segments(a), _segments(b))
        if gap > self.gap_m:
            return gap, dict(detail, gap_m=round(gap, 6))

    def _flush(self):
        run, self.pending = self.pending, None
        if not run or run['samples'] < self.minimum:
            return
        r = self.report
        r['failed'] += run['samples']
        r['run_count'] += 1
        if r['worst'] is None or run['worst'] > r['worst']:
            r.update(worst=run['worst'], frame=run['frame'])
        # Bound reports for very long sequences, keeping the strongest windows.
        runs = r['runs']
        runs.append(run)
        if len(runs) > MAX_RUNS:
            runs.sort(key=lambda item: -item['worst'])
            runs.pop()

    def sample(self, frame, camera, view, a, b=None):
        if self.previous is not None:
            if frame <= self.previous:
                raise ValueError('Sample frames in increasing order')
            next_boundary = bisect_right(self.boundaries, self.previous)
            if ((next_boundary < len(self.boundaries) and self.boundaries[next_boundary] <= frame)
                    or (self.pending and self.pending['camera'] != camera)):
                self._flush()
        self.previous = frame
        self.report['sampled'] += 1
        if any(lo <= frame <= hi for lo, hi in self.allow):
            self.report['allowed'] += 1
            self._flush()
            return
        finding = self._measure(view, a, b)
        if finding is None:
            self._flush()
            return
        severity, detail = finding
        if not self.pending:
            self.pending = dict(first=frame, camera=camera, samples=0, worst=None)
        run = self.pending
        run.update(last=frame, samples=run['samples'] + 1)
        if run['worst'] is None or severity > run['worst']:
            run.update(frame=frame, worst=round(severity, 6), evidence=detail)

    def result(self):
        self._flush()
        self.report['runs'].sort(key=lambda item: item['first'])
        return self.report
