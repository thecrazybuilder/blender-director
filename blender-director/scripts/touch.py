"""Hands that do something: reach, land, press, hold and let go. Used through rig.hands(), rig.spot() and rig.carry()."""
from math import atan2, degrees, exp, log, pi, sin

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector as V

# Bone, start point from the eyes in eye distances or None for the bone's own middle, way out, and where the fingers of a hand point.
# x is the side of the part, or of the hand for the fingers. -y is forward and z is up. All of it turns with the bone.
FACE = {"mouth": ((0, .3, -1.05), (0, -1, 0), (-.9, .25, .4)), "chin": ((0, .5, -2.1), (0, -1, -.35), (-.45, .25, .85)),
        "cheek": ((0, 1.1, -.95), (1, -.38, 0), (0, .45, 1)), "forehead": ((0, .4, .85), (0, -1, .15), (-.85, .3, .5)),
        "temple": ((0, .8, .3), (1, -.3, 0), (0, .45, 1)), "ear": ((0, 1.6, -.2), (1, 0, 0), (0, .5, 1)),
        "eyes": ((0, .4, 0), (0, -1, 0), (-.8, .3, .6)), "hair": ((0, 1.4, .8), (.35, 0, 1), (-.3, 1, .25))}
BODY = {"neck": ("neck", (1, -.5, 0), (-.4, .7, .5)), "nape": ("neck", (0, 1, 0), (-1, .2, .3)), "chest": ("chest", (0, -1, 0), (-1, 0, .4)),
        "heart": ("chest", (.35, -1, 0), (-1, 0, .4)), "belly": ("spine", (0, -1, 0), (-1, 0, .05)), "back": ("spine", (0, 1, 0), (-1, -.1, -.1)),
        "hip": ("pelvis", (1, -.2, .2), (-.25, -.8, -.55)), "thigh": ("leg{} thigh", (.55, -1, 0), (-.1, -.1, -1)), "knee": ("leg{} shin", (.2, -1, 0), (-.2, -.1, -1)),
        "shoulder": ("arm{} upper", (0, -.45, 1), (-.5, .85, .1)), "arm": ("arm{} upper", (1, -.75, 0), (-.45, .9, .15))}
CROSSED = {"shoulder", "arm", "heart"}                          # The hand of the other side goes there.
LANDS = {"mouth": .45, "chin": .3, "eyes": .4, "forehead": .5, "temple": .75, "hair": .3}     # From the palm, 0, to the fingertips, 1.
BEHIND = {"nape", "back"}                                       # A longer way.


def _side(rig, arm):
    return 1 if rig.joints[rig.limbs[arm]["bones"][0]][1].x >= 0 else -1


def _part(rig, part, side):
    """Bone, start, way out and fingers of a part of the body, all in the standing pose."""
    name, _, given = part.partition(".")
    s = {"L": 1, "R": -1, "": side}.get(given)
    if s is None or name not in {**FACE, **BODY}:
        raise ValueError(f"No part called {part}. Use a point (x, y, z) or one of {', '.join((*FACE, *BODY))}, with .L or .R for one side")
    mirror = lambda v: V((v[0]*s, v[1], v[2]))
    if name in FACE:
        start, out, fingers = FACE[name]
        eyes = [rig.joints[n][1] for n in ("eye.L", "eye.R") if n in rig.joints]
        _, low, high = rig.joints["head"]
        wide = (eyes[0]-eyes[1]).length if len(eyes) == 2 else .28*(high-low).length
        middle = (eyes[0]+eyes[1])/2 if len(eyes) == 2 else (low+high)/2+V((0, -wide, 0))
        return "head", middle+wide*mirror(start), mirror(out), fingers
    bone, out, fingers = BODY[name]
    bone = bone.format(".L" if s > 0 else ".R")
    if bone not in rig.joints:
        bone = {"leg": "thigh", "arm": "upper"}.get(bone[:3], bone)
        found = [n for n in rig.joints if bone in n and rig.joints[n][1].x*s > 0]
        if not found:
            raise ValueError(f"This character has no {part}")
        bone = found[0]
    if name == "shoulder" and rig.joints[bone][0]:              # On the collarbone, beside the neck of the sleeve.
        bone = rig.joints[bone][0]
    _, a, b = rig.joints[bone]
    share = {"shoulder": .66, "knee": 0, "hip": .8, "chest": .45, "heart": .45, "thigh": .36}.get(name, .5)
    return bone, a.lerp(b, share), mirror(out), fingers


def spot(rig, part, frame=None, side=1, tr=None, toward=None):
    """A place on the skin or the clothes and the way it faces, for a frame that has been posed or the last pose.

    With toward, a point, it moves around the part until an arm that comes from there does not cut through the body."""
    bone, start, out, _ = _part(rig, part, side)
    if tr is None:
        if frame not in rig.posed:
            raise ValueError(f"Pose frame {frame} of the other person first" if rig.posed else "Pose the figure first")
        tr = rig.posed[frame]
    at, turned = tr[bone]
    start, out = at+turned @ (start-rig.joints[bone][1]), (turned @ out).normalized()
    if toward is not None:
        way = (V(toward)-start).normalized()
        aside = out-way*way.dot(out)
        if way.dot(out) < .5 and aside.length > 1e-3:
            out = .5*way+.866*aside.normalized()
    if not hasattr(rig, "shell"):
        rig._shell()
    if not rig.shell:
        return start, out
    names = rig.shell["names"]
    arms = {n: [i for i, name in enumerate(names) if rig.limbs[n]["bones"][0] in (name, *rig._above(name))] for n in rig.shell["arms"]}
    own = next((n for n in arms if bone in (rig.joints[rig.limbs[n]["bones"][0]][0], *rig.limbs[n]["bones"])), None)
    points, normals, weights = rig.shell["skin" if own else "body"]
    if bone not in ("head", "neck"):                            # A chin above a shoulder is not the shoulder.
        k = [i for i, n in enumerate(names) if n in ("head", "neck") or "head" in rig._above(n)]
        k += [i for n in arms if n != own for i in arms[n]] if own else []
        body = weights[:, k].sum(1) < .3
        points, normals, weights = points[body], normals[body], weights[body]
    skin, ways = rig._placed(tr, points, weights, normals)
    away = skin-np.array(start)
    ahead = away @ np.array(out)
    aside = np.linalg.norm(away-ahead[:, None]*np.array(out), axis=1)
    size = rig.shell["size"]
    for wide in (.012, .02, .035, .06):
        near = (aside < wide*size) & (ahead > -.02*size) & (ahead < .10*size)
        if near.sum() >= 3:
            top = near & (ahead > ahead[near].max()-.02*size)
            return start+out*float(ahead[top].mean()), (V(ways[top].mean(0)).normalized()+out).normalized()
    return start, out


def _hand(rig, arm):
    """The middle of the palm and the fingertips seen from the wrist, the way the fingers point and how thick a hand is. Standing pose."""
    hand = rig.limbs[arm]["bones"][2]
    _, wrist, end = rig.joints[hand]
    roots = [rig.plan.chains[c] for c in rig.plan.fingers.get(arm, {})] if rig.plan.fingers else []
    knuckles = [rig.joints[links[0]][1]-wrist for links in roots]
    if len(knuckles) >= 4:                                      # Without the thumb, which starts closest to the wrist.
        order = sorted(range(len(knuckles)), key=lambda k: knuckles[k].length)[1:]
        middle = sum((knuckles[k] for k in order), V())/len(order)
        tips = sum((rig.joints[roots[k][-1]][2]-wrist for k in order), V())/len(order)
    else:
        middle, tips = .5*(end-wrist), end-wrist
    return .68*middle, tips, middle.normalized(), .17*middle.length


def _frame(along, palm):
    y = along.normalized()
    x = palm-y*palm.dot(y)
    x = x.normalized() if x.length > 1e-6 else y.orthogonal().normalized()
    return Matrix((x, y, x.cross(y))).transposed()


def face(rig, tr, arm, palm=None, fingers=None):
    """Turn a hand so that its palm and its fingers point as asked, as far as a wrist and a forearm allow."""
    spec = rig.limbs[arm]
    _, lower, hand = spec["bones"]
    (elbow, fore), (wrist, turned) = tr[lower], tr[hand]
    along = _hand(rig, arm)[2]
    now = turned @ along, turned @ spec["palm"]
    want = [V(given) if given is not None else has for given, has in zip((fingers, palm), now)]
    amount = min(1., *(v.length for v in want))
    if amount < 1e-6:
        return
    first, second = (want[0].normalized(), want[1].normalized())
    # The palm counts first: a hand lies flat on what it touches.
    first = first-second*first.dot(second) if palm is not None else first
    if first.length < .05:
        return
    goal = _frame(first, second) @ _frame(along, spec["palm"]).transposed()
    goal = turned.to_quaternion().slerp(goal.to_quaternion(), amount).to_matrix()
    axis, rest = (wrist-elbow).normalized(), rig.joints[hand][1]-rig.joints[lower][1]
    bent = goal @ rest.normalized()
    swing = axis.rotation_difference(bent)                      # How far the hand is bent against the forearm.
    twist = (swing.inverted().to_matrix() @ goal @ fore.transposed()).to_quaternion()
    roll = 2*atan2(V(twist[1:]).dot(axis), twist[0])
    roll = (roll+pi) % (2*pi)-pi
    if abs(roll) > 2.3:                                         # Half a turn either way is the same, so it fades to none and never flips.
        roll *= 2.3/abs(roll)*(pi-abs(roll))/(pi-2.3)
    # A wrist bends 75 degrees. What points back along the forearm cannot be done at all, and the hand stays as it is.
    able = 1-_ease((swing.angle-1.75)/1.1)
    bend, roll = min(1.31, swing.angle)*able, roll*able
    swing = Matrix.Rotation(bend, 3, swing.axis) if bend > 1e-5 else Matrix.Identity(3)
    tr[lower] = elbow, Matrix.Rotation(.55*roll, 3, axis) @ fore
    tr[hand] = wrist, swing @ Matrix.Rotation(roll, 3, axis) @ fore


def _ease(u):
    u = min(1., max(0., u))
    return u*u*(3-2*u)


def _soft(u):
    """A calm reach: quick at first, with a long slow end."""
    x = min(1., max(0., u))**.84
    return x*x*x*(10-15*x+6*x*x)


def _with_body(rig, turn, add, chest, looks):
    """Angles with the lean and the turn of the body. A person bends at the hips first, and keeps the head up unless a gaze moves it."""
    turn = dict(turn or {})
    if any(abs(a) > 1e-4 for a in add):
        for bone, lean, twist in ((rig.root, .42, .12), ("spine", .25, .33), (chest, .33, .55), ("neck", -.3, -.35), ("head", -.2, -.25)):
            if bone in rig.joints and (not looks or lean > 0):
                nod, tilt, side = turn.get(bone, (0, 0, 0))
                turn[bone] = nod+lean*float(add[0]), tilt, side+twist*float(add[1])
    return turn


class _Row:
    def __init__(self, at, target=None, **options):
        self.at, self.target = float(at), target
        known = dict(palm=None, fingers=None, grip=None, takes=None, hard=0., size=0., tips=False)
        for name in options:
            if name not in known:
                raise ValueError(f"hands() knows no {name}. Use: {', '.join(known)}")
        self.__dict__.update(known | options)
        if not 0 <= self.hard <= 1:
            raise ValueError("Use 0 to 1 for hard")


FREE = _Row(-1e9)


def _on_person(row):
    return isinstance(row.target, str) or isinstance(row.target, (tuple, list)) and len(row.target) == 2 and isinstance(row.target[1], str)


def _along(a, b, by, u):
    """A share of the way from one turn to another, with a detour that is greatest at its own share of the way."""
    u = min(1., max(0., u))
    now = a.slerp(b, u)
    if by is None or not 0 < u < 1:
        return now
    away, w = by
    return Quaternion(away*sin(pi*u**(log(.5)/log(w)))) @ now


def _flex(rig, arm, turned):
    """Degrees between the upper arm and the forearm for a turn of the elbow."""
    a, b, c = (rig.joints[n][1] for n in rig.limbs[arm]["bones"])
    return degrees((b-a).angle(turned.to_matrix() @ (c-b)))


def _around(rig, arm, names, first, second, given, people=()):
    """Turns that lead an arm around the body, the head and other people where the straight way goes through them."""
    if not hasattr(rig, "shell"):
        rig._shell()
    if not rig.shell or arm not in rig.shell["arms"]:
        return [None]*4
    upper, *ends = rig.limbs[arm]["bones"]
    by, best, least = [None]*4, [None]*4, None
    for _ in range(5):
        worst, most = None, 0.
        for w in (.15, .3, .45, .6, .75, .88):
            now = [_along(a, b, c, w) for a, b, c in zip(first, second, by)]
            tr = rig.pose_only({**given, "joints": {name: q.to_matrix() for name, q in zip(names, now)}})
            out = dict(tr)
            rig._push_out(out, {}, against=[(who, None) for who in people])
            far = max((out[n][0]-tr[n][0]).length for n in ends)
            if far > most:
                worst, most = (w, tr, out), far
        if least is None or most < least:
            best, least = by, most
        if most < .012*rig.shell["size"]:
            break
        w, tr, out = worst
        rig._bring(out, arm, out[upper][0], *(out[n][0]+.35*(out[n][0]-tr[n][0]) for n in ends))
        turns = [(out[rig.joints[n][0]][1].transposed() @ out[n][1]).to_quaternion() for n in names]
        by = [_past(a, b, q, w) for a, b, q in zip(first, second, turns)]
    return best


def _past(a, b, q, w):
    """The detour that leads through a turn at a share of the way."""
    away = q @ a.slerp(b, w).inverted()
    away = (away if away.w >= 0 else -away).to_exponential_map()
    return away*min(1., 1.2/max(away.length, 1e-6)), w


def hands(rig, seconds, moves, **pose):
    """Settings for pose() with hands that land where and when they should. See Rig.hands.

    Works the way animators do. It finds the whole arm for the pose it leaves, the pose it arrives in and one just off the surface,
    and turns the joints from one to the next. So the hand moves in arcs, the shoulder leads and the wrist comes last."""
    plans = {}
    for arm, rows in moves.items():
        if "palm" not in rig.limbs.get(arm, {}):
            raise ValueError(f"No human arm called {arm}. Use: {', '.join(n for n, spec in rig.limbs.items() if 'palm' in spec)}")
        plans[arm] = [_Row(row[0], row[1], **(row[2] if len(row) > 2 else {})) for row in rows]
        if any(b.at <= a.at for a, b in zip(plans[arm], plans[arm][1:])):
            raise ValueError(f"Give the rows of {arm} in order of time, such as [(1.2, 'cheek'), (3, None)]")
    plain, looks = rig._plain(pose), pose.get("look") is not None
    before = rig.pose_only(plain)
    chest = "chest" if "chest" in rig.joints else rig.joints[rig.joints[rig.limbs[next(iter(moves))]["bones"][0]][0]][0]

    def target(arm, row, tr):
        """Where the palm lands, the way it faces there and the way the fingers point."""
        goal, s = row.target, _side(rig, arm)
        shoulder, fingers = tr[rig.limbs[arm]["bones"][0]][0], None
        if callable(goal):
            goal = goal(seconds)
        if _on_person(row):
            who, part = (rig, goal) if isinstance(goal, str) else goal
            if who is rig:
                near = -s if part in CROSSED else s
            else:                                               # The side of the other person that is closer.
                at, turned = who.posed[None][who.root]
                near = 1 if (turned.transposed() @ (shoulder-at)).x >= 0 else -1
            elbow = shoulder-V((0, 0, .6*(rig.joints[rig.limbs[arm]["bones"][1]][1]-rig.joints[rig.limbs[arm]["bones"][0]][1]).length))
            point, out = spot(who, part, side=near, tr=tr if who is rig else None, toward=None if who is rig or part in BEHIND else elbow)
            palm = -out if part[:4] != "back" else out      # The back of the hand lies on the own back.
            if who is not rig:
                palm = -out
            else:
                bone, _, _, way = _part(rig, part, near)
                fingers = tr[bone][1] @ V((way[0]*s, *way[1:]))
        else:
            point = V(goal)
            palm = point-shoulder
            palm = V((0, 0, -1)) if palm.normalized().z < -.62 else V((palm.x, palm.y, .35*palm.z))
        palm = V(row.palm).normalized() if row.palm is not None else palm.normalized()
        if row.fingers is not None:
            fingers = V(row.fingers)
        elif fingers is None:                                   # Along the forearm, or up on a wall.
            way = (point-shoulder-V((0, 0, -.3*(point-shoulder).length))).normalized()
            fingers = way-palm*way.dot(palm)
            if fingers.length < .6:
                fingers += (V((0, 0, 1))-palm*palm.z)*(1-fingers.length)
        return point-palm*.5*row.size, palm, fingers

    def stage(arm):
        """What an arm does now: the row it leaves, the row it goes to, how much of the time is over, and seconds since it landed."""
        rows, last = plans[arm], FREE
        for row in rows:
            if row.at <= seconds:
                last = row
        ahead = next((row for row in rows if row.at > seconds), None)
        if ahead is not None and (ahead.target is not None or last.target is not None):
            hand = before[rig.limbs[arm]["bones"][2]][0]
            a, b = (target(arm, row, before)[0] if row.target is not None else hand for row in (last, ahead))
            takes = ahead.takes or .30+.60*(a-b).length+.12*ahead.hard+.25*any(row.target in BEHIND for row in (last, ahead) if isinstance(row.target, str))
            begin = max(ahead.at-takes, last.at+.12)
            u = (seconds-begin)/max(1e-3, ahead.at-begin)
            if u > 0:
                return last, ahead, u, 0.
        return last, last, 1., seconds-last.at

    # The body goes with the hands: it leans and turns toward what they reach for, gives when they land and settles.
    stages = {arm: stage(arm) for arm in plans}
    facing = before[rig.root][1] if pose.get("move") else Matrix.Rotation(pose.get("yaw", 0.)*pi/180, 3, "Z")

    def lean(arm, row):
        """How far the body nods and turns for a hand that is there."""
        if row.target is None:
            return np.zeros(2)
        a, b, c = (rig.joints[n][1] for n in rig.limbs[arm]["bones"])
        long, s, own = (b-a).length+(c-b).length, _side(rig, arm), isinstance(row.target, str)
        low = own and row.target.partition(".")[0] in ("thigh", "knee")
        way = facing.transposed() @ (target(arm, row, before)[0]-before[rig.limbs[arm]["bones"][0]][0])
        far, toward = way.length/long, 0.
        if V((way.x, way.y)).length > .15*long and not own:
            toward = degrees(atan2(way.x, -way.y))
        return np.array([min(75., 80*max(0., far-.90)) if low else 0 if own else min(26., 3+75*max(0., far-.80)*max(0., 1-abs(toward)/120)),
                         max(-24., min(24., .26*toward))-s*(2 if own else 7)*min(1., far)])
    leans = {arm: (lean(arm, old), lean(arm, new)) for arm, (old, new, _, _) in stages.items()}

    def body(only=None, share=None):
        """The settings with the lean of all hands as it is now, or with one hand as if it were at the start (0) or the end (1) of its way."""
        nods, turns = [0.], 0.
        for arm, (old, new, u, since) in stages.items():
            w = share if arm == only else _soft(u*1.12)
            now = leans[arm][0]*(1-w)+leans[arm][1]*w
            if u >= 1 and new.target is not None:
                now = now*(1+sin(pi*min(1., since/.42))*exp(-3*since)*(.22+.9*new.hard))
            nods.append(now[0])
            turns += now[1]
        return max(nods), turns

    def solve(arm, row, add, seen=None, off=0.):
        """The turns of the shoulder, the elbow and the wrist, each seen from the bone before it, with the palm on its target or off it."""
        given = {**plain, "turn": _with_body(rig, plain.get("turn"), add, chest, looks)}
        tr, spec = rig.pose_only(given), rig.limbs[arm]
        if row.target is not None:
            middle, tips, along, thick = _hand(rig, arm)
            point, palm, way = target(arm, row, seen or tr)
            if seen:                                            # One forearm lies over the other.
                point = point+V((0, 0, .022*_side(rig, arm)*rig._size()))
            if off:                                             # Back from the surface, but never into the own chest.
                shoulder, long = tr[spec["bones"][0]][0], (rig.joints[spec["bones"][2]][1]-rig.joints[spec["bones"][0]][1]).length
                room = (point-shoulder).length-.62*long
                point = point-palm*min(off*rig._size(), max(.03*rig._size(), room))
            part = row.target if isinstance(row.target, str) else row.target[1] if _on_person(row) else ""
            contact = middle.lerp(tips*.93, 1 if row.tips else LANDS.get(part.partition(".")[0], 0))+spec["palm"]*thick*(-1.6 if row.target == "back" else 1)
            turned = _frame(way-palm*way.dot(palm), palm) @ _frame(along, spec["palm"]).transposed()
            for _ in range(4):                                  # A wrist does not bend as far as asked everywhere.
                tr = rig.pose_only({**given, "reach": {**(given.get("reach") or {}), arm: point-turned @ contact},
                                    "palm": {arm: turned @ spec["palm"]}, "fingers": {arm: turned @ along}})
                turned = tr[spec["bones"][2]][1]
        return [(tr[rig.joints[n][0]][1].transposed() @ tr[n][1]).to_quaternion() for n in linked(arm)]

    def linked(arm):
        return [rig.joints[rig.limbs[arm]["bones"][0]][0], *rig.limbs[arm]["bones"]]

    def between(a, b, u):
        return [p.slerp(q, min(1., max(0., u))) for p, q in zip(a, b)]
    grip, joints, wrap, people = dict(plain.get("grip") or {}), {}, {}, list(pose.get("against") or ())
    for rows in plans.values():
        people += [row.target[0] for row in rows if _on_person(row) and not isinstance(row.target, str) and row.target[0] not in (rig, *people)]
    folded = sum(new.target == "arm" for _, new, _, _ in stages.values()) > 1
    seen = None
    for arm, (old, new, u, since) in list(stages.items())*(4 if folded else 1):
        if u >= 1 and new.target is None:
            continue
        other = seen if new.target == "arm" else None
        if u >= 1:
            turns = solve(arm, new, body(), other)
        else:
            start, end = body(arm, 0), body(arm, 1)
            first, second = solve(arm, old, start), solve(arm, new, end, other)
            # The wrist follows. An elbow folds before the shoulder lifts and opens after it, so the hand stays close and goes nearly straight.
            fold = max(-1., min(1., (_flex(rig, arm, second[2])-_flex(rig, arm, first[2]))/80))
            lead, hit = (.90+.12*fold, .94+.22*fold, 1-.26*fold, 1.14), max(0., (u-.62)/.38)**2.2
            key = arm, old.at, new.at, repr(old.target), repr(new.target)
            if key not in rig.ways:                             # One way for the whole move, so that nothing jumps.
                given = {**plain, "turn": _with_body(rig, plain.get("turn"), [(a+b)/2 for a, b in zip(start, end)], chest, looks)}
                rig.ways[key] = [None]*4 if folded else _around(rig, arm, linked(arm), first, second, given, [who for who in people if None in who.posed])
            calm = [_along(p, q, c, _soft(u**k)) for p, q, c, k in zip(first, second, rig.ways[key], lead)]
            # Hands meet and leave a surface straight on, not along it.
            for row, add, way in ((old, start, 1-_soft(u)), (new, end, _soft(u))):
                if row.target is not None:
                    calm = between(calm, solve(arm, row, add, other if row is new else None, .045), .75*sin(pi*way**1.5))
            turns = calm
            if new.hard and new.target is not None:             # A blow comes up, waits an instant and goes faster and faster until it hits.
                raised = solve(arm, new, end, None, .15)
                blow = between([p.slerp(q, _ease((u-d)/.55)) for p, q, d in zip(first, raised, (0, .01, .03, .07))], second, hit)
                turns = between(calm, blow, new.hard)
        for name, turned in zip(linked(arm), turns):
            joints[name] = turned.to_matrix()
        if folded:                                              # Each hand holds the arm that the other one moves.
            seen = rig.pose_only({**plain, "turn": _with_body(rig, plain.get("turn"), body(), chest, looks), "joints": joints})
        if arm in rig.curl:
            shut = _ease((u-.80)/.20)*.6+.4*_ease(since/.16)
            wrap[arm] = max(shut*(_on_person(new) and new.grip is None), (1-_ease(u/.25))*(_on_person(old) and old.grip is None))
            loose = (plain.get("grip") or {}).get(arm, ((pose.get("move") or {}).get("grip") or {}).get(arm, 0.))
            a, b = (loose if row.target is None else row.grip if row.grip is not None else 0. if isinstance(row.target, str) else -.30 for row in (old, new))
            if new.target is None:
                grip[arm] = a+(b-a)*_ease(u/.7)
            else:                                               # Open on the way, close when it is there.
                grip[arm] = a+(b-a)*shut-(.04 if _on_person(new) else .30)*(1-new.hard)*_ease(u/.5)*(1-shut)+.10*(1+new.hard)*exp(-6*since)*sin(pi*min(1., since/.3))
    return {**pose, "turn": _with_body(rig, pose.get("turn"), body(), chest, looks), "grip": grip, "joints": {**(pose.get("joints") or {}), **joints},
            "wrap": {**wrap, **(pose.get("wrap") or {})}, "against": people}


def carry(rig, ob, arm, first, last=None):
    """Keep an object in a hand from one posed frame to another. It holds the place in the hand that it has on the first."""
    frames = sorted(f for f in rig.posed if f is not None and f >= first and (last is None or f <= last))
    if not frames or frames[0] != first:
        raise ValueError(f"Pose the person on frame {first} and the ones after it, then call carry()")
    hand = rig.limbs[arm]["bones"][2]
    place = lambda f: Matrix.Translation(rig.posed[f][hand][0]) @ rig.posed[f][hand][1].to_4x4()
    rig.scene.frame_set(first)
    bpy.context.view_layer.update()
    held = place(first).inverted() @ ob.matrix_world
    ob.rotation_mode, last_turn = "QUATERNION", None
    for f in frames:
        ob.matrix_world = place(f) @ held
        if last_turn is not None and ob.rotation_quaternion.dot(last_turn) < 0:
            ob.rotation_quaternion.negate()
        last_turn = ob.rotation_quaternion.copy()
        ob.keyframe_insert("location", frame=f)
        ob.keyframe_insert("rotation_quaternion", frame=f)
