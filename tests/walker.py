"""A made-up recording with the same joints as a real one, so the checks need no download."""
from math import acos, asin, atan2, cos, degrees, hypot, pi, radians, sin, sqrt

LEG = 7.0                                               # Thigh and shin, in the recording's own unit.
TREE = [("Hips", 0, (0, 0, 0)), ("LHipJoint", 1, (0, 0, 0)), ("LeftUpLeg", 2, (1.5, -1.5, 0)), ("LeftLeg", 3, (2.4, -6.58, 0)), ("LeftFoot", 4, (2.4, -6.58, 0)),
        ("LeftToeBase", 5, (.2, -.5, 2.2)), ("", 6, (0, 0, 1.1)),
        ("RHipJoint", 1, (0, 0, 0)), ("RightUpLeg", 2, (-1.5, -1.5, 0)), ("RightLeg", 3, (-2.4, -6.58, 0)), ("RightFoot", 4, (-2.4, -6.58, 0)),
        ("RightToeBase", 5, (-.2, -.5, 2.2)), ("", 6, (0, 0, 1.1)),
        ("LowerBack", 1, (0, 0, 0)), ("Spine", 2, (0, 2, 0)), ("Spine1", 3, (0, 2, 0)), ("Neck", 4, (0, 0, 0)), ("Neck1", 5, (0, 1.5, .2)), ("Head", 6, (0, 1.6, 0)), ("", 7, (0, 1.6, 0)),
        ("LeftShoulder", 4, (0, 0, 0)), ("LeftArm", 5, (3.4, 1.2, 0)), ("LeftForeArm", 6, (5, 0, 0)), ("LeftHand", 7, (3.5, 0, 0)), ("", 8, (1, 0, 0)),
        ("RightShoulder", 4, (0, 0, 0)), ("RightArm", 5, (-3.4, 1.2, 0)), ("RightForeArm", 6, (-5, 0, 0)), ("RightHand", 7, (-3.5, 0, 0)), ("", 8, (-1, 0, 0))]


def turn(axis, angle):
    c, s = cos(angle), sin(angle)
    return {"X": ((1, 0, 0), (0, c, -s), (0, s, c)), "Z": ((c, -s, 0), (s, c, 0), (0, 0, 1))}[axis]


def times(*all_of):
    out = all_of[0]
    for m in all_of[1:]:
        out = tuple(tuple(sum(out[a][k]*m[k][b] for k in range(3)) for b in range(3)) for a in range(3))
    return out


def angles(m):
    """Z, Y and X in degrees, applied in that order."""
    return degrees(atan2(m[1][0], m[0][0])), degrees(asin(max(-1, min(1, -m[2][0])))), degrees(atan2(m[2][1], m[2][2]))


def recording(seconds=4., rate=60, speed=1.3, still=0., cycle=.8, stance=.6, lies=0.):
    """A stiff walk along +Z on flat feet that never slide. It stands for some seconds at the end, and can then lie down on its back.
    Lying, the shoes tip over and the knees fold and stretch."""
    lines, open_blocks = ["HIERARCHY"], []
    for name, depth, (x, y, z) in TREE:
        while len(open_blocks) > depth:
            open_blocks.pop()
            lines.append("  "*len(open_blocks)+"}")
        pad = "  "*depth
        lines += [f"{pad}{'ROOT' if depth == 0 else 'JOINT' if name else 'End Site'}{' '+name if name else ''}", pad+"{", f"{pad}  OFFSET {x} {y} {z}"]
        if name:
            lines.append(f"{pad}  CHANNELS {'6 Xposition Yposition Zposition' if depth == 0 else '3'} Zrotation Yrotation Xrotation")
        open_blocks.append(name)
    while open_blocks:
        open_blocks.pop()
        lines.append("  "*len(open_blocks)+"}")
    joints = [n for n, _, _ in TREE if n]
    frames = [" ".join(["0"]*(3+3*len(joints)))]        # The first frame is a T.
    speed *= 2*LEG/.86                                  # Meters to the recording's unit.
    step = speed*cycle*stance
    height = .985*sqrt(4*LEG*LEG-step*step/4)
    for k in range(round((seconds+still+lies)*rate)):
        t, own = min(k/rate, seconds), {}
        after = k/rate-seconds-still
        down_now = min(1, max(0, after))**2*(3-2*min(1, max(0, after)))
        for side, sign, phase in (("Left", 1, 0), ("Right", -1, .5)):
            u, lift = (t/cycle+phase) % 1, 0.
            ahead = step/2-u*cycle*speed
            if u > stance:                              # Forward through the air, leaving and landing at walking pace.
                v = (u-stance)/(1-stance)
                pace = -speed*cycle*(1-stance)
                ahead = step*(v*v*(3-2*v)-.5)+pace*(v*(1-v)*(1-v)-v*v*(1-v))
                lift = 1.2*sin(pi*v)**2
            down = height-lift
            bend = acos(min(1, hypot(ahead, down)/2/LEG))
            splay = turn("Z", radians(-20*sign))
            thigh, shin = (times(turn("X", -(atan2(ahead, down)+b)), splay) for b in (bend, -bend))
            own[side+"UpLeg"] = thigh
            own[side+"Leg"] = times(tuple(zip(*thigh)), shin)
            own[side+"Foot"] = tuple(zip(*shin))        # Level again.
            own[side+"Arm"] = turn("Z", radians(-75*sign))
        if down_now:
            own["Hips"] = turn("X", radians(-90*down_now))
            fold = radians(80*(1-cos(max(0, after-1)*1.6)))
            for side in ("Left", "Right"):
                own[side+"UpLeg"] = times(turn("X", -.55*fold*down_now), own[side+"UpLeg"])
                own[side+"Leg"] = times(own[side+"Leg"], turn("X", fold*down_now))
                own[side+"Foot"] = times(own[side+"Foot"], turn("X", radians(50)*down_now))
        values = [0, (height+2)*(1-down_now)+1.6*down_now, speed*t]+[v for n in joints for v in (angles(own[n]) if n in own else (0, 0, 0))]
        frames.append(" ".join(f"{v:.5f}" for v in values))
    return "\n".join([*lines, "MOTION", f"Frames: {len(frames)}", f"Frame Time: {1/rate:.7f}", *frames, ""])
