"""Transfer measured landmark changes to editable controls and check a staged take.

Coordinates are image pixels from the top left, or world XYZ. Time is in seconds.
No assumptions about anatomy, bone names, style or camera motion.
"""
from bisect import bisect_left
from math import atan2, dist, hypot, isfinite, sqrt
import json
from pathlib import Path


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _point(p, length):
    if len(p) != length or not all(_number(x) for x in p):
        raise ValueError(f"Expected {length} finite coordinates")
    return tuple(p)


def _subtract(p, q):
    return tuple(a-b for a, b in zip(p, q))


class Timing:
    """Map observed source events to a take, anchored at a chosen story moment."""

    def __init__(self, events, *, fps, anchor, frame, speed=1.):
        if (not isinstance(events, dict) or len(events)<2 or anchor not in events
                or any(not isinstance(k,str) or not k.strip() or not _number(v) or v<0
                       for k,v in events.items()) or len(set(events.values()))<2):
            raise ValueError("Choose an observed anchor and at least two distinct event times in seconds")
        if not _number(frame) or not all(_number(v) and v>0 for v in (fps,speed)):
            raise ValueError("Use a finite anchor frame and positive fps and speed")
        self.fps = fps
        self.frames = {name:frame+(t-events[anchor])*fps/speed for name,t in events.items()}

    def progress(self, frame, first, last):
        """Clamped phase for a controller. The animator chooses spacing within the interval."""
        a,b = self.frames[first], self.frames[last]
        if b <= a or not _number(frame):
            raise ValueError("Choose a finite frame and a forward event interval")
        return min(1., max(0., (frame-a)/(b-a)))

    def compare(self, observed, *, tolerance=1.):
        """Compare independently observed draft event frames. Missing events count as failures."""
        if (not isinstance(observed,dict) or set(observed)-self.frames.keys()
                or not all(_number(x) for x in observed.values())
                or not _number(tolerance) or tolerance<0):
            raise ValueError("Use known event names, finite draft frames and a nonnegative tolerance")
        errors = {k:observed[k]-f if k in observed else None for k,f in self.frames.items()}
        return dict(expected=dict(self.frames), lag_frames=errors,
                    failed=[k for k,e in errors.items() if e is None or abs(e)>tolerance+1e-7])


class Guide:
    """Sample a single uncut performance. Never extrapolate or fill missing observations."""

    def __init__(self, track, *, fps=24, start=1, scale=1., speed=1., axes=None, mirror=False, stabilize=None):
        if not all(_number(v) and v > 0 for v in (fps, scale, speed)) or not _number(start):
            raise ValueError("Use positive fps, scale and speed, and a finite start frame")
        if type(mirror) is not bool:
            raise ValueError("mirror must be true or false")
        self.fps, self.start, self.scale, self.speed = fps, start, scale, speed
        self.mirror = mirror
        self.stabilize = stabilize
        self.space = track.get("space")
        if self.space not in ("image", "world"):
            raise ValueError("Track space must be image or world")
        self.image = self.space == "image"
        self.axes = axes if axes is not None else ("XZ" if self.image else "XYZ")
        dims = 2 if self.image else 3
        if (not isinstance(self.axes, str) or len(self.axes) != dims or
                len(set(self.axes)) != dims or set(self.axes) - set("XYZ")):
            raise ValueError("Choose distinct destination axes for each source coordinate")
        self.indices = tuple("XYZ".index(c) for c in self.axes)
        self.times, self.rows, self.missing = [], [], {}
        for row in track["samples"]:
            t, pts = row["t"], row["points"]
            if (not _number(t) or (self.times and t <= self.times[-1]) or
                    not isinstance(pts, dict) or any(not isinstance(k, str) or not k for k in pts)):
                raise ValueError("Supply ordered times and named points")
            if self.rows:
                for name in self.rows[-1].keys() - pts.keys():
                    self.missing.setdefault(name, len(self.times))
            self.times.append(t)
            self.rows.append({k: _point(p, dims) for k, p in pts.items()})
        if len(self.times) < 2 or self.times[0] != 0:
            raise ValueError("Need at least two samples beginning at t=0")
        self.end = self.frame(self.times[-1])

    @classmethod
    def load(cls, path, **options):
        return cls(json.loads(Path(path).read_text()), **options)

    def frame(self, seconds):
        """Map an observed event (seconds since track start) to a fractional scene frame."""
        return self.start + seconds*self.fps/self.speed

    def _at(self, name, i):
        if name in self.missing and i >= self.missing[name]:
            t = self.times[self.missing[name]]
            raise ValueError(f"Missing {name!r} at {t:g}s. Trim or reseed the track.")
        try:
            return self.rows[i][name]
        except KeyError:
            raise ValueError(f"Missing {name!r} at {self.times[i]:g}s. Trim or reseed the track.") from None

    def point(self, name, frame):
        """Interpolate in the original coordinate system, including nonuniform observations."""
        t = (frame-self.start)*self.speed/self.fps
        if not isfinite(t) or t < -1e-7 or t > self.times[-1]+1e-7:
            raise ValueError(f"Frame {frame} outside reference range {self.start} to {self.end}")
        i = bisect_left(self.times, t)
        if i and t-self.times[i-1] < 1e-7:
            return self._at(name, i-1)
        b = self._at(name, i)
        if not i or self.times[i]-t < 1e-7:
            return b
        a = self._at(name, i-1)
        k = (t-self.times[i-1])/(self.times[i]-self.times[i-1])
        return tuple(x+(y-x)*k for x, y in zip(a, b))

    def offset(self, name, frame, *, relative_to=None, gain=1.):
        """Reference displacement since the first observation, mapped to a 3D plane or volume."""
        if not _number(gain):
            raise ValueError("Use a finite gain")
        delta = _subtract(self.point(name, frame), self._at(name, 0))
        if relative_to is None:
            relative_to = self.stabilize
        if relative_to is not None:
            delta = _subtract(delta, _subtract(self.point(relative_to, frame), self._at(relative_to, 0)))
        result = [0., 0., 0.]
        for j, axis in enumerate(self.indices):
            sign = -1 if (j == 0 and self.mirror) or (j == 1 and self.image) else 1
            result[axis] = sign*delta[j]*self.scale*gain
        return tuple(result)

    def place(self, name, frame, rest, **adjustments):
        """Move a control from its own starting point, retaining authored depth."""
        return tuple(a+b for a,b in zip(_point(rest, 3), self.offset(name, frame, **adjustments)))

    def turn(self, pivot, tip, frame):
        """Signed shortest angle change in radians in the guide's first two axes."""
        def vector(f):
            x, y = _subtract(self.point(tip, f), self.point(pivot, f))[:2]
            if hypot(x, y) < 1e-9:
                raise ValueError("Need two distinct points to measure rotation")
            return (-x if self.mirror else x, -y if self.image else y)
        x, y = vector(self.start)
        u, v = vector(frame)
        return atan2(x*v-y*u, x*u+y*v)

    def compare(self, samples, *, tolerance, gains=None):
        """Check measured travel on the observed axes. Actual landmarks are world XYZ in metres."""
        if not _number(tolerance) or tolerance < 0:
            raise ValueError("Use a nonnegative error tolerance in metres")
        if len(samples) < 2 or samples[0][0] != self.start:
            raise ValueError("Start the audit at the guide's first frame and include at least two frames")
        first = samples[0][1]
        gains = {} if gains is None else gains
        if not first or not isinstance(gains, dict) or set(gains)-set(first):
            raise ValueError("Specify targets and only change gains on those targets")
        if any(sites.keys() != first.keys() for _,sites in samples):
            raise ValueError("Use consistent landmark names in each sample")
        if any(b[0] <= a[0] for a,b in zip(samples, samples[1:])):
            raise ValueError("Use increasing frames")
        result = {}
        for name, base in first.items():
            total = 0.
            worst = ref_peak = scene_peak = -1.
            for frame, sites in samples:
                expected = self.offset(name, frame, gain=gains.get(name, 1.))
                actual = _subtract(_point(sites[name], 3), _point(base, 3))
                actual = tuple(x if i in self.indices else 0. for i,x in enumerate(actual))
                err = dist(actual, expected)
                total += err*err
                if err > worst:
                    worst, worst_frame = err, frame
                if hypot(*expected) > ref_peak:
                    ref_peak, ref_at = hypot(*expected), frame
                if hypot(*actual) > scene_peak:
                    scene_peak, scene_at = hypot(*actual), frame
            result[name] = dict(rms_m=sqrt(total/len(samples)), worst_m=worst, frame=worst_frame,
                                expected_peak_m=ref_peak, actual_peak_m=scene_peak,
                                peak_lag_frames=scene_at-ref_at if min(ref_peak, scene_peak)>1e-7 else None)
        return dict(axes=self.axes, tolerance_m=tolerance, landmarks=result,
                    failed=[k for k,v in result.items() if v["worst_m"] > tolerance+1e-7])
