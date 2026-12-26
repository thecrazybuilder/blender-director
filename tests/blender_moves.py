"""Check recorded movement on a rig in Blender: size, planted feet, loops and changes from one to another. No rendering or download."""
import os
import sys
import tempfile
from math import cos, radians, sin
from pathlib import Path

import bpy
import numpy as np

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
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


def explains_what_is_wrong():
    rig = person(1.75)
    for recording, words in (("50_09", "Save it first"), ("50_04", "no part that repeats")):
        try:
            rig.act(recording, 0, loop=True)
        except (ValueError, FileNotFoundError) as error:
            assert words in str(error), error
        else:
            raise AssertionError(f"{recording} should be refused")


CHECKS = (walks_with_planted_feet_at_any_size, lying_down_does_not_change_how_someone_stands, loops_the_busy_part_without_a_jolt, one_movement_flows_into_the_next, mirrors_and_adds_to_a_recording, explains_what_is_wrong)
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
