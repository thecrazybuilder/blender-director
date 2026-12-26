"""Check climb.py: palms and soles are on the bar, the body lies on the right side of it, holds do not slip while somebody climbs, and errors are clear. No rendering."""
import sys
from pathlib import Path

import bpy
from mathutils import Vector as V

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import cartoon  # noqa: E402
import touch  # noqa: E402

BRANCH, POLE = ((-1, 0, 2), (1, 0, 2.1)), ((0, 0, 0), (0, 0, 3))


def make(kind, height):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = 24
    return cartoon.character(bpy.context.scene, "Ann", kind, height, fur=None, detail=height/45)


def off(point, bar):
    a, way = V(bar[0]), (V(bar[1])-V(bar[0])).normalized()
    return ((point-a)-way*(point-a).dot(way)).length


def held(who, limb, tr):
    """The middle of the palm, or the spot of the sole below the toes."""
    spec = who.limbs[limb]
    at, turned = tr[spec["bones"][2]]
    if "palm" in spec:
        middle, _, _, flesh = touch._hand(who, limb)
        return at+turned @ (middle+spec["palm"]*flesh)
    tip = who.joints[spec["toes"]][1] if "toes" in spec else who.joints[spec["bones"][2]][2]
    return at+turned @ (V((tip.x, tip.y, 0))-who.joints[spec["bones"][2]][1])


def fails(call, words):
    try:
        call()
    except ValueError as error:
        assert words in str(error), error
    else:
        raise AssertionError(f"Expected an error with: {words}")


who = make("squirrel", 1.2)
arms, legs = ("arm.L", "arm.R"), ("leg.L", "leg.R")
for name, bar, options, limbs in (("under", BRANCH, dict(thick=.036), arms+legs), ("on", BRANCH, dict(way="on", thick=.10), arms+legs), ("pole", POLE, dict(way=(0, 1, 0), thick=.04), arms+legs),
                                  ("trunk", POLE, dict(way=(1, 0, 0), thick=.18), arms+legs), ("hang", BRANCH, dict(way="hang", thick=.036, kick=20), arms)):
    who.misses.clear()
    tr = who.pose(None, **who.cling(bar, 1., **options))
    assert max([m for _, _, m in who.misses], default=0) < .03, (name, who.misses)
    for limb in limbs:
        assert abs(off(held(who, limb, tr), bar)-options["thick"]) < .035, (name, limb, off(held(who, limb, tr), bar))
    belly = tr["chest"][0]
    if name in ("under", "hang"):
        assert belly.z < 1.98, name
    if name == "on":
        assert belly.z > 2.1 and tr["head"][0].x > tr["pelvis"][0].x+.1
    if name == "trunk":
        assert belly.x > .2 and tr["head"][0].z > tr["pelvis"][0].z
assert who.pose(None, **who.cling(BRANCH, 1., head=-1))["head"][0].x < who.pose(None, **who.cling(BRANCH, 1.))["head"][0].x
assert (held(who, "arm.L", who.pose(None, **who.cling(((-1, 0, 2), (1, 0, 2)), 1., way="ledge", yaw=180)))-V((0, 0, 2))).length < .35

# One arm lets go and hangs down, and may do something else.
tr = who.pose(None, **who.cling(BRANCH, 1., free=("arm.R",)))
assert off(held(who, "arm.L", tr), BRANCH) < .08 and tr["arm.R hand"][0].z < tr["arm.R upper"][0].z
waving = who.pose(None, **who.hands(1., {"arm.R": [(.5, (.15, -.12, 1.84))]}, **who.cling(BRANCH, 1., free=("arm.R",))))
assert (held(who, "arm.R", waving)-V((.15, -.12, 1.84))).length < .09 and off(held(who, "arm.L", waving), BRANCH) < .08

# Climb a pole for 3 seconds. A hand or foot that holds stays where it is, and nothing jumps.
spots = {limb: [] for limb in arms+legs}
for f in range(1, 73):
    t = (f-1)/24
    tr = who.pose(f, **who.feel(t, [(0, {"happy": .5}, (0, -3, 2))], **who.cling(POLE, .8+.22*t, way=(0, 1, 0), thick=.04)))
    for limb in spots:
        spots[limb].append(held(who, limb, tr))
for limb, row in spots.items():
    moves = [(b-a).length for a, b in zip(row, row[1:])]
    still = sum(m < .006 for m in moves)/len(moves)
    assert row[-1].z-row[0].z > .5 and max(moves) < .13 and still > .4, (limb, still, max(moves))
who.finish()

# On four legs, and what cannot work.
cat = make("cat", .4)
tr = cat.pose(None, **cat.cling(POLE, 1., way=(0, 1, 0), thick=.03))
assert tr["head"][0].z > tr["pelvis" if "pelvis" in tr else cat.root][0].z+.1 and max(m for *_, m in cat.misses+[(0, 0, 0.)]) < .02
fails(lambda: cat.cling(BRANCH, 1., way="hang"), "with arms")
fails(lambda: cat.cling(POLE, 1.), "straight up")
fails(lambda: cat.cling(POLE, 1., way="beside"), "way is under")
fails(lambda: cat.cling(POLE, 1., way="on", free=("arm.L",)), "No limb called arm.L")
fails(lambda: cat.cling((POLE[0], POLE[0]), 1.), "two or more")
print("climb ok")
