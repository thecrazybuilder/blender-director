"""Check paws.py: hands with separate fingers that curl, feet flat on the ground, and one closed skin with the body. No rendering."""
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Vector as V

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import paws  # noqa: E402
import rigs  # noqa: E402


def limb(a, b, r1, r2):
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=r1, radius2=r2, depth=(b-a).length, location=(a+b)/2, rotation=(b-a).to_track_quat("Z", "Y").to_euler())
    return bpy.context.object


def someone(fingers, toes, thick, both=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene, plan, parts = bpy.context.scene, rigs.person(1.7), []
    for name, (_, a, b) in plan.items():
        if name in ("pelvis", "spine", "chest", "neck", "head"):
            parts.append(limb(a, b, .12, .12))
        elif not name.endswith(("hand", "foot", "toes")):
            parts.append(limb(a, b, .055, .040 if name.endswith("lower") else .05))
    for side in (".L", ".R"):
        parts += paws.hand(plan, "arm"+side, None, fingers=fingers, thick=thick, wrist=.04)
        parts += paws.foot(plan, "leg"+side, None, toes=toes, thick=thick, ankle=.05)
    extra = [paws.claws(plan)] if toes else []
    count = len(plan.tips)
    body = rigs.fuse(scene, "Body", parts, detail=.014)
    return rigs.Rig("Someone", scene, plan, [body, *extra]), body, extra, count


def skin(rig, body, frame, **pose):
    rig.pose(frame, **pose)
    bpy.context.scene.frame_set(frame)
    even = body.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    return np.array([v.co[:] for v in even.vertices])


for fingers, toes, thick in ((4, 5, .9), (3, 3, 1.35), (2, 0, 1.1)):
    rig, body, extra, tips = someone(fingers, toes, thick)
    assert tips == 2*(fingers+1+toes), tips
    bm = bmesh.new()
    bm.from_mesh(body.data)
    assert all(e.is_manifold for e in bm.edges) and bm.calc_volume() > 0, "The skin has holes"
    seen, islands = set(), 0
    for v in bm.verts:
        if v not in seen:
            islands, todo = islands+1, [v]
            seen.add(v)
            while todo:
                for e in todo.pop().link_edges:
                    for w in e.verts:
                        if w not in seen:
                            seen.add(w)
                            todo.append(w)
    bm.free()
    assert islands == 1, f"{islands} separate pieces"
    # The fingers are apart at their tips and as thick as they were built.
    plan, digits = rig.plan, rig.plan.fingers["arm.L"]
    assert len(digits) == fingers+1 and len(rig.curl["arm.L"]) == 3*(fingers+1)
    ends = [plan[plan.chains[c][2]] for c in digits]
    at = np.array([v.co[:] for v in body.data.vertices])
    groups = {g.index: g.name for g in body.vertex_groups}
    main = np.array([groups[max(v.groups, key=lambda g: g.weight).group] for v in body.data.vertices])
    for chain, (_, a, b) in zip(digits, ends):
        own = main == plan.chains[chain][2]
        assert own.sum() > 40, (chain, own.sum())
        far = rigs._segment(at[own], np.array(a), np.array(b))
        assert np.median(far) > .006*thick, (chain, np.median(far))
    # Feet stand on the ground.
    foot = np.array([n.startswith("leg.L") and n.endswith(("foot", "toes")) for n in main])
    assert abs(at[foot, 2].min()) < .006 and (at[foot, 2] < .008).sum() > 30
    # In the air a fist brings the fingertips to the palm and a flat hand takes them away. The body stays.
    tip = [np.linalg.norm(at-np.array(b), axis=1).argmin() for _, _, b in ends[1:]]
    root = np.array(plan["arm.L hand"][2])
    base = np.linalg.norm(at-root, axis=1).argmin()
    flat, rest, fist = (skin(rig, body, f, grip={"arm.L": g}, reach={"arm.L": (.5, -.3, 1.1)}) for f, g in ((1, -1), (2, 0), (3, 1)))
    reach = [np.linalg.norm(p[tip]-p[base], axis=1).mean() for p in (flat, rest, fist)]
    assert min(reach[:2]) > 1.25*reach[2], reach
    inward = (fist-rest)[tip].mean(0)
    assert (flat-rest)[tip].mean(0) @ inward < 0, "A flat hand bends like a fist"
    assert np.abs(fist-rest)[main == "head"].max() < 1e-5
    # The arms hang, and the palms look at the thighs.
    down = rig.pose(None)
    assert (down["arm.L hand"][0]-down["arm.L upper"][0]).normalized().z < -.93
    assert rig.limbs["arm.L"]["palm"].x < -.6, rig.limbs["arm.L"]["palm"]
    if extra:
        claw = extra[0]
        moved = [np.array([v.co[:] for v in claw.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices]) for f in (2, 3) if not bpy.context.scene.frame_set(f)]
        assert np.linalg.norm(moved[1]-moved[0], axis=1).max() > .02, "The claws do not follow the fingers"
for call, words in ((lambda p: paws.hand(p, "arm.L", fingers=7), "2, 3 or 4"), (lambda p: paws.hand(p, "leg.L"), "No human arm"), (lambda p: paws.foot(p, "arm.L"), "No leg"), (paws.claws, "first")):
    try:
        call(rigs.person())
    except ValueError as error:
        assert words in str(error), error
    else:
        raise AssertionError(words)
# When the fine hand cannot be united with the body, the whole body still gets its skin, only coarser.
bpy.ops.wm.read_factory_settings(use_empty=True)
plan, join = rigs.person(1.7), rigs._join
_, a, b = plan["arm.L lower"]
made = [limb(a, b, .055, .04), *paws.hand(plan, "arm.L", wrist=.04)]
rigs._join = lambda skins: None
try:
    whole = np.array([v.co[:] for v in rigs.fuse(bpy.context.scene, "Arm", made, detail=.012).data.vertices])
finally:
    rigs._join = join
assert len(whole) > 500 and whole[:, 2].min() < plan["arm.L hand"][2].z and whole[:, 2].max() > a.z-.01, "The hand got lost"
# The paw of an animal.
plan = rigs.animal()
for leg in ("front.L", "hind.L"):
    ankle, toe = (V(plan[leg+" foot"][i]) for i in (1, 2))
    made, = paws.foot(plan, leg, toes=4, ankle=.03)
    at, detail = np.array([v.co[:] for v in made.data.vertices]), made["detail"]
    paw = rigs.fuse(bpy.context.scene, "Paw", [made], detail=.014)
    bm = bmesh.new()
    bm.from_mesh(paw.data)
    start, todo = {bm.verts[:][0]}, [bm.verts[:][0]]
    while todo:
        for e in todo.pop().link_edges:
            todo += [w for w in e.verts if w not in start]
            start.update(e.verts)
    assert len(start) == len(bm.verts), f"The paw of {leg} is in pieces"
    bm.free()
    assert at[:, 2].min() > -1e-6 and at[:, 2].max() > ankle.z and detail < .01
    assert at[:, 1].min() < toe.y < at[at[:, 2] < .01, 1].max(), "The paw is not under the toes"
print("paws ok")
