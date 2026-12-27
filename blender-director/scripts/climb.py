"""Holding on with hands and feet: hang under a branch, climb a trunk or a pole, dangle from a bar or a ledge. Used through rig.cling()."""
from math import cos, degrees, floor, pi, radians, sin, sqrt

import numpy as np
from mathutils import Matrix, Vector as V

import touch

DOWN, WAYS = V((0, 0, -1)), ("under", "on", "hang", "ledge")


def _turned(first, second, to_first, to_second):
    """The rotation that takes one pair of directions to another. The first fits exactly."""
    def frame(a, b):
        a = a.normalized()
        b = b-a*a.dot(b)
        b = b.normalized() if b.length > 1e-5 else a.orthogonal().normalized()
        return Matrix((a, b, a.cross(b))).transposed()
    return frame(to_first, to_second) @ frame(first, second).transposed()


class _Bar:
    """A line through a few points, measured in meters from the first. It goes on straight beyond its ends."""

    def __init__(self, points):
        self.points = [V(p) for p in points]
        if len(self.points) < 2 or any((b-a).length < 1e-6 for a, b in zip(self.points, self.points[1:])):
            raise ValueError("Give cling() a bar as two or more different points along the middle of the branch, rope, pole or edge")
        self.far = [0.]
        for a, b in zip(self.points, self.points[1:]):
            self.far.append(self.far[-1]+(b-a).length)

    def at(self, s):
        i = max(0, min(len(self.points)-2, sum(f <= s for f in self.far)-1))
        a, b = self.points[i:i+2]
        return a+(b-a).normalized()*(s-self.far[i])

    def along(self, s, near):
        """The direction there, even around the corners."""
        return (self.at(s+near)-self.at(s-near)).normalized()


def _build(rig):
    """Which way the head and the belly are in the standing pose, the middle between shoulders and hips, and the names of front and back limbs.
    rig.shape holds how far belly, face and back of the head stand out from that middle and how high the head rises."""
    planted = [n for n, spec in rig.limbs.items() if spec["planted"]]
    top = {n: rig.joints[spec["bones"][0]][1] for n, spec in rig.limbs.items()}
    arms = [n for n in rig.limbs if n not in planted]
    if not planted or len(rig.limbs) < 3:
        raise ValueError("cling() needs a character with legs and arms, or with four legs")
    if arms:
        ahead, belly, front = V((0, 0, 1)), V((0, -1, 0)), arms
    else:
        middle = sum(p.y for p in top.values())/len(top)
        ahead, belly, front = V((0, -1, 0)), V((0, 0, -1)), [n for n in planted if top[n].y < middle]
    back = [n for n in planted if n not in front]
    mean = lambda names: sum((top[n] for n in names), V())/len(names)
    middle, long = (mean(front)+mean(back))/2, abs((mean(front)-mean(back)).dot(ahead))
    if not hasattr(rig, "shape"):
        limbs = {n for spec in rig.limbs.values() for bone in spec["bones"] for n in (bone, *(b.name for b in rig.rig.data.bones[bone].children_recursive))}
        loose = {n for links in rig.plan.chains.values() for n in links}
        trunk, face = [], []
        to = np.array(rig.rig.matrix_world.inverted())
        for ob in rig.parts:
            if ob.type != "MESH" or ob.get("soft"):
                continue
            kind = {g.index: 2 if g.name == "head" else 1 for g in ob.vertex_groups if g.name in rig.joints and g.name not in limbs and g.name not in loose}
            m = to @ np.array(ob.matrix_world)
            for v in list(ob.data.vertices)[::max(1, len(ob.data.vertices)//6000)]:
                best = max(v.groups, key=lambda g: g.weight, default=None)
                if best and best.group in kind:
                    (trunk if kind[best.group] == 1 else face).append(m[:3, :3] @ np.array(v.co)+m[:3, 3]-np.array(middle))
        most = lambda spots, way, usual, share=98: float(np.percentile(np.array(spots) @ np.array(way), share)) if len(spots) > 8 else usual
        trunk = [p for p in trunk if abs(p @ np.array(ahead)) < .62*long]
        rig.shape = dict(belly=most(trunk, belly, .3*long, 99.5), face=most(face, belly, .3*long), nape=most(face, -belly, .2*long), crown=most(face, ahead, long, 100))
    return ahead, belly, middle, front, back


def cling(rig, bar, place, way="under", thick=.03, hug=None, swing=0., kick=0., head=1, step=None, free=(), **pose):
    """Settings for pose(). See Rig.cling."""
    line, size = _Bar(bar), rig._size()
    if unknown := set(free)-set(rig.limbs):
        raise ValueError(f"No limb called {', '.join(sorted(unknown))}. Use: {', '.join(rig.limbs)}")
    if isinstance(way, str) and way not in WAYS:
        raise ValueError(f"way is {', '.join(WAYS)}, or the direction from the middle of a pole or trunk to the body, such as (0, 1, 0)")
    if pose.get("move"):
        raise ValueError("cling() holds the whole body, so it does not go together with act(), sit() or lie()")
    ahead, belly, middle, front, back = _build(rig)
    dangles, long = way in ("hang", "ledge"), {n: rig.leg_length(n) for n in rig.limbs}
    if dangles and any(rig.limbs[n]["planted"] for n in front):
        raise ValueError("Only characters with arms can hang or hold on to a ledge. Use under, on or a direction for an animal on four legs")
    start = {n: rig.joints[spec["bones"][0]][1]-middle for n, spec in rig.limbs.items()}
    holds = [n for n in (front if dangles else (*front, *back)) if n not in free and n not in (pose.get("reach") or {})]
    reaches = min(long[n] for n in front)
    along = line.along(place, .1*size)

    # Where the body is and how it lies.
    if dangles:
        yaw = pose.pop("yaw", None)
        if yaw is None:                                 # Toward -Y, where cameras usually are.
            if way == "ledge":
                raise ValueError("Give yaw, the heading toward the wall below the ledge")
            level = V((along.x, along.y, 0)).normalized() if abs(along.z) < .95 else V((1, 0, 0))
            facing = V((level.y, -level.x, 0))
            facing = facing if facing.y <= 0 else -facing
        else:
            facing = Matrix.Rotation(radians(yaw), 3, "Z") @ V((0, -1, 0))
        wide = facing.cross(DOWN)
        lean = Matrix.Rotation(radians(swing), 3, wide)
        body = lean @ _turned(ahead, belly, -DOWN, facing)
        rise = sum(start[n].dot(ahead) for n in front)/len(front)
        palms = touch._hand(rig, front[0])[0].length if "palm" in rig.limbs[front[0]] else 0.
        arm = reaches*(.92-.50*(hug or 0.))
        drop = rise+arm+.8*palms+thick
        shape, tall = rig.shape, rig.shape["crown"] > drop-2*thick          # A big head is higher than the hands. The bar is behind it, a wall in front.
        off = -facing*min(.6*reaches+max(0., shape["belly"]), max(shape["belly"], shape["face"] if tall else 0.)+.02*size) if way == "ledge" else \
            facing*min(.6*reaches, max(0., shape["nape"])+thick) if tall else V()
        drop += sqrt(max(.04*arm*arm, arm*arm-off.length_squared))-arm
        center = line.at(place)+off+lean @ (DOWN*drop)
        side = None
    else:
        side = V((0, 0, 1 if way == "on" else -1)) if isinstance(way, str) else V(way)
        side = side-along*side.dot(along)
        if side.length < 1e-3:
            raise ValueError("The bar runs straight up here, so give way as the direction from its middle to the body, such as (0, 1, 0)")
        side = Matrix.Rotation(radians(swing), 3, along) @ side.normalized()
        body = _turned(ahead, belly, along*head, -side)
        close = max(rig.shape["belly"], min(rig.shape["face"], .62*reaches))+thick
        loose = max(close, .80*min(long[n] for n in rig.limbs))
        hug = (.45 if way == "under" else 1.) if hug is None else hug
        center = line.at(place)+side*(loose+(close-loose)*hug)
    root = center-body @ (middle-rig.joints[rig.root][1])
    begin = {n: center+body @ start[n] for n in rig.limbs}
    out = {n: (body @ V((1 if start[n].x >= 0 else -1, 0, 0))) for n in rig.limbs}
    stout = min(1., thick/(.16*reaches))                # 0 for a rope, 1 for a trunk.
    step = step or .48*min(long.values())
    going = min(1., abs(place-getattr(rig, "clung", place))/(.004*size))        # Nobody lifts a hand while hanging still.
    rig.clung = place

    def grab(limb):
        """The middle of the bar and the direction from it to the skin of the hand or foot, how far that is let go, and the way the fingers point."""
        first, s = limb in front, 1 if start[limb].x >= 0 else -1
        if dangles:
            c = facing.cross(DOWN).dot(along)           # The bar may run either way behind the shoulders.
            across = place+start[limb].x*(1 if c >= 0 else -1)*1.05/max(.35, abs(c))
            spot = line.at(across)
            if way == "ledge":
                return spot+facing*.045*size, -DOWN, 0., facing
            skin = (-facing*.94-DOWN*.34).normalized()
            return spot, skin, 0., -DOWN*.94+facing*.34
        # Limbs keep their hold until the body has moved on, then the next pair reaches ahead, a hand with the foot of the other side.
        turn = (0. if s > 0 else .5)+(0. if first else .56)
        room = sqrt(max(0., (.76*long[limb])**2-max(0., (begin[limb]-line.at(place)).dot(side)-thick)**2))
        rest = start[limb].dot(ahead)+min(.5*long[limb], max(.10*long[limb], room))*(1 if first else -.8)
        cycle, duty = place/step+turn, .68
        k = floor(cycle)
        a, b = ((j+duty/2-turn)*step for j in (k, k+1))
        f = max(0., (cycle-k-duty)/(1-duty))
        spot = a+(b-a)*(f*f*(3-2*f))+rest*head
        here = line.along(spot, .05*size)
        toward = (side-here*side.dot(here)).normalized()
        angle = radians((52 if first else 62)+(26 if first else 16)*stout)
        far = line.at(spot)-begin[limb]
        while angle > .15 and (far+(toward*cos(angle)+here.cross(toward)*sin(angle)*(1 if here.cross(toward).dot(out[limb]) > 0 else -1))*thick).length > .93*long[limb]:
            angle *= .85                                # Not farther around the trunk than the limb reaches.
        beside = here.cross(toward)
        beside = beside if beside.dot(out[limb]) > 0 else -beside
        skin = toward*cos(angle)+beside*sin(angle)
        over = beside*cos(angle)-toward*sin(angle)
        return line.at(spot), skin, going*sin(pi*f), (over*(1-.55*stout)+here*head*.75*stout).normalized()

    feet, reach, palm, fingers, grip = {}, dict(pose.pop("reach", None) or {}), dict(pose.pop("palm", None) or {}), dict(pose.pop("fingers", None) or {}), dict(pose.pop("grip", None) or {})
    lifted, wanted = .10*reaches, {}
    for limb, spec in rig.limbs.items():
        top, _, end = spec["bones"]
        if limb in holds:
            spot, skin, up, over = grab(limb)
            touches = spot+skin*(thick+lifted*up)+out[limb]*.5*lifted*up
        if spec["planted"]:
            foot = rig.joints[end][1]
            if limb in holds:
                tip = rig.joints[spec["toes"]][1] if "toes" in spec else rig.joints[end][2]
                turned = _turned(DOWN, V((0, -1, 0)), -skin, over)
                ankle = touches-turned @ (V((tip.x, tip.y, 0))-foot)
                bend = body @ spec["bend"]+out[limb]*.8
                toes = turned @ Matrix.Rotation(radians(55*(1-stout)*(1-up)), 3, "X")
            else:                                       # A free leg hangs down and kicks.
                s = 1 if start[limb].x >= 0 else -1
                swinging = Matrix.Rotation(radians(s*kick+(.35*swing if dangles else 0)), 3, body @ V((1, 0, 0)))
                fall = swinging @ (body @ -ahead if dangles else (DOWN+.25*(body @ -ahead)).normalized())
                bend = body @ (belly if dangles or front[0] in rig.limbs and not rig.limbs[front[0]]["planted"] else spec["bend"])
                ankle = begin[limb]+fall*long[limb]*(.965-.10*abs(sin(radians(kick))))
                turned = _turned(DOWN, V((0, -1, 0)), fall, bend) @ Matrix.Rotation(radians(34), 3, "X")
                toes = turned @ Matrix.Rotation(radians(12), 3, "X")
            feet[limb] = ankle, turned, toes, bend
        elif limb in holds:
            if "palm" in spec:
                wanted[limb] = touches, -skin, over
                if limb in rig.curl:
                    _, tips, _, flesh = touch._hand(rig, limb)
                    around = degrees(.62*tips.length/(thick+.6*flesh)) if way != "ledge" else 40
                    grip.setdefault(limb, min(1., max(.10, around/235))*(1-.7*up))
            else:
                reach[limb] = touches
        elif limb not in reach and limb not in str(pose.get("turn")) and "joints" not in pose:
            reach[limb] = begin[limb]+(DOWN+.10*out[limb]).normalized()*.95*long[limb]          # A free arm hangs down.
    bob = sin(2*pi*(place/step))
    turn = dict(pose.pop("turn", None) or {})
    for bone, angles in (("chest", (0, 0, 5*bob)), ("spine", (0, 3*bob, 0))) if not dangles and front[0] not in back else ():
        if bone in rig.joints:
            turn[bone] = tuple(a+b for a, b in zip(angles, turn.get(bone, (0, 0, 0))))
    out_ = {**pose, "at": (root.x, root.y, 0), "yaw": 0., "turn": turn, "grip": grip, "reach": reach, "palm": palm, "fingers": fingers,
            "move": dict(root=root, local={rig.root: body}, feet=feet, grip={}, made=True)}
    # A wrist does not bend as far as asked everywhere, so find the wrist that brings the palm to the bar.
    known = {arm: _turned(touch._hand(rig, arm)[2], rig.limbs[arm]["palm"], over, inward) for arm, (_, inward, over) in wanted.items()}
    for _ in range(4 if wanted else 0):
        for arm, (point, inward, over) in wanted.items():
            middle_, _, _, flesh = touch._hand(rig, arm)
            reach[arm] = point-known[arm] @ (middle_+rig.limbs[arm]["palm"]*flesh)
            palm[arm], fingers[arm] = inward, over
        tr = rig.pose_only(rig._plain(out_))
        known = {arm: tr[rig.limbs[arm]["bones"][2]][1] for arm in wanted}
    return out_
