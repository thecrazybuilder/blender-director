"""Check recorded movement on a rig in Blender: size, planted feet, loops and changes from one to another. No rendering or download."""
import os
import sys
import tempfile
from math import ceil, cos, radians, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
import land  # noqa: E402
import moves  # noqa: E402
import rigs  # noqa: E402
import walker  # noqa: E402

FPS = 24


def person(height):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return rigs.Rig("Someone", bpy.context.scene, rigs.person(height=height))


def path_of(rig, poses, bones):
    """Where the joints are on every frame."""
    out = []
    for pose in poses:
        tr = rig.pose(None, **pose)
        out.append([tuple(tr[b][0]) for b in bones])
    return np.array(out)


def ankles(rig):
    return [spec["bones"][2] for spec in rig.limbs.values() if spec["planted"]]


def jolt(points):
    """Strongest change of speed between two frames, in m/s per frame."""
    return np.linalg.norm(np.diff(points, 2, axis=0), axis=2).max()*FPS


def walks_with_planted_feet_at_any_size():
    for height in (1.2, 1.9):
        rig = person(height)
        times = [k/FPS for k in range(72)]
        for yaw in (0, 90):
            points = path_of(rig, [rig.act("50_01", t, at=(1, 2, 0), yaw=yaw) for t in times], [rig.root, *ankles(rig)])
            leg = np.mean([rig.leg_length(n) for n, s in rig.limbs.items() if s["planted"]])
            assert np.allclose(points[0, 0, :2], (1, 2), atol=1e-4), points[0, 0]
            gone = points[-1, 0, :2]-points[0, 0, :2]
            speed = np.linalg.norm(gone)/times[-1]
            assert abs(speed/(1.3*leg/.86)-1) < .06, f"{height} m: {speed:.2f} m/s with legs of {leg:.2f} m"
            ahead = np.array([sin(radians(yaw)), -cos(radians(yaw))])
            assert gone @ ahead/np.linalg.norm(gone) > .995, f"walks toward {gone}"
        for foot in points.transpose(1, 0, 2)[1:]:
            low = foot[:, 2] < foot[:, 2].min()+.004*height
            slide = np.linalg.norm(np.diff(foot[:, :2], axis=0), axis=1)[low[1:] & low[:-1]]*FPS
            assert low.mean() > .15 and np.median(slide) < .05, f"{low.mean():.2f} planted, slides {np.median(slide):.3f} m/s"
        assert not [m for m in rig.misses if m[2] > .02], rig.misses[:3]


def lying_down_does_not_change_how_someone_stands():
    """The floor and the soles come from the upright part. Lying on the back once left people hovering on their toes."""
    rig = person(1.75)
    bones = [rig.root, *ankles(rig)]
    times = [k/FPS for k in range(60)]
    alone, before = (path_of(rig, [rig.act(name, t) for t in times], bones) for name in ("50_01", "50_05"))
    assert np.abs(alone-before).max() < .012, f"off by {np.abs(alone-before).max():.3f} m"
    knees = [spec["bones"][1] for spec in rig.limbs.values() if spec["planted"]]
    lying = path_of(rig, [rig.act("50_05", 6+k/FPS) for k in range(9*FPS)], knees)
    assert jolt(lying) < .6, f"knees jump by {jolt(lying):.2f} m/s in one frame"


def loops_the_busy_part_without_a_jolt():
    rig = person(1.75)
    bones = [rig.root, "head", *ankles(rig)]
    once = path_of(rig, [rig.act("50_02", k/FPS) for k in range(60)], bones)
    long = path_of(rig, [rig.act("50_02", k/FPS, loop=True) for k in range(30*FPS)], bones)
    speed = np.linalg.norm(long[-1, 0]-long[0, 0])/30
    first = np.linalg.norm(once[-1, 0]-once[0, 0])/2.5
    assert abs(speed/first-1) < .08, f"loop {speed:.2f} m/s, recording {first:.2f} m/s"
    assert abs(long[-1, 0, 0]) < .3, "the loop drifts sideways"
    assert jolt(long) < jolt(once)*1.25, f"jolts of {jolt(long):.2f} against {jolt(once):.2f}"


def one_movement_flows_into_the_next():
    rig = person(1.75)
    bones = [rig.root, "head", *ankles(rig)]
    script = [(0, "50_01", {"loop": True}), (2, "50_03", {"loop": True, "yaw": 90}), (5, "50_01", {"loop": True, "yaw": -90, "mirror": True})]
    whole = path_of(rig, [rig.perform(k/FPS, script, at=(0, 3, 0)) for k in range(7*FPS)], bones)
    alone = jolt(path_of(rig, [rig.act("50_03", k/FPS, loop=True) for k in range(3*FPS)], bones))
    assert jolt(whole) < alone*1.8, f"jolts of {jolt(whole):.2f} against {alone:.2f}"
    middle = whole[100, 0]-whole[70, 0]
    assert middle[0] > 5*abs(middle[1]), f"should head for +X, goes {middle}"
    end = whole[-1, 0]-whole[-20, 0]
    assert -end[1] > 5*abs(end[0]), f"should head for -Y, goes {end}"


def blends_finger_curl_once():
    """A running hand keeps its grip through a cut. Each hand can override it independently."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    plan = rigs.person()
    for side in (".L", ".R"):
        arm, finger = "arm"+side, "index"+side
        hand = arm+" hand"
        base = plan[hand][2]
        plan.chain(finger, hand, [base, base+Vector((0, 0, -.04))])
        plan.fingers[arm] = {finger: dict(axis=Vector((0, 1, 0)), bends=[(20, 0, 80)])}
    rig = rigs.Rig("Runner", bpy.context.scene, plan)

    def curls(pose):
        tr = rig.pose(None, **pose)
        return np.array([tr["arm"+side+" hand"][1].transposed() @ tr["index1"+side][1] for side in (".L", ".R")])

    run = rig.act("50_03", 1.)
    amount = run["move"]["grip"]["arm.L"]
    assert amount > .05, amount
    original = curls(run)
    other = dict(run, grip={"arm.L": -.5})
    for w in (0., .5, 1.):
        same = rig.blend(run, run, w)
        assert np.allclose(curls(same), original, atol=1e-5), w
        expected = {"arm.L": amount*(1-w)-.5*w, "arm.R": amount}
        assert np.allclose(curls(rig.blend(run, other, w)), curls(dict(grip=expected)), atol=1e-5), w
        mixed = rig.blend(same, dict(grip={"arm.L": 1.}), w)
        expected = {"arm.L": amount*(1-w)+w, "arm.R": amount*(1-w)}
        assert np.allclose(curls(mixed), curls(dict(grip=expected)), atol=1e-5), w
    assert np.allclose(curls(dict(same, grip={"arm.L": 0.})), curls(dict(run, grip={"arm.L": 0.})), atol=1e-5)
    assert np.allclose(curls(run), original, atol=1e-5)


def mirrors_and_adds_to_a_recording():
    rig = person(1.75)
    left, right = ankles(rig)
    a, b = (path_of(rig, [rig.act("50_01", t, mirror=m) for t in (.3, .8)], [rig.root, left, right]) for m in (False, True))
    a -= a[:, :1]
    b -= b[:, :1]
    assert np.allclose(a[:, 1]*(-1, 1, 1), b[:, 2], atol=.02), "mirroring should swap the legs"
    hand = next(s["bones"][2] for s in rig.limbs.values() if not s["planted"])
    arm = next(n for n, s in rig.limbs.items() if not s["planted"])
    pose = rig.act("50_01", .5)
    root = pose["move"]["root"]
    goal = (root.x+.25, root.y-.35, root.z+.2)
    held = rig.pose(None, reach={arm: goal}, **pose)
    assert (held[hand][0]-rigs.V(goal)).length < .01, "a hand should reach a prop during a recording"
    turned = rig.pose(None, turn={"head": (0, 0, 40)}, **pose)["head"][1] @ rigs.V((0, -1, 0))
    plain = rig.pose(None, **pose)["head"][1] @ rigs.V((0, -1, 0))
    assert 35 < np.degrees(turned.angle(plain)) < 45


def plays_bigger_without_breaking():
    """More force means longer steps and more lean, never sliding feet, twisted knees or a lost rhythm."""
    rig = person(1.75)
    limbs = [spec for spec in rig.limbs.values() if spec["planted"]]
    bones = [rig.root, *ankles(rig), *(spec["bones"][1] for spec in limbs), *(spec["bones"][0] for spec in limbs), "head", "chest"]
    times, seen = [k/FPS for k in range(72)], {}
    for force in (1, 1.3, 1.6):
        poses = [rig.act("50_03", t, loop=True, force=force) for t in times]
        points = path_of(rig, poses, bones)
        for foot in (1, 2):
            low = points[:, foot, 2] < points[:, foot, 2].min()+.007
            slide = np.linalg.norm(np.diff(points[:, foot, :2], axis=0), axis=1)[low[1:] & low[:-1]]*FPS
            assert low.mean() > .15 and np.median(slide) < .06, f"force {force}: {low.mean():.2f} planted, slides {np.median(slide):.3f} m/s"
            hip, knee, ankle = (points[:, k] for k in (foot+4, foot+2, foot))
            line = (ankle-hip)/np.linalg.norm(ankle-hip, axis=1, keepdims=True)
            aside = knee-hip-line*((knee-hip)*line).sum(1, keepdims=True)
            assert (aside[:, 1] < .012).all(), f"force {force}: a knee bends backward by {aside[:, 1].max():.3f} m"
        lean = np.degrees(np.arctan2(-(points[:, -2]-points[:, 0])[:, 1], (points[:, -2]-points[:, 0])[:, 2])).mean()
        seen[force] = -(points[-1, 0]-points[0, 0])[1], lean, points[:, 1:3, 2].max()
    take = moves.Take(Path(moves.FOLDER)/"50_03.bvh")
    for force in (1.3, 2):                              # A knee on the wrong side once twisted the thigh and tore the trousers.
        shape = []
        for t in (take, moves.forceful(take, force)):
            for side in ("Left", "Right"):
                line, knee = (t.place[side+n]-t.place[side+"UpLeg"] for n in ("Foot", "Leg"))
                line = line/np.linalg.norm(line, axis=1, keepdims=True)
                aside = knee-line*(knee*line).sum(1, keepdims=True)
                shape.append(np.sign(aside[:, 1])*np.linalg.norm(aside, axis=1))
        assert np.allclose(shape[:2], shape[2:], atol=.02*take.leg), f"force {force} moves the knees to another side of the leg"
    once, film, wild = seen.values()
    assert 1.12 < film[0]/once[0] < 1.25 and 1.28 < wild[0]/once[0] < 1.45, [s[0] for s in seen.values()]
    assert film[1] > once[1]+2 and wild[1] > film[1]+2 and film[2] > once[2]+.005, seen
    try:
        rig.act("50_03", 0, force=5)
    except ValueError as error:
        assert "force" in str(error)
    else:
        raise AssertionError("A force of 5 should be refused")


def travels_one_way_through_several_recordings():
    rig = person(1.75)
    script = [(0, "50_01", {"loop": True, "heading": 30}), (1.5, "50_03", {"loop": True}), (3, "50_01", {"loop": True, "yaw": 5})]
    points = path_of(rig, [rig.perform(k/FPS, script) for k in range(5*FPS)], [rig.root])[:, 0]
    for a, b, way in ((6, 34, 30), (42, 70, 30), (80, 118, 35)):
        x, y, _ = points[b]-points[a]
        assert abs(np.degrees(np.arctan2(x, -y))-way) < 4, (way, np.degrees(np.arctan2(x, -y)))


def shoulders_rise_with_the_arms():
    """A hand overhead lifts the shoulder beside the neck, one in front brings it forward, and one that hangs leaves it alone."""
    rig = person(1.75)
    arm = "arm.L"
    joint, _, wrist = (rig.joints[n][1] for n in rig.limbs[arm]["bones"])
    far = .96*rig.leg_length(arm)
    where = lambda way: rig.pose(None, reach={arm: joint+rigs.V(way).normalized()*far})[rig.limbs[arm]["bones"][0]][0]-joint
    up, front, side, down = (where(way) for way in ((.1, 0, 1), (.05, -1, 0), (1, 0, 0), (.2, 0, -1)))
    assert .04 < up.z < .12 and up.x < 0 and .005 < side.z < .6*up.z and front.y < -.01 and down.length < .002, (up, front, side, down)
    near = rig.pose(None, reach={arm: joint+rigs.V((-.06, -.16, .12))})[rig.limbs[arm]["bones"][0]][0]-joint
    assert near.z < .4*up.z, "A hand at the face hardly lifts the shoulder"
    reach = {arm: joint+rigs.V((0, 0, far))}
    still, moved = (rig.pose(None, reach=reach, turn={"shoulder.L": (0, 2, 0)}, shrug=on)[rig.limbs[arm]["bones"][0]][0]-joint for on in (False, True))
    assert still.length < .01 and moved.z > .04, "A breath that turns a shoulder a little does not stop it from rising, and shrug=False does"
    # Once a movement was blended, its shoulders do not rise a second time.
    pose = dict(reach={arm: joint+rigs.V((0, 0, far))})
    once, again = (rig.pose(None, **p)[rig.limbs[arm]["bones"][0]][0] for p in (pose, rig.blend(pose, pose, .5)))
    assert (once-again).length < 1e-4, (once, again)


def walks_over_hills():
    """Feet land on the ground whichever way it leans, stay clear of it in between, and the body does not jerk."""
    ways = (("walk", (0, 1.6, 0), (0, -1.6, 0)), ("walk", (0, -1.6, 0), (0, 1.6, 0)), ("act", (0, 1.6, 0), None))
    for plan, slope, stones, (how, start, end) in ((p, s, r, w) for p in (rigs.person(height=1.75), rigs.animal()) for s, r in ((.35, 0), (.2, .5)) for w in ways):
        if how == "act" and "pelvis" in plan and "hind.L" in plan.limbs:
            continue
        bpy.ops.wm.read_factory_settings(use_empty=True)
        rig, last = rigs.Rig("Someone", bpy.context.scene, plan), 72
        hill = land.ground(bpy.context.scene, size=(8, 8), hills=.5*stones, wide=3, stones=stones, block=.5, seed=3, shape=lambda x, y: -slope*y)
        toes, swing, body = [], [], []
        for k in range(last):
            flat = rig.act("50_01", k/FPS, at=start) if how == "act" else rig.walk(start, end, k/(last-1))
            level, tr = rig.pose_only(flat), rig.pose(None, **rig.on(hill, **flat))
            body.append([tuple(tr[rig.root][0])])
            for spec in rig.limbs.values():
                if spec["planted"]:
                    bone = spec["bones"][2]
                    _, ankle, tip = rig.joints[bone]
                    was, now = (t[bone][0]+t[bone][1] @ (Vector((tip.x, tip.y, 0))-ankle) for t in (level, tr))
                    (toes if was.z < .003 else swing if was.z > .02 else []).append(now.z-land.height(hill, now.x, now.y))
        what = f"{how} on a slope of {slope} with stones {stones} toward {end}"
        assert len(toes) > 50 and max(toes) < .06 and np.mean(np.abs(toes)) < .010 and min(toes) > -.015, (what, max(toes), np.mean(toes), min(toes))
        assert min(swing) > -.005, (what, min(swing))
        assert jolt(np.array(body)) < .8, (what, jolt(np.array(body)))
        assert not [m for m in rig.misses if m[2] > .025], (what, rig.misses[:3])
        assert abs(body[-1][0][2]-body[0][0][2]+slope*(body[-1][0][1]-body[0][0][1])) < .12, what
    # Stairs. Soles stay level on them.
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig = rigs.Rig("Someone", bpy.context.scene, rigs.person(height=1.75))
    tr = rig.pose(None, **rig.on(lambda x, y: .16*ceil((-y-.05)/.3), tilt=False, at=(0, 0, -.05), reach={"leg.L": (.1, -.25, 0), "leg.R": (-.1, .05, 0)}))
    left, right = (tr[f"leg.{s} foot"] for s in "LR")
    assert abs(left[0].z-right[0].z-.16) < .002 and (left[1].col[2]-Vector((0, 0, 1))).length < .01, (left, right)
    try:
        rig.on(land.ground(bpy.context.scene, size=(2, 2)), at=(5, 0, 0))
    except ValueError as error:
        assert "no ground" in str(error), error
    else:
        raise AssertionError("Walking off the ground should be refused")


def explains_what_is_wrong():
    rig = person(1.75)
    for recording, words in (("50_09", "Save it first"), ("50_04", "no part that repeats")):
        try:
            rig.act(recording, 0, loop=True)
        except (ValueError, FileNotFoundError) as error:
            assert words in str(error), error
        else:
            raise AssertionError(f"{recording} should be refused")


CHECKS = (walks_with_planted_feet_at_any_size, lying_down_does_not_change_how_someone_stands, loops_the_busy_part_without_a_jolt, one_movement_flows_into_the_next, mirrors_and_adds_to_a_recording,
          blends_finger_curl_once, plays_bigger_without_breaking, travels_one_way_through_several_recordings, shoulders_rise_with_the_arms, walks_over_hills, explains_what_is_wrong)
with tempfile.TemporaryDirectory() as film:
    home = Path(film)/moves.FOLDER
    home.mkdir(parents=True)
    for name, settings in {"50_01": {}, "50_02": dict(seconds=3, still=3), "50_03": dict(speed=1.6, rate=120), "50_04": dict(seconds=.4),
                           "50_05": dict(still=1, lies=11)}.items():
        (home/f"{name}.bvh").write_text(walker.recording(**settings))
    os.chdir(film)
    for check in CHECKS:
        check()
        print("ok", check.__name__, flush=True)
    os.chdir("/")
