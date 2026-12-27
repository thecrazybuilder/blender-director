"""Check cartoon.py: every animal and monster stands on the ground at its height, has a closed skin, bends without tearing, looks, opens its mouth, walks and wears fur. No rendering."""
import os
import sys
import tempfile
import time
from pathlib import Path

import bmesh
import bpy
import numpy as np

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import anatomy  # noqa: E402
import cartoon  # noqa: E402
import faces  # noqa: E402
import rig_check  # noqa: E402
import rigs  # noqa: E402


def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def surface(who, frame):
    bpy.context.scene.frame_set(frame)
    body = who.parts[0]
    even = body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = np.array(body.matrix_world)
    return np.array([v.co[:] for v in even.data.vertices]) @ m[:3, :3].T+m[:3, 3]


def fails(call, words):
    try:
        call()
    except ValueError as error:
        assert words in str(error), error
    else:
        raise AssertionError(f"Expected an error with: {words}")


for kind, height in (("cat", .3), ("fox", .5), ("dog", .7), ("horse", 1.9), ("rabbit", 1.2), ("squirrel", .25), ("mouse", .1), ("bear", 1.8), ("monster", 3.)):
    scene = clear()
    who = cartoon.character(scene, kind.title(), kind, height, fur=None, detail=height/60)
    legs = [n for n, spec in who.limbs.items() if spec["planted"]]
    assert len(legs) == cartoon.BODIES[kind]["legs"]
    who.pose(1, look=(0, -9*height, .8*height))
    who.pose(2, look=(0, -9*height, .8*height), face={"mouth-open": 1.})
    who.pose(3, look=(0, -9*height, .8*height), face={"smile": 1.})
    here, there = (0, .5*height, 0), (0, -.5*height, 0)
    for f in range(4, 28):
        who.pose(f, **who.walk(here, there, (f-4)/23))
    who.finish()
    rest = surface(who, 1)
    skull = rest[np.abs(rest[:, 0]) < .01*height]
    assert abs(rest[:, 2].min()) < .012*height, (kind, "stands", rest[:, 2].min()/height)
    assert .95 < skull[:, 2].max()/height < 1.12, (kind, "is as tall as", skull[:, 2].max()/height)
    # The mouth opens downwards, a smile lifts its corners, and both eyes sit at the front of the head.
    lips = who.lips["rest"]
    near = np.linalg.norm(rest-lips[len(lips)//2], axis=1) < .06*height
    drop = rest[near, 2]-surface(who, 2)[near, 2]
    assert drop.max() > .012*height, (kind, "opens its mouth", drop.max()/height)
    corner = np.linalg.norm(rest-lips[0], axis=1) < .02*height
    assert (surface(who, 3)[corner, 2]-rest[corner, 2]).max() > .002*height, (kind, "smiles")
    assert len(who.eyes) == 2 and who.eyes[0]["middle"].y < who.plan["head"][1].y
    assert {"ear.L", "ear.R"} <= set(who.plan.chains) and ("tail" in who.plan.chains) == bool(cartoon.BODIES[kind]["tail"])
    # The feet stay on the ground while it walks.
    low = min(surface(who, f)[:, 2].min() for f in (8, 12, 16, 20))
    assert low > -.02*height, (kind, "sinks into the ground", low/height)
    colors = {bpy.context.scene.objects[who.parts[0].name].material_slots[f.material_index].name for f in who.parts[0].data.polygons}
    assert {f"{kind.title()} coat", f"{kind.title()} pale", f"{kind.title()} inner ear"} <= colors, (kind, colors)
    # Every joint bends to a hard pose without tearing the skin.
    with tempfile.TemporaryDirectory() as home:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(home)/"who.blend"))
        answer = rig_check.evaluate(str(Path(home)/"who.blend"), None, str(Path(home)/"poses.png"), home)
    assert answer["passed"], (kind, answer["problems"])
    print(kind, "ok", flush=True)

# Every head is one closed skin on its own, and changes to it are seen.
widths = []
for change in ({}, {"wide": 1.4}, {"muzzle": .7}, {"ears": None, "nose": None}):
    scene, plan = clear(), rigs.Plan()
    plan.bone("neck", None, (0, 0, -.2), (0, 0, 0)).bone("head", "neck", (0, 0, 0), (0, 0, .4))
    made = anatomy.head(plan, None, "fox", **change)
    for ob in made:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        assert all(e.is_manifold for e in bm.edges) and bm.calc_volume() > 0, (change, ob.name)
        bm.free()
    at = np.array([v.co[:] for v in made[0].data.vertices])
    widths.append((np.ptp(at[:, 0]), at[:, 1].min()))
    assert len(made.hard) == (0 if change.get("nose", 1) is None else 1) and len(made) == (1 if "ears" in change else 3)
assert widths[1][0] > 1.2*widths[0][0] and widths[2][1] < widths[0][1]-.1

# Short fur knows how the skin below it faces.
scene = clear()
who = cartoon.character(scene, "Pip", "mouse", .2, legs=4, build=1.3, tail=None, features={"ears": "round"}, detail=.004)
who.pose(1)
who.finish()
coat, = who.fur
even = coat.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
ways = np.empty(len(even.curves)*3)
even.attributes["Skin normal"].data.foreach_get("vector", ways)
ways = np.linalg.norm(ways.reshape(-1, 3), axis=1)
assert len(even.curves) > 6000 and (abs(ways-1) < .05).mean() > .98, ways
assert "tail" not in who.plan.chains and len([n for n in who.limbs]) == 4

# Every mood and everyday word works, on an animal as on a person.
assert set(faces.SAME.values()) <= set(faces.MOODS)
for mood in (*faces.MOODS, *faces.SAME):
    assert who._amounts({mood: 1.}), mood

# The skin above the eyes takes part: its inner end rises in worry and sinks in anger, and never cuts into an eye. Short legs take real steps.
scene = clear()
who = cartoon.character(scene, "Moss", "monster", 1.2, fur=None, detail=.016)
skin = max((ob for ob in who.parts if ob.type == "MESH"), key=lambda ob: len(ob.data.vertices))
eye = who.eyes[0]
rest = np.array([v.co[:] for v in skin.data.vertices])
middle, r, s = np.array(eye["middle"]), eye["size"], eye["sign"]
spots = [np.linalg.norm((rest-middle)[:, [0, 2]]-[k*s*r*.7, 1.45*r], axis=1)+9*(rest[:, 1] > middle[1]) for k in (-1, 1)]
inner, outer = (int(np.argmin(d)) for d in spots)
high = {}
for f, mood in enumerate(("angry", "worried", "surprised", "calm"), 1):
    who.pose(f, face={mood: 1.} if mood != "calm" else {})
who.finish(0)
for f, mood in enumerate(("angry", "worried", "surprised", "calm"), 1):
    scene.frame_set(f)
    keys = skin.data.shape_keys.key_blocks
    now = rest+sum(k.value*(np.array([p.co[:] for p in k.data])-rest) for k in keys[1:] if k.name.startswith("brow"))
    high[mood] = now[inner, 2]-rest[inner, 2], now[outer, 2]-rest[outer, 2]
    assert (np.linalg.norm(now-middle, axis=1) > .95*min(r, np.linalg.norm(rest-middle, axis=1).min())).all(), mood
assert high["angry"][0] < -.2*r and high["worried"][0] > .2*r > high["worried"][1]+.1*r and min(high["surprised"]) > .1*r and max(map(abs, high["calm"])) < .01*r, (high, r)
steps = who.walk_time((0, 2, 0), (0, 0, 0))/(.58*(.207/.85)**.28)
assert 9 < steps < 13, steps
# A hand closes around what it holds: every finger touches it, none sinks in, and it stays in the hand between its frames and rests outside of them.
def thing(name, radius, length):
    mesh, bm = bpy.data.meshes.new(name), bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=radius, radius2=radius, depth=length)
    bm.to_mesh(mesh)
    ob = bpy.data.objects.new(name, mesh)
    ob.location, ob.rotation_euler = (.6, -.4, .2), (.3, 1.1, 0)
    scene.collection.objects.link(ob)
    return ob


def fit(ob, radius, frame):
    """How close each finger comes to the thing, measured on the skin that is seen."""
    at, away = surface(who, frame), ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world.inverted()
    local = at @ np.array(away.to_3x3()).T+np.array(away.translation)
    off = np.hypot(local[:, 0], local[:, 1])-radius
    out = {}
    for chain in who.plan.fingers["arm.R"]:
        groups = who.parts[0].vertex_groups
        own = [groups[n].index for n in who.plan.chains[chain] if n in groups]
        out[chain] = off[[v.index for v in who.parts[0].data.vertices if sum(g.weight for g in v.groups if g.group in own) > .6]].min()
    return out


for name, radius in (("Stick", .014), ("Can", .036)):
    ob = thing(name, radius, .3)
    who.held_things = {}
    who.hold(ob, "arm.R")
    for f in (11, 12):
        who.pose(f, yaw=30*f, reach={"arm.R": who.spot("shoulder.R", 1)[0]+rigs.V((-.05, -.3, .02*f))})
    who.finish(0)
    gaps = fit(ob, radius, 11), fit(ob, radius, 12)
    assert all(-.009 < gap < .008 for some in gaps for gap in some.values()), (name, gaps)
    assert all(abs(gaps[0][c]-gaps[1][c]) < .002 for c in gaps[0]), "It slides in the hand"
who.held_things = {}
ob = who.hold(thing("Torch", .012, .4), "arm.R", 23, 26, at=(.6, -.4, .2), along=(0, 0, 1))
for f in range(20, 31):
    who.pose(f, at=(.1*f, 0, 0))
who.finish()
where = []
for f in (20, 23, 26, 30):
    scene.frame_set(f)
    where.append(ob.matrix_world.translation.copy())
assert (where[0]-where[1]).length < 1e-5 and (where[2]-where[3]).length < 1e-5 and abs((where[2]-where[1]).length-.3) < .02, where
fails(lambda: who.hold(ob, "leg.R"), "No human arm called leg.R")
# On twos: two frames show the same pose, also of the face and of what is in the hand, and the next two another one.
who.finish(hold=2)


def shown(frame):
    skin = surface(who, frame)
    return skin, np.array(ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world)


first = scene.frame_start
for a, b, still in ((22, 23, True), (24, 25, True), (23, 24, False)):
    for one, other in zip(shown(first+a), shown(first+b)):
        assert bool(np.abs(one-other).max() < 1e-6) == still, (a, b, np.abs(one-other).max())
fails(lambda: who.finish(hold=0), "whole number of frames")

fails(lambda: cartoon.character(scene, "X", "unicorn"), "kind is one of")
fails(lambda: cartoon.character(scene, "X", "cat", wings=2), "No setting called wings")
fails(lambda: cartoon.character(scene, "X", "cat", features={"horn": 1}), "not horn")
fails(lambda: cartoon.character(scene, "X", "cat", legs=3), "legs is 2 or 4")
fails(lambda: who.pose(1, face={"blue": 1.}), "No expression called blue")
fails(lambda: cartoon.character(scene, "X", "cat", .3, fur=.5), "up to 0.12 meters")

# In a film the slow calculations are kept, and every build is the same to the last digit.
with tempfile.TemporaryDirectory() as folder:
    looks, seconds = [], []
    for turn in range(4):
        os.environ["BLENDER_DIRECTOR_KEPT"] = folder if turn else ""
        if turn == 3:                                   # A damaged file is made again.
            for path in Path(folder).glob("*.npz"):
                path.write_bytes(path.read_bytes()[:200])
        since, who = time.time(), cartoon.character(clear(), "Ash", "fox", .5, fur=None)
        seconds.append(time.time()-since)
        body = who.parts[0].data
        looks.append((np.array([v.co[:] for v in body.vertices]), sorted((v.index, g.group, g.weight) for v in body.vertices for g in v.groups)))
        assert turn == 0 or len(list(Path(folder).iterdir())) > 5
    os.environ.pop("BLENDER_DIRECTOR_KEPT")
    assert all((look[0] == looks[0][0]).all() and look[1] == looks[0][1] for look in looks[1:]), "The builds differ"
    assert seconds[2] < .7*seconds[1], seconds
print("cartoon ok")
