"""Check eyes, lids, brows and mouths that faces.py gives to creatures. Runs in a separate Blender process, no rendering."""
import sys
from math import atan2, degrees
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector as V

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import faces
import rigs


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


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


def bust(scene, snout=False, **face):
    """Shoulders, a neck and a head, with a pale muzzle or a long snout."""
    fur, pale = paint("Fur", (.5, .25, .1)), paint("Pale", (.8, .75, .7))
    parts = [ball((0, .04, .02), (.20, .17, .24), fur), ball((0, .02, .28), (.12, .11, .20), fur), ball((0, 0, .55), (.20, .18, .18), fur)]
    parts += [ball((0, -.18, .49), (.085, .22, .075), pale)] if snout else [ball((0, -.12, .47), (.12, .09, .08), pale)]
    plan = rigs.Plan().bone("chest", None, (0, .02, 0), (0, .02, .2)).bone("neck", "chest", (0, .02, .2), (0, .01, .4)).bone("head", "neck", (0, .01, .4), (0, 0, .73))
    for s, side in rigs.SIDES:
        plan.chain("ear"+side, "head", [(s*.11, .02, .68), (s*.13, .02, .75), (s*.15, .02, .82)])
    body = rigs.fuse(scene, "Beast", parts, detail=.012)
    return faces.Creature("Beast", scene, plan, [body], **face), body


def points(ob):
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    out = np.empty(len(even.data.vertices)*3)
    even.data.vertices.foreach_get("co", out)
    return out.reshape(-1, 3)


def seen(at):
    """The object that a viewer in front sees there."""
    bpy.context.view_layer.update()
    hit = bpy.context.scene.ray_cast(bpy.context.evaluated_depsgraph_get(), V((at[0], -3, at[1])), V((0, 1, 0)))
    return hit[4].name if hit[0] else ""


EYES = {"at": (.085, .60), "size": .045}


def eyes():
    beast, _ = bust(fresh(), eyes=EYES, brows={"color": (.1, .05, .02)})
    left, right = beast.joints["eye.L"][1], beast.joints["eye.R"][1]
    assert (left-V((-right.x, right.y, right.z))).length < 1e-4 and abs(left.z-.60) < 1e-6
    beast.pose(1)
    assert "eye.L" in seen((.085, .60)) and "eye.R" in seen((-.085, .60)), seen((.085, .60))
    beast.pose(2, blink=1)
    for x in (-.02, 0, .02):
        assert "lid" in seen((.085+x, .60)) and "lid" in seen((-.085+x, .60)), "A closed eye still shows"
    # The pupils really point at what the creature looks at, also when the whole body turns.
    for yaw, goal in ((0, (.3, -2, .5)), (0, (-.4, -1.2, .9)), (40, (1.4, -1.3, .4))):
        beast.pose(3, yaw=yaw, look=goal, attention=.7)
        bpy.context.view_layer.update()
        for e in beast.eyes:
            m = e["eye"].matrix_world
            way = (m.to_3x3() @ V((0, -1, 0))).normalized()
            assert degrees(way.angle(V(goal)-m.translation)) < 3, (yaw, goal, degrees(way.angle(V(goal)-m.translation)))
    # Someone beside it: the head follows and the eyes stop at the end of their way.
    beast.pose(4, look=(3, .5, .6))
    assert all(abs(beast.eyes[k]["eye"].rotation_euler.z) < .9 for k in (0, 1))
    # Both eyes move as one: they never drift apart, wherever the creature looks or without anything to look at.
    def apart():
        bpy.context.view_layer.update()
        (a, b) = ((e["eye"].matrix_world.to_3x3() @ V((0, -1, 0))).normalized() for e in sorted(beast.eyes, key=lambda e: e["sign"]))
        return degrees(atan2(b.x, -b.y)-atan2(a.x, -a.y))
    for goal in (None, (-4, -1, .6), (4, -1, .6), (0, -9, .6), (0, -.5, .6), (-2, -2, 1.5)):
        beast.pose(5, look=goal, attention=0)
        assert -17 < apart() < .5, (goal, apart())
    calm, scared = (max(beast.alive(t/24, face={"afraid": much})["blink"] for t in range(24*20)) for much in (0, 1))
    assert calm > .9 and scared < .05, "Wide eyes do not blink"
    shut = [max(beast.alive(t/24)["blink"] for t in range(a, a+24*8)) for a in range(0, 24*40, 24*8)]
    assert min(shut) > .9, shut
    assert any(abs(v) > 5 for t in range(24*14) for v in beast.alive(t/24)["curve"]["ear.L"]), "The ears never move"


def moods():
    beast, _ = bust(fresh(), eyes=EYES, brows={"color": (.1, .05, .02)}, mouth={"at": .465, "wide": .15, "teeth": (.9, .9, .8)})
    body = beast.lips["ob"]
    keys = body.data.shape_keys.key_blocks

    def corner():
        """Height of the skin around the left corner of the mouth, against rest."""
        beast.pose(None)
        rest = points(body)
        return np.argsort(np.linalg.norm(rest-rest[lips][rest[lips][:, 0].argmax()], axis=1))[:12], rest
    flat, more = (np.empty(len(body.data.vertices)*3) for _ in range(2))
    keys["Basis"].data.foreach_get("co", flat)
    keys["mouth-open"].data.foreach_get("co", more)
    moved = (more-flat).reshape(-1, 3)
    lips = np.flatnonzero(moved[:, 2] < .6*moved[:, 2].min())
    near, rest = corner()
    for mood, low, high in (("happy", .006, .06), ("sad", -.06, -.006)):
        beast.pose(None, face={mood: 1})
        up = (points(body)-rest)[near, 2].mean()
        assert low < up < high, (mood, up)
    beast.pose(None, face={"mouth-open": 1})
    now = points(body)
    drop = rest[lips, 2].mean()-now[lips, 2].mean()
    assert .025 < drop < .10, drop
    assert np.linalg.norm(now-rest, axis=1).max() < .12
    head = now[:, 2] > .62                              # The top of the head and the shoulders stay.
    assert np.abs(now-rest)[head | (now[:, 2] < .2)].max() < 2e-4
    assert {"Mouth", "Tongue", "Teeth"} <= {m.name.split(".")[0] for m in body.data.materials}
    beast.pose(None, turn={"head": (0, 0, 60)}, face={"mouth-open": 1})
    turned = points(body)                               # The mouth, the tongue and the teeth turn with the head.
    index = {m.name.split(".")[0]: i for i, m in enumerate(body.data.materials)}
    for name in ("Mouth", "Tongue", "Teeth"):
        own = sorted({v for f in body.data.polygons if f.material_index == index[name] for v in f.vertices})
        a, b = now[own]-now[own].mean(0), turned[own]-turned[own].mean(0)
        assert np.abs(np.linalg.norm(a, axis=1)-np.linalg.norm(b, axis=1)).max() < 2e-4, name
    # Expressions made for people work, and mistakes are explained.
    for mood in (*faces.MOODS, *faces.SOUNDS):
        beast.pose(None, face={mood: .7})
    feeling = beast.feel(1.5, [(0, {"happy": .5}, (0, -2, .5)), (1, {"afraid": .8}, (1, -2, .5))])
    beast.pose(1, **feeling)
    for wrong in ({"blue": 1}, {"happy": 3}):
        try:
            beast.pose(None, face=wrong)
        except ValueError:
            continue
        raise AssertionError(wrong)


def snouts():
    """A long snout opens like a jaw, and its lips stay together at the corners."""
    beast, body = bust(fresh(), snout=True, eyes=EYES, mouth={"at": .475, "wide": .44, "teeth": (.9, .9, .8), "fangs": True})
    beast.pose(None)
    rest = points(body)
    beast.pose(None, face={"mouth-open": 1})
    now = points(body)
    front = rest[:, 1] < rest[:, 1].min()+.05
    fall = (rest-now)[front, 2]
    assert fall.max() > .06 and fall.min() < .004, (fall.min(), fall.max())
    a, b = np.array([e.vertices[:] for e in body.data.edges]).T
    was, new = (np.linalg.norm(p[a]-p[b], axis=1) for p in (rest, now))
    assert (new > 6*np.maximum(was, .002)).mean() < .002, "The skin tears"


def choices():
    scene = fresh()
    beast, body = bust(scene, eyes={"at": (0, .60), "size": .07, "pupil": "wide", "tall": 1.2, "lids": (.2, .3, .1)}, brows={"color": (0, 0, 0)})
    assert [e["bone"] for e in beast.eyes] == ["eye.L"] and len(beast.brows) == 1
    beast.pose(1, look=(0, -2, .6), face={"angry": 1}, blink=.3)
    hat = ball((0, 0, .78), (.1, .1, .05), paint("Hat", (1, 0, 0)))
    beast.attach(hat, "head")
    bpy.context.view_layer.update()
    before = hat.matrix_world.translation.copy()
    assert (before-V((0, 0, .78))).length < 1e-4 or beast.posed[1]["head"][1].to_euler().x, before
    beast.pose(2, turn={"head": (0, 0, 90)}, at=(1, 0, 0))
    scene.frame_set(2)
    assert abs(hat.matrix_world.translation.x-1) < .02 and abs(degrees(hat.matrix_world.to_euler().z)-90) < 1
    # A beak or a robot's jaw is an object of its own.
    scene = fresh()
    jaw = ball((0, -.2, .44), (.08, .1, .02), paint("Beak", (1, .6, 0)))
    beast, _ = bust(scene, eyes=EYES, mouth={"jaw": jaw, "hinge": (-.08, .45)})
    beast.pose(1)
    bpy.context.view_layer.update()
    assert (jaw.matrix_world.translation-V((0, -.2, .44))).length < 1e-4
    beast.pose(1, face={"mouth-open": .6})
    bpy.context.view_layer.update()
    assert jaw.matrix_world.translation.z < .40
    for wrong, word in (({"mouth": {"at": .465, "wide": 3.}}, "too wide"), ({"mouth": {"at": 9., "wide": .1}}, "no skin"), ({"eyes": {"at": (.08, .6)}}, "size"),
                        ({"eyes": {**EYES, "colour": 1}}, "colour"), ({"brows": {"color": (0, 0, 0)}}, "eyes")):
        try:
            bust(fresh(), **wrong)
        except ValueError as error:
            assert word in str(error), error
            continue
        raise AssertionError(wrong)


def colors():
    """Colors of fused parts meet in a clean line."""
    _, body = bust(fresh())
    mesh = body.data
    sides = {}
    for f in mesh.polygons:
        for key in f.edge_keys:
            sides.setdefault(key, []).append(f.material_index)
    border = [key for key, kinds in sides.items() if len(set(kinds)) > 1]
    near = {}
    for a, b in border:
        near.setdefault(a, []).append(b)
        near.setdefault(b, []).append(a)
    bends = []
    for v, ends in near.items():
        assert len(ends) == 2, "The border branches"
        a, b = (mesh.vertices[e].co-mesh.vertices[v].co for e in ends)
        bends.append(180-degrees(a.angle(b)))
    assert len(border) > 40 and np.mean(bends) < 16, (len(border), np.mean(bends))
    assert all(len(sides[key]) == 2 for key in sides), "The skin has holes"


for check in (eyes, moods, snouts, choices, colors):
    check()
    print(check.__name__, "ok")
