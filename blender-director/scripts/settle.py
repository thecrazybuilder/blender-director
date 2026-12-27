"""Follow-through: tails, ears, free arms, the spine and the head lag behind the body, swing past the end of a move and come to rest. Used by rig.finish()."""
from math import pi, sqrt

import numpy as np
from mathutils import Matrix, Quaternion, Vector as V


def _spring(turns, pushes, dt, hz, damping, lag, most):
    """Swing one bone. turns: where it should point on each frame, pushes: the angular push on each frame. Returns where it points."""
    n, steps, stiff = len(turns), 4, (2*pi*hz)**2
    h = dt/steps
    goal = turns if lag else [Quaternion()]*n
    # A second played backwards first, so that a shot that begins in the middle of a move does not begin stiff.
    order = [*range(min(n-1, round(1/dt)), 0, -1), *range(n)]
    now, speed, out = goal[order[0]].copy(), V(), [None]*n
    for k, (f, g) in enumerate(zip([order[0], *order], order)):
        if f == 0 and g == 1:
            speed.negate()                              # Time turns around here.
        way = (goal[g] @ goal[f].inverted()).to_exponential_map() if lag else V()
        for i in range(steps):
            u = (i+1)/steps
            aim = goal[f].slerp(goal[g], u) if lag else goal[0]
            gap = (aim @ now.inverted())
            gap = (gap if gap.w >= 0 else -gap).to_exponential_map()
            pull = 1+3*max(0., gap.length/most-.6)      # Stiffer toward the end of its way.
            speed += h*(stiff*pull*gap-2*damping*sqrt(stiff*pull)*(speed-way/dt)+pushes[f].lerp(pushes[g], u))
            now = Quaternion(speed*h) @ now
        gap = goal[g] @ now.inverted()
        gap = (gap if gap.w >= 0 else -gap).to_exponential_map()
        if gap.length > most:
            now = Quaternion(-gap*(most/gap.length)) @ goal[g]
        out[g] = now.copy()
    return out if lag else [q @ t for q, t in zip(out, turns)]


def _pushes(spots, ways, dt, reach, gain, limit):
    """What inertia does to a bone that is carried along: spots of its joint and the way it points, on each frame."""
    at = np.array([p[:] for p in spots])
    still = np.vstack((2*at[:1]-at[1:2], at, 2*at[-1:]-at[-2:-1]))
    hurry = (still[2:]-2*still[1:-1]+still[:-2])/dt**2
    hurry[1:-1] = (hurry[:-2]+2*hurry[1:-1]+hurry[2:])/4 if len(hurry) > 2 else hurry[1:-1]
    size = np.linalg.norm(hurry, axis=1, keepdims=True)
    hurry *= np.minimum(1, limit/np.maximum(size, 1e-9))
    return [way.cross(-V(a))*(gain/reach) for way, a in zip(ways, hurry)]


def follow(rig, amount=1.):
    """Rework the posed frames of a rig. Feet stay planted, and hands stay on what they touch."""
    frames = sorted(f for f in rig.posed if f is not None)
    size, dt, joints = rig._size(), rig.scene.render.fps_base/rig.scene.render.fps, rig.joints
    digits = {chain for own in (rig.plan.fingers or {}).values() for chain in own}
    loose = [links for chain, links in rig.plan.chains.items() if chain not in digits]
    planted = [n for spec in rig.limbs.values() if spec["planted"] for n in rig._above(spec["bones"][0])]
    trunk = [n for n in rig._above("head")[::-1] if n not in planted] if "head" in joints else []
    runs = np.split(frames, np.flatnonzero(np.diff(frames) != 1)+1) if frames else []
    changed = set()
    for run in (part.tolist() for part in runs):
        cuts = [0, *(k for k in range(1, len(run)) if (rig.posed[run[k]][rig.root][0]-rig.posed[run[k-1]][rig.root][0]).length > .35*size), len(run)]
        for a, b in zip(cuts, cuts[1:]):                # Somebody who jumps to another place starts anew.
            if b-a > 4:
                changed |= _run(rig, run[a:b], amount, size, dt, loose, trunk)
    if changed:
        for f in frames:
            rig._apply(f, rig.posed[f], changed)


def _run(rig, run, amount, size, dt, loose, trunk):
    joints, old = rig.joints, [rig.posed[f] for f in run]
    local = {n: [(tr[parent][1].transposed() if parent else Matrix.Identity(3)) @ tr[n][1] for tr in old] for n, (parent, *_) in joints.items()}
    new = [{} for _ in run]
    free = {}
    for arm, spec in rig.limbs.items():                 # Hands that touch something or play a recording stay as they are.
        if not spec["planted"]:
            for bone in spec["bones"][:2]:
                free[bone] = np.array([arm not in rig.held.get(f, ()) for f in run], float)
            wide = np.ones(9)/9
            calm = np.convolve(np.pad(free[spec["bones"][0]], 4, mode="edge"), wide, "valid")
            free.update(dict.fromkeys(spec["bones"][:2], np.minimum(calm, free[spec["bones"][0]])))
    live = np.array([f not in rig.recorded for f in run], float)
    springs = {}                                        # bone: (hertz, damping, lag, most, lever, gain, share of each frame)
    slow, tame = sqrt(1.7/size), 1. if rig.lively > 1 else .65       # People are firmer than cartoon animals.
    for links in loose:
        long = sum((joints[n][2]-joints[n][1]).length for n in links)
        hz = min(6., max(1.2, 1.45/sqrt(max(long, 1e-4))))
        for k, n in enumerate(links):
            springs[n] = hz*(1-.25*k/len(links)), .42, True, max(.18, min(.38, 1.1/len(links))), .7*long*max(.4, 1-k/len(links)), .45, None
    for n in trunk:
        springs[n] = 3.8*slow, .42, False, .10, .55*size, .9, live
    for n, share in free.items():
        first = joints[n][0] in trunk or joints[n][0] not in free
        springs[n] = (1.9 if first else 2.4)*slow, .45, False, .22, .42*size*(.75 if first else .5), .55, share*live
    moved = set()
    for n, (parent, start, end) in joints.items():
        base = [tr[parent] for tr in new] if parent else None
        spots = [p+t @ (start-joints[parent][1]) for p, t in base] if parent else [tr[n][0] for tr in old]
        if n not in springs or amount <= 0 or springs[n][6] is not None and not springs[n][6].any():
            fixed = not parent or parent not in moved
            for tr, was, spot, k in zip(new, old, spots, range(len(run))):
                tr[n] = was[n] if fixed else (spot, base[k][1] @ local[n][k])
            if not fixed:
                moved.add(n)
            continue
        hz, damping, lag, most, lever, gain, share = springs[n]
        turns = [(t @ m).to_quaternion() for (_, t), m in zip(base, local[n])] if parent else [tr[n][1].to_quaternion() for tr in old]
        ways = [(q @ (joints[n][2]-joints[n][1])).normalized() for q in turns]
        swung = _spring(turns, _pushes(spots, ways, dt, lever, gain, 45*size/1.7), dt, hz, damping, lag, most)
        for k, tr in enumerate(new):
            w = min(1., amount*(1 if share is None else tame*float(share[k])))
            turned = turns[k].slerp(swung[k], w)
            if n in ("neck", "head"):                   # Eyes hold on to what they look at while the body gives.
                turned = turned.slerp(old[k][n][1].to_quaternion(), .35 if n == "neck" else .65)
            tr[n] = spots[k], turned.to_matrix()
        moved.add(n)
    for arm, spec in rig.limbs.items():                 # A hand on a table stays there while the body settles.
        if spec["planted"] or spec["bones"][0] not in moved:
            continue
        first, second, hand = spec["bones"]
        for f, tr, was in zip(run, new, old):
            if arm in rig.held.get(f, ()) and "palm" in spec and getattr(rig, "shell", None):
                rig._bring(tr, arm, tr[first][0], was[second][0], was[hand][0])
                off = tr[hand][0]-was[hand][0]
                for n in (hand, *rig.shell["below"][hand]):
                    tr[n] = was[n][0]+off, was[n][1]
    for f, tr in zip(run, new):
        rig.posed[f] = tr
    return moved
