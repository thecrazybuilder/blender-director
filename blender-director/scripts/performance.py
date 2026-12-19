"""Seekable reactions, impact offsets and directional performance checks.

Lengths are in metres, angles in radians. No Blender dependency except review_rig.
"""
from bisect import bisect_right
from dataclasses import dataclass
from math import acos, exp, hypot, isfinite, pi, sin, sqrt

from acting_detail import _add, _ease, _rotate


def _vector(values):
    v = tuple(float(x) for x in values)
    if len(v) != 3 or not all(map(isfinite, v)):
        raise ValueError('Expected three finite coordinates')
    return v


def _scale(v, k):
    return tuple(x*k for x in v)


def _unit(v):
    v = _vector(v)
    size = hypot(*v)
    if not size or not isfinite(size):
        raise ValueError('Supply a nonzero direction')
    return tuple(x/size for x in v)


def _dot(a, b):
    return sum(x*y for x, y in zip(a, b))


def _time(frame, fps):
    if not (isfinite(frame) and isfinite(fps) and fps > 0):
        raise ValueError('Use a finite frame and positive fps')


def _spring(t, omega, damping):
    """Damped displacement from unit initial velocity at t=0."""
    if t <= 0:
        return 0.
    decay = t*omega*damping
    if decay >= 9:
        return 0.
    freq = omega*sqrt(1-damping*damping)
    envelope = exp(-decay)*_ease((9-decay)/2)
    return envelope*(sin(freq*t)/freq if freq else t)


@dataclass(frozen=True)
class Impact:
    """Damped recoil on a local mount. Impulse is in N s, mass in kg, frequency in Hz."""
    frame: int
    impulse: tuple
    mass: float
    frequency: float = 2.
    damping: float = .7

    def __post_init__(self):
        object.__setattr__(self, 'impulse', _vector(self.impulse))
        if type(self.frame) is not int or not (0 < self.mass < float('inf')
                and 0 < self.frequency < float('inf') and 0 < self.damping <= 1):
            raise ValueError('Use a whole frame, positive mass and frequency, and damping in (0, 1]')

    def sample(self, frame, fps):
        """Offset from an animated base transform, in the same axes as impulse."""
        _time(frame, fps)
        response = _spring((frame-self.frame)/fps, 2*pi*self.frequency, self.damping)
        return _scale(self.impulse, response/self.mass)

    @classmethod
    def from_contact(cls, frame, relative_velocity, normal, mass, *,
                     other_mass=None, restitution=.2, frequency=2., damping=.7):
        """Normal impulse for a frictionless contact, followed by damped recoil.

        The normal points into the receiver. Relative velocity = receiver minus
        other, in m/s. A missing other_mass denotes an immovable support.
        """
        if not 0 <= restitution <= 1 or not 0 < mass < float('inf'):
            raise ValueError('Use restitution in [0, 1] and positive mass')
        if other_mass is not None and not 0 < other_mass < float('inf'):
            raise ValueError('Use positive other_mass or omit it for a fixed support')
        axis = _unit(normal)
        closing = max(0., -_dot(_vector(relative_velocity), axis))
        inverse_mass = 1/mass + (0 if other_mass is None else 1/other_mass)
        impulse = (1+restitution)*closing/inverse_mass
        return cls(frame, _scale(axis, impulse), mass, frequency, damping)


@dataclass(frozen=True)
class _Shape:
    # Local hips (toward lead side, back, up). Shoulder and wrist values are
    # relative to the moving chest and shoulder, respectively.
    hips: tuple
    lean: float
    twist: float
    shoulder: float
    nod: float
    swing: float
    peak: float
    recovery: float
    damping: float = 0.


# Ordinary transitions use eased approach and release. Impact profiles specify
# seconds to peak and a damping ratio, with recovery determined by the spring.
_SHAPES = {
    'yield':   _Shape((.018, .024,-.060), .145, .03,-.024, .205, .13, .54, .72),
    'lift':    _Shape((.020,-.021, .008),-.045, .06, .021,-.105,-.32, .46, .55),
    'listen':  _Shape((.030,-.024,-.009), .084, .12,-.004, .036,-.05, .34, .48),
    'brace':   _Shape((.034,-.019,-.052), .112, .09, .016,-.045,-.41, .26, .42),
    'catch':   _Shape((.028, .073,-.084), .123, .21,-.017, .103, .22, .158, 0, .77),
    'deflect': _Shape((.043, .016,-.017),-.017, .29, .017,-.025,-.18, .084, 0, .61),
    'land':    _Shape((.006,-.016,-.115), .228, .02,-.026, .126, .35, .128, 0, .85),
}


@dataclass(frozen=True)
class Beat:
    """A deliberate action starts on frame. An impact starts exactly at contact."""
    frame: int
    intent: str
    side: str = 'left'
    strength: float = 1.
    hold: float = 0.
    stretch: float = 1.

    def __post_init__(self):
        if type(self.frame) is not int or self.intent not in _SHAPES:
            raise ValueError(f'Use a whole frame and one of {tuple(_SHAPES)}')
        if self.side not in ('left', 'right') or not 0 <= self.strength <= 1:
            raise ValueError('Choose a lead side and strength in [0, 1]')
        if not 0 < self.stretch < float('inf') or not 0 <= self.hold < float('inf'):
            raise ValueError('Use a positive time stretch and nonnegative hold in seconds')
        if self.hold and _SHAPES[self.intent].damping:
            raise ValueError('Use a brace to hold against a load after an impact')

    def _weight(self, t):
        shape = _SHAPES[self.intent]
        if t <= 0:
            return 0.
        if shape.damping:
            # Pick omega so the first extremum lands at the authored peak.
            z = shape.damping
            omega = acos(z)/(shape.peak*sqrt(1-z*z))
            value = _spring(t, omega, z)/_spring(shape.peak, omega, z)
        else:
            remaining = shape.peak + self.hold/self.stretch + shape.recovery - t
            value = _ease(t/shape.peak)*_ease(remaining/shape.recovery)
        return value*self.strength


def _socket(pose, idx):
    """Mirror Human.pose attachment points so an idle arm follows its shoulder."""
    yaw = pose.get('yaw', 0.)
    lean, tilt, twist = pose.get('lean', .035), pose.get('tilt', 0.), pose.get('twist', 0.)
    low = pose.get('spine_lean')
    turn = pose.get('spine_twist')
    rib = _rotate((0, 0, .245), yaw+(.4*twist if turn is None else turn),
                  .44*lean if low is None else low, .56*tilt+.2*pose.get('hip_roll', 0.))
    offset = pose.get('shoulders', ((0, 0, 0),)*2)[idx]
    local = _add(((1-2*idx)*.208, 0, .19), offset)
    return _add(_add(pose.get('hips', (0, 0, .91)), rib), _rotate(local, yaw+twist, lean, tilt))


class Performance:
    """Layer an authored set of body beats over a Take or an actors.Human pose."""
    def __init__(self, beats):
        self.beats = tuple(sorted(beats, key=lambda b: b.frame))
        self.frames = tuple(b.frame for b in self.beats)
        # The slowest spring decays in < 1.5 s. Include channel delays and holds.
        self.window = max((2*b.stretch+b.hold for b in self.beats), default=0.)

    def apply(self, pose, frame, fps, *, pinned=()):
        """Return new pose kwargs. Preserve sole targets and named world-space wrists."""
        _time(frame, fps)
        pinned = set(pinned)
        if not pinned <= {'left', 'right'} or any(pose.get(k+'_hand') is None for k in pinned):
            raise ValueError('Pinned wrists require explicit left or right hand targets')
        out = dict(pose)
        start = bisect_right(self.frames, frame-self.window*fps)
        active = False
        swings = [0., 0.]
        for beat in self.beats[start:bisect_right(self.frames, frame)]:
            shape = _SHAPES[beat.intent]
            sign = 1 if beat.side == 'left' else -1
            t = (frame-beat.frame)/(fps*beat.stretch)
            # A deliberate change of thought starts at the head. A shock travels
            # from the contact into the body, later reaching the head and hands.
            lag = .037 if shape.damping else .067
            head = beat._weight(t-3*lag if shape.damping else t)
            waist = beat._weight(t if shape.damping else t-lag)
            spine, chest = beat._weight(t-1.5*lag), beat._weight(t-2*lag)
            x, y, z = shape.hips
            dz = z*waist
            if beat.intent == 'lift':
                # Bend vertically first, then shift toward the load.
                dz -= .040*beat.strength*_ease(t/.12)*_ease((.31-t)/.19)
            active |= any((head, waist, spine, chest, dz))
            hips = out.get('hips', (0, 0, .91))
            yaw = out.get('yaw', 0.)
            out['hips'] = _add(hips, _rotate((sign*x*waist, y*waist, dz), yaw))
            out['hip_roll'] = out.get('hip_roll', 0.)+sign*x*waist
            lean, twist = out.get('lean', .035), out.get('twist', 0.)
            low, turn = out.get('spine_lean'), out.get('spine_twist')
            out['spine_lean'] = (.44*lean if low is None else low)+.55*shape.lean*spine
            out['spine_twist'] = (.4*twist if turn is None else turn)+.46*sign*shape.twist*spine
            out['lean'] = lean+shape.lean*chest
            out['twist'] = twist+sign*shape.twist*chest
            out['head_nod'] = out.get('head_nod', 0.)+shape.nod*head
            offsets = list(out.get('shoulders', ((0, 0, 0),)*2))
            for idx, hand in enumerate(('left','right')):
                lead = hand == beat.side
                delay = 2.25 if lead else 2.9
                amount = beat._weight(t-delay*lag)*(1. if lead else .74)
                active |= bool(amount)
                offsets[idx] = _add(offsets[idx], (0, -.32*shape.lean*amount, shape.shoulder*amount))
                swings[idx] += shape.swing*beat._weight(t-(delay+1)*lag)*(1. if lead else .8)
            out['shoulders'] = tuple(offsets)
        if not active and not any(swings):
            return dict(pose)
        yaw = pose.get('yaw', 0.)
        for idx, side in enumerate(('left', 'right')):
            # Materialize implicit sole positions before moving the pelvis.
            if pose.get(side+'_foot') is None:
                x, y, _ = pose.get('hips', (0, 0, .91))
                out[side+'_foot'] = _add((x, y, 0), _rotate(((1-2*idx)*.124, 0, 0), yaw))
            if side in pinned:
                continue
            hand = pose.get(side+'_hand')
            arm = ((1-2*idx)*.082, -.117, -.507)
            if hand is not None:
                arm = _rotate(_add(hand, _scale(_socket(pose, idx), -1)), -yaw)
            out[side+'_hand'] = _add(_socket(out, idx), _rotate(arm, yaw, swings[idx]))
        return out


def review_motion(samples, direction=(0, 0, -1), min_travel=.01, measure='end'):
    """Project each landmark onto an intended direction. Input is (frame, {name: xyz})."""
    axis = _unit(direction)
    if measure not in ('end', 'peak') or not 0 < min_travel < float('inf'):
        raise ValueError('Use measure=end or peak and positive min_travel in metres')
    first = last = None
    landmarks = {}
    count = 0
    for frame, sites in samples:
        if type(frame) is not int or (last is not None and frame <= last):
            raise ValueError('Use increasing whole frame numbers')
        if first is None:
            if not sites or any(not isinstance(k, str) or not k for k in sites):
                raise ValueError('Supply named landmarks')
            first = frame
            base = {k: _dot(_vector(v), axis) for k, v in sites.items()}
        if sites.keys() != base.keys():
            raise ValueError('Use the same landmarks at every frame')
        last = frame
        count += 1
        for name, pos in sites.items():
            delta = _dot(_vector(pos), axis)-base[name]
            row = landmarks.setdefault(name, dict(peak_m=0., peak_frame=first))
            row['net_m'] = delta
            if delta > row['peak_m']:
                row.update(peak_m=delta, peak_frame=frame)
    if count < 2:
        raise ValueError('Need at least two sampled frames')
    failed = []
    for name, row in landmarks.items():
        moved = row['net_m'] if measure == 'end' else row['peak_m']
        row['status'] = 'ok' if moved >= min_travel else (
            'opposite' if row['net_m'] <= -min_travel else 'too_little')
        if row['status'] != 'ok':
            failed.append(name)
    return dict(range=[first, last], samples=count, direction=list(axis),
                measure=measure, min_travel=float(min_travel), landmarks=landmarks, failed=failed)


def review_rig(rig, first, last, *, landmarks=('pelvis', 'head', 'upper_arm.L', 'upper_arm.R'),
               **options):
    """Check evaluated bone heads over an inclusive interval in the active scene."""
    import bpy
    scene = bpy.context.scene
    landmarks = tuple(landmarks)
    if not scene.frame_start <= first < last <= scene.frame_end:
        raise ValueError('Choose at least two frames inside this scene')
    def samples():
        for frame in range(first, last+1):
            scene.frame_set(frame)
            arm = rig.evaluated_get(bpy.context.evaluated_depsgraph_get())
            scale = scene.unit_settings.scale_length or 1.
            yield frame, {k: _scale(arm.matrix_world @ arm.pose.bones[k].head, scale)
                          for k in landmarks}
    previous = scene.frame_current, scene.frame_subframe
    try:
        return review_motion(samples(), **options)
    finally:
        scene.frame_set(previous[0], subframe=previous[1])
