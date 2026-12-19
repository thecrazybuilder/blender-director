"""Cue-driven standing performance for actors.Human. Sampling needs only Python."""
from bisect import bisect_right
from dataclasses import dataclass
from math import cos, sin, pi, isfinite, tan
from random import Random


# Left and right brows, furrow, frown, head tilt, chest lean, shoulder height.
# Keep the mouth's speaking channels available for beats.speak or hand keys.
MOODS = {
    'neutral':   (.06, .02, .12, .46,  .012, .030, .000),
    'curious':   (.73, .32, .10, .36, -.120, .096, .006),
    'skeptical': (.62,-.22, .63, .67,  .133,-.024, .004),
    'concerned': (.37, .51, .58, .85, -.071, .060, .013),
    'surprised': (.91, .78, .00, .53, -.037,-.065, .020),
    'warm':      (.30, .15, .00, .04,  .078, .044,-.005),
    'angry':     (-.36,-.32,.98, .90,  .016, .111, .010),
}


@dataclass(frozen=True)
class Cue:
    """A new thought begins at frame. Turn and pitch are in radians."""
    frame: int
    mood: str = 'neutral'
    turn: float = 0.0        # positive toward the performer's left
    pitch: float = 0.0       # positive up
    gesture: str = 'none'
    strength: float = 1.0    # gesture only

    def __post_init__(self):
        if type(self.frame) is not int:
            raise ValueError('Use whole frames')
        if self.mood not in MOODS:
            raise ValueError(f'Choose a mood from {tuple(MOODS)}')
        if not -1.15 <= self.turn <= 1.15 or not -.45 <= self.pitch <= .40:
            raise ValueError('Turn the stance for a larger change of direction')
        if self.gesture not in ('none', 'nod', 'shake', 'shrug', 'offer'):
            raise ValueError('Choose none, nod, shake, shrug or offer')
        if not 0 <= self.strength <= 1:
            raise ValueError('Use gesture strength in 0..1')


def _ease(t):
    t = min(1., max(0., t))
    return t*t*(3 - 2*t)


def _pulse(t, start, peak, end):
    """Rise, then settle. The two halves can take different lengths of time."""
    return _ease((t-start)/(peak-start)) * _ease((end-t)/(end-peak))


def _rotate(v, yaw, lean=0., tilt=0.):
    """Same Rz @ Rx @ Ry order as Human.pose, without importing Blender."""
    x, y, z = v
    x, z = x*cos(tilt)+z*sin(tilt), z*cos(tilt)-x*sin(tilt)
    y, z = y*cos(lean)-z*sin(lean), z*cos(lean)+y*sin(lean)
    return (x*cos(yaw)-y*sin(yaw), x*sin(yaw)+y*cos(yaw), z)


def _add(a, b):
    return tuple(x+y for x, y in zip(a, b))


class Take:
    """Play cues on a continuous timeline. First cue defines the resting state."""

    def __init__(self, cues, *, fps=24, yaw=0., seed=0, side='right', blinks=None,
                 performance=None):
        self.cues = tuple(cues)
        if not self.cues or not all(isinstance(c, Cue) for c in self.cues):
            raise ValueError('Supply at least one Cue')
        self.frames = tuple(c.frame for c in self.cues)
        if any(b <= a for a, b in zip(self.frames, self.frames[1:])):
            raise ValueError('Cues must be in strictly increasing frame order')
        if not isfinite(fps) or fps <= 0 or not isfinite(yaw):
            raise ValueError('Use positive fps and a finite stance heading')
        if side not in ('left', 'right') or type(seed) is not int:
            raise ValueError('Choose left or right and an integer seed')
        self.fps, self.yaw, self.seed = fps, yaw, seed
        self.performance = performance
        self.lead = 1 if side == 'left' else -1
        self.states = [(c.turn, c.pitch, *MOODS[c.mood]) for c in self.cues]
        self.blinks = None if blinks is None else tuple(blinks)
        if self.blinks is not None and (any(type(f) is not int for f in self.blinks)
                or any(b <= a for a, b in zip(self.blinks, self.blinks[1:]))):
            raise ValueError('Blinks require increasing whole frames')
        rng = Random(seed)
        self.phase = rng.uniform(0, 2*pi)
        self.breath_rate = rng.uniform(1.50, 2.12)
        self.blink_shift = rng.uniform(.25, 3.45)

    def _state(self, frame, delay, duration):
        # Interpolate only cue transitions in progress. Overlapping changes
        # contribute smooth deltas, so a quick correction never snaps to a pose.
        end = frame - delay*self.fps
        span = duration*self.fps
        i = max(1, bisect_right(self.frames, end-span))
        values = self.states[i-1]
        for j in range(i, bisect_right(self.frames, end)):
            amount = _ease((end-self.frames[j])/span)
            values = tuple(x+amount*(b-a) for x, a, b in
                           zip(values, self.states[j-1], self.states[j]))
        return values

    def _blink(self, frame):
        if self.blinks is None:
            # Independent windows allow seeking straight to a late shot. Keep
            # deterministic centers on integer frames even for fractional fps.
            window = (frame/self.fps-self.blink_shift)//3.7
            centers = (round(self.fps*(i*3.7+self.blink_shift+
                                      .83*sin(4.33*i+self.phase)))
                       for i in (window-1, window, window+1))
        else:
            i = bisect_right(self.blinks, frame)
            centers = self.blinks[max(0, i-1):i+1]
        return max((_pulse((frame-f)/self.fps, -.080, 0, .156)
                    for f in centers), default=0.)

    def _gestures(self, frame):
        # A deliberate gesture can overlap the previous one's release.
        active = self.cues[bisect_right(self.frames, frame-1.25*self.fps):
                           bisect_right(self.frames, frame)]
        nod = shake = shrug = offer = shoulder = lean = 0.
        for cue in active:
            t = (frame-cue.frame)/self.fps
            k = cue.strength
            if cue.gesture == 'nod':
                nod += k*(.17*_pulse(t,.05,.22,.46) - .034*_pulse(t,.32,.48,.73))
                lean += k*.038*_pulse(t,.12,.34,.75)
            elif cue.gesture == 'shake':
                shake += k*.155*sin(4*pi*t)*_pulse(t,0,.20,.88)
            elif cue.gesture == 'shrug':
                shrug = max(shrug, k*_pulse(t,.04,.29,.86))
                lean -= k*.044*_pulse(t,.13,.38,.98)
            elif cue.gesture == 'offer':
                shoulder = max(shoulder, k*_pulse(t,.02,.30,.96))
                offer = max(offer, k*_pulse(t,.12,.48,1.22))
                lean += k*.055*_pulse(t,.04,.34,1.07)
        clamp = lambda x, v: min(v, max(-v, x))
        return clamp(nod,.21), clamp(shake,.18), shrug, offer, shoulder, clamp(lean,.07)

    def sample(self, frame):
        """Return (pose kwargs, face kwargs) for an absolute frame, in any order."""
        if not isfinite(frame):
            raise ValueError('Use a finite frame')
        t = frame/self.fps
        phase = self.phase+self.breath_rate*t+.12*sin(1.05*t+self.phase)
        breath = sin(phase)
        eye = self._state(frame, 0, .084)
        head = self._state(frame, .067, .44)
        spine = self._state(frame, .126, .53)
        chest = self._state(frame, .193, .58)
        trailing = self._state(frame, .30, .67)
        nod, shake, shrug, offer, shoulder, accent = self._gestures(frame)

        # Feet stay planted as the hips initiate a transfer and chest follows.
        shift = .037*self._state(frame,.093,.48)[0]+.007*sin(.79*t+self.phase)
        hips = _rotate((shift, .004*cos(phase), .909+.003*breath-.11*abs(shift)), self.yaw)
        stance = _rotate((.124, -.023*self.lead, 0), self.yaw)
        yaw = self.yaw+.095*spine[0]
        twist = .32*chest[0]-.042*self.lead*shoulder
        lean = chest[7]+.009*breath+accent
        tilt = -.57*shift+.020*self.lead*shoulder
        spine_twist = .128*spine[0]-.018*self.lead*shoulder
        spine_lean = .44*spine[7]+.004*breath+.35*accent
        hip_roll = -.58*shift
        rib = _add(hips, _rotate((0,0,.245), yaw+spine_twist, spine_lean, .56*tilt+.2*hip_roll))
        skull = _add(rib, _rotate((0,0,.318), yaw+twist, lean, tilt))

        # A saccade leads the head. Retain a small gaze offset at rest.
        heading = self.yaw+.86*head[0]+.09*(head[0]-chest[0])+shake
        elevation = .79*head[1]+.07*(head[1]-chest[1])+.008*breath
        look = _add(skull, (2*sin(heading), -2*cos(heading), .101+2*tan(elevation)))
        blink = self._blink(frame)
        limit = lambda x: min(.95, max(-.95, x))*(1-blink)
        face = dict(
            left=self._state(frame,.017,.23)[2],
            right=self._state(frame,.058,.26)[3],
            furrow=self._state(frame,.033,.31)[4],
            frown=self._state(frame,.093,.42)[5],
            gaze_x=limit(3.4*(eye[0]-(heading-self.yaw))),
            gaze_z=limit(4.0*(eye[1]-elevation+.67*nod)),
        )
        pose = dict(hips=hips, yaw=yaw, left_foot=stance, right_foot=tuple(-v for v in stance),
                    foot_yaws=(self.yaw+.09, self.yaw-.09),
                    twist=twist, lean=lean, tilt=tilt, hip_roll=hip_roll,
                    spine_twist=spine_twist, spine_lean=spine_lean,
                    look=look, head_nod=nod, head_tilt=head[6]+.046*self.lead*shrug,
                    blink=blink)

        # Solve the wrist relative to the actual shoulder. Its arc follows the
        # earlier heading, keeping reach bounded even during a quick reversal.
        shoulders, curls, poles = [], [], []
        for sign, key in ((1, 'left_hand'), (-1, 'right_hand')):
            primary = sign == self.lead
            lift = shrug*(.030 if primary else .021)
            reach = offer if primary else .17*offer
            lead = shoulder if primary else .20*shoulder
            rise = (chest[8] if primary else trailing[8])+.003*sin(phase+.23*sign)
            offset = (0, -.021*lead, min(.038, rise+lift+.016*lead))
            shoulders.append(offset)
            socket = _add(rib, _rotate(_add((sign*.208,0,.19), offset), yaw+twist, lean, tilt))
            arc = .25+1.30*reach+.28*shrug+.025*sin(phase-.36*sign)
            length = .495-.076*reach-.040*shrug
            wrist = (sign*(.078+.047*reach+.052*shrug), -length*sin(arc), -length*cos(arc))
            pose[key] = _add(socket, _rotate(wrist, self.yaw+.415*trailing[0]))
            poles.append(_rotate((sign*(.58-.14*reach), .78-.58*reach, -.66-.36*reach),
                                 yaw+twist, lean, tilt))
            curls.append(max(0., .54-.40*reach-.17*shrug+.018*breath))
        pose.update(shoulders=tuple(shoulders), curl=tuple(curls), elbow_poles=tuple(poles))
        if self.performance is not None:
            pose = self.performance.apply(pose, frame, self.fps)
        return pose, face

    def bake(self, actor, face=None, *, offset=0):
        """Key this scene. Sample frame+offset to continue a take over split files."""
        scene = actor.scene
        if abs(scene.render.fps/scene.render.fps_base-self.fps) > .001:
            raise ValueError('Match Take fps to scene.render.fps / scene.render.fps_base')
        if type(offset) is not int:
            raise ValueError('Use a whole-frame offset')
        if face is None:
            import acting
            face = acting.Face(actor)
        for f in range(scene.frame_start, scene.frame_end+1):
            pose, expression = self.sample(f+offset)
            actor.pose(f, **pose)
            face.key(f, **expression)
        actor.finish()
        return face
