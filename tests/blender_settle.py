"""Check follow-through and body language: tails and ears lag and come to rest, feet and touching hands stay, moods bend the body, a wave clears the head. No rendering."""
import sys
from math import degrees
from pathlib import Path

import bpy
from mathutils import Vector as V

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import cartoon  # noqa: E402
import rigs  # noqa: E402


def make(kind, height, **options):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 24
    return cartoon.character(scene, "Ann", kind, height, fur=None, detail=height/45, **options)


def off(who, before, bone, frame):
    return degrees((who.posed[frame][bone][1] @ before[frame][bone][1].transposed()).to_quaternion().angle)


# A cat runs 1.5 meters in about a second and stops.
cat = make("cat", .3)
for f in range(1, 97):
    cat.pose(f, **cat.walk((0, 1.5, 0), (0, 0, 0), min(1, (f-1)/30)))
before = dict(cat.posed)
cat.finish()
feet = [spec["bones"][2] for spec in cat.limbs.values()]
assert max((cat.posed[f][n][0]-before[f][n][0]).length for f in before if f for n in feet) < 1e-6, "Feet must stay planted"
tip = cat.plan.chains["tail"][-1]
swing = [off(cat, before, tip, f) for f in range(1, 97)]
assert 8 < max(swing) < 75, max(swing)
assert max(swing[31:45]) > 3 and max(swing[78:]) < 1, "The tail swings on after the stop and comes to rest"
hasty, calmer = (max(degrees((all_[f][tip][1] @ all_[f-1][tip][1].transposed()).to_quaternion().angle) for f in range(2, 97)) for all_ in (before, cat.posed))
assert calmer < .7*hasty, "The tail must not whip"
cat.scene.frame_set(20)
assert (cat.rig.pose.bones[tip].head-cat.posed[20][tip][0]).length < 1e-4, "The keys show the new pose"

# Turned off, nothing changes.
cat = make("cat", .3)
for f in range(1, 31):
    cat.pose(f, **cat.walk((0, 1.5, 0), (0, 0, 0), (f-1)/30))
before = dict(cat.posed)
cat.finish(follow=0)
assert all(off(cat, before, n, 20) < 1e-3 for n in cat.joints)

# A hand on a spot stays there while the body jolts, and the free arm swings.
bear = make("bear", 1.8)
hand = bear.limbs["arm.L"]["bones"][2]
spot = bear.joints[bear.limbs["arm.L"]["bones"][0]][1]+V((.10, -.42, 0))
for f in range(1, 61):
    bear.pose(f, at=(0, -.10*rigs.ease((f-12)/6), -.06*rigs.ease((f-12)/6)), reach={"arm.L": spot, **bear._stay((0, 0, 0), 0)})
before = dict(bear.posed)
bear.finish()
assert max((bear.posed[f][hand][0]-before[f][hand][0]).length for f in range(1, 61)) < .004
free = bear.limbs["arm.R"]["bones"][0]
assert 1 < max(off(bear, before, free, f) for f in range(12, 40)) < 25

# Feelings move the body, more when asked, and a mood word with no body part leaves it alone.
def stand(mood, **more):
    tr = bear.pose(None, **bear.feel(3., [(0, {}), (.5, {**mood, **more})]))
    return tr["head"][0], degrees((tr["head"][1] @ V((0, -1, 0))).angle(V((0, 0, -1)))-1.5707963)
calm, sad, joy = stand({}), stand({"sad": 1}), stand({"happy": 1})
assert calm[0].z-sad[0].z > .05 and calm[1]-sad[1] > 15 and joy[0].z > sad[0].z+.05, (calm, sad, joy)
assert abs(stand({"sad": 1}, body=0)[0].z-calm[0].z) < .02
wave = bear.wave(.5)                                    # A mood leaves the arm that waves alone.
glad = bear.feel(3., [(0, {"afraid": 1})], **wave)["turn"]
assert abs(glad[bear.limbs["arm.R"]["bones"][1]][0]-wave["turn"][bear.limbs["arm.R"]["bones"][1]][0]) < 8, (glad, wave["turn"])
assert bear.feel(3., [(0, {"afraid": 1})])["turn"][bear.limbs["arm.L"]["bones"][1]][0] < -40

# A raised hand is beside the head and its ears.
for kind in ("monster", "bear"):
    who = make(kind, 1.2)
    ear = max(abs(who.posed[None][n][0].x) if None in who.posed else abs(who.joints[n][2].x) for n in who.joints if n.startswith("ear"))
    tr = who.pose(None, **who.wave(.45))
    wrist = tr[who.limbs["arm.R"]["bones"][2]][0]
    assert -wrist.x > min(ear, .3) and wrist.z > tr[who.limbs["arm.R"]["bones"][0]][0].z, (kind, wrist, ear)
print("settle ok")
