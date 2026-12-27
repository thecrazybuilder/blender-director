"""Check fur.py: hair covers the skin in its colors, follows the body and leaves eyes, lips and mouth free. No rendering."""
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector as V
from mathutils.bvhtree import BVHTree

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import faces
import fur
import rigs


def paint(name, color):
    mat = bpy.data.materials.new(name)
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    return mat


def ball(at, size, mat):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, location=at)
    ob = bpy.context.object
    ob.scale = size
    ob.data.materials.append(mat)
    return ob


def hairs(ob):
    """Points of the drawn hairs as (hair, point, xyz)."""
    bpy.context.view_layer.update()
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    out = np.empty(len(even.data.points)*3, np.float32)
    even.data.position_data.foreach_get("vector", out)
    m = np.array(even.matrix_world)
    return (out.reshape(-1, 3) @ m[:3, :3].T+m[:3, 3]).reshape(len(even.data.curves), -1, 3)


def skin(ob):
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    return BVHTree.FromPolygons([even.matrix_world @ v.co for v in even.data.vertices], [p.vertices[:] for p in even.data.polygons])


def beast():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    red, pale = paint("Red", (.6, .05, .02)), paint("Pale", (.8, .8, .8))
    parts = [ball((0, .04, .02), (.20, .17, .24), red), ball((0, .02, .28), (.12, .11, .20), red), ball((0, 0, .55), (.20, .18, .18), red), ball((0, -.12, .47), (.12, .09, .08), pale)]
    plan = rigs.Plan().bone("chest", None, (0, .02, 0), (0, .02, .2)).bone("neck", "chest", (0, .02, .2), (0, .01, .4)).bone("head", "neck", (0, .01, .4), (0, 0, .73))
    body = rigs.fuse(scene, "Beast", parts, detail=.012)
    who = faces.Creature("Beast", scene, plan, [body], eyes={"at": (.085, .60), "size": .045}, mouth={"at": .465, "wide": .15})
    return who, body


who, body = beast()
coat, = fur.grow(who, length=.03)
who.pose(1)
lines = hairs(coat)
saved = len(coat.data.curves)
assert saved > 5000 and len(lines) == 7*saved, (saved, len(lines))
root, tip = lines[:, 0], lines[:, -1]
long = np.linalg.norm(np.diff(lines, axis=1), axis=2).sum(1)
assert .01 < np.median(long) < .035 and long.max() < .06, (np.median(long), long.max())
tree = skin(body)
far = np.array([tree.find_nearest(V(p))[3] for p in root[::97].tolist()])
assert np.quantile(far, .98) < .006, "Hairs float beside the skin"
assert np.mean([tree.find_nearest(V(p))[3] for p in tip[::97].tolist()]) > .004, "Hairs lie inside the skin"
# On the neck fur points down, and on the back of the head away from the nose.
neck = (root[:, 2] > .24) & (root[:, 2] < .32)
assert (tip-root)[neck, 2].mean() < -.008
# Short around the mouth, nothing on the eyes and in the mouth.
nose = np.linalg.norm(root-np.array([0, -.2, .47]), axis=1) < .06
assert np.median(long[nose]) < .55*np.median(long[neck])
for e in who.eyes:
    near = np.linalg.norm(root-np.array(e["middle"]), axis=1)
    assert near.min() > .95*e["size"], near.min()/e["size"]
# The colors of the skin, a little darker and not all the same.
tone = np.empty(len(coat.data.points)*4, np.float32)
coat.data.attributes["Shade"].data.foreach_get("color", tone)
tone = tone.reshape(saved, -1, 4)[:, 2, :3]
assert .6 < (tone[:, 0] > 5*tone[:, 1]).mean() < .97 and np.std(tone[:, 0]) > .01
# It follows the head and an open mouth.
who.pose(2, turn={"head": (0, 0, 70)}, face={"mouth-open": 1})
now, tree = hairs(coat), skin(body)
far = np.array([tree.find_nearest(V(p))[3] for p in now[::97, 0].tolist()])
assert np.quantile(far, .98) < .007, np.quantile(far, .98)
chin = (root[:, 2] < .44) & (root[:, 2] > .41) & (root[:, 1] < -.14)
assert np.linalg.norm(now[chin, 0]-root[chin], axis=1).min() > .02
bend = np.linalg.norm(np.diff(now, axis=1), axis=2).sum(1)/np.maximum(long, 1e-6)
assert .97 < np.median(bend) < 1.03 and np.quantile(bend, .99) < 1.3
try:
    fur.grow(who, length=.03)
except ValueError as error:
    assert "already" in str(error)
else:
    raise AssertionError("Fur twice")
# A shaggy, soft coat with a mop of hair on the head.
shaggy = beast()
if isinstance(shaggy, tuple):
    shaggy = shaggy[0]
mop, = fur.grow(shaggy, length=.03, plush="long", crown=2.)
lines = hairs(mop)
size, root = np.linalg.norm(np.diff(lines, axis=1), axis=2).sum(1), lines[:, 0]
print("mop", size.max(), np.quantile(size, .5))
assert size.max() > 1.6*.03 and mop.data.materials[0].name.startswith("Long soft fur")
# A plain object, here a scaled rug with one color for all.
rug = ball((2, 0, 0), (.5, .5, .1), paint("Rug", (.1, .1, .1)))
bpy.context.view_layer.update()
coat, = fur.grow(rug, length=.05, color=(.02, .3, .9), dense=.5)
lines = hairs(coat)
assert np.abs(lines.reshape(-1, 3).mean(0)-(2, 0, 0)).max() < .05 and .02 < np.median(np.linalg.norm(np.diff(lines, axis=1), axis=2).sum(1)) < .06
print("fur ok")
