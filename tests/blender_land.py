"""Run in Blender: blender -b --factory-startup --python-exit-code 1 -P tests/blender_land.py. Natural sets, falling stones, air and drift."""
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector as V

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import effects  # noqa: E402
import land  # noqa: E402
import looks  # noqa: E402
import rigs  # noqa: E402


def fresh(frames=1):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.frame_end = frames
    return bpy.context.scene


def points(ob):
    bpy.context.view_layer.update()
    out = np.empty(3*len(ob.data.vertices), np.float32)
    ob.data.vertices.foreach_get("co", out)
    out = out.reshape(-1, 3)
    assert np.isfinite(out).all(), ob.name
    m = np.array(ob.matrix_world)
    return out @ m[:3, :3].T+m[:3, 3]


def blocks_join():
    """Neighbouring blocks meet in a slope. A jump would tear the surface into streaks."""
    line = np.stack([np.linspace(0, 9, 9000), np.full(9000, .3), np.full(9000, .7)], 1)
    for detail in (0, .08):
        out, crack, shade = land.broken(line, 3, detail)
        assert np.abs(np.diff(out)).max() < .05, np.abs(np.diff(out)).max()
        assert out.std() > .15 and crack.min() >= 0 and crack.max() <= 1 and 0 <= shade.min() <= shade.max() <= 1


def places():
    scene = fresh()
    floor = land.ground(scene, (16, 12), hills=.5, stones=.4, flat=[(2, 1, 1)], detail=.06)
    p = points(floor)
    assert np.allclose(np.ptp(p, 0)[:2], (16, 12), atol=.01) and .1 < np.ptp(p[:, 2]) < 1.5
    level = p[np.hypot(p[:, 0]-2, p[:, 1]-1) < .9]
    assert np.ptp(level[:, 2]) < .001, "People need level ground where they stand"
    slope = land.ground(scene, (8, 8), shape=lambda x, y: .5*x, hills=0, stones=0, detail=.1)
    assert abs(land.height(slope, 2, 0)-1) < .02 and land.height(slope, 50, 0) is None and land.height(3, 0, 0) == 3

    stone = land.rock(scene, (1, 2, .5), (1.4, 1., .8), sunk=0, turn=0)
    bpy.context.view_layer.update()
    p = points(stone)
    assert np.allclose(np.ptp(p, 0), (1.4, 1., .8), rtol=.06) and abs(p[:, 2].min()-.5) < .05, (np.ptp(p, 0), p.min(0))
    some = land.rocks(scene, 40, (-6, -5, 6, 5), (.1, .5), floor, avoid=[(0, 0, 2)])
    assert len(some) == 40 and all(ob.location.xy.length > 2 for ob in some)
    assert all(-.1 < ob.location.z-land.height(floor, *ob.location.xy) < .5 for ob in some)
    assert len({ob.data for ob in some}) <= 7, "Copies share their shapes"

    wall = land.cliff(scene, [(-4, 0), (0, .5), (4, 0)], drop=5, depth=3, detail=.06)
    p = points(wall)
    assert p[:, 2].max() < .6 and p[:, 2].min() < -4.5 and abs(land.height(wall, 0, 2)) < .35, "The top is level and the face falls away"
    front = [f.normal for f in wall.data.polygons if -4 < wall.data.vertices[f.vertices[0]].co.z < -1]
    assert np.mean([n.y < 0 for n in front]) > .8, "The face looks at the viewer"

    hall = land.cave(scene, [(0, -8, 2), (0, 0, 2), (1, 8, 2)], 2.5, floor=.8, detail=.09)
    inside = land.height(hall, 0, 0, 2)
    assert -.9 < inside < 1.2, inside
    middle = V((0, 0, 2))
    assert np.mean([f.normal.dot(middle-f.center) > 0 for f in hall.data.polygons if abs(f.center.y) < 1]) > .8, "Walls face the people inside"

    far = land.mountains(scene, (0, 200, -10), 200, 50, 80, detail=1)
    p = points(far)
    assert 25 < p[:, 2].max()+10 < 80 and p[:, 1].min() > 155

    oak = land.tree(scene, (1, 1, land.height(floor, 1, 1)), 6, .25, ground=floor, leaves=300, branches=6)
    bpy.context.view_layer.update()
    p = points(oak)
    assert 5 < np.ptp(p[:, 2]) < 11
    roots = p[(np.hypot(p[:, 0]-1, p[:, 1]-1) > 1.1) & (p[:, 2] < 1)]
    assert len(roots) > 100 and max(abs(z-land.height(floor, x, y)) for x, y, z in roots[::9]) < .2, "Roots follow the ground"
    assert len(oak.children) == 1 and len(oak.children[0].data.vertices) == 42           # Twigs with leaves.
    assert all(ob.data.color_attributes.get("Shade") for ob in scene.objects if ob.type == "MESH" and not ob.get("soft"))

    again = land.rock(fresh(), seed=5), land.rock(bpy.context.scene, seed=5)
    assert np.allclose(*(points(ob) for ob in again)) and again[0].active_material == again[1].active_material
    try:
        land.ground(bpy.context.scene, (400, 400), detail=.1)
    except ValueError as error:
        assert "detail" in str(error)
    else:
        raise AssertionError("A set that would fill the memory should be refused")


def falling():
    scene = fresh(96)
    floor = land.ground(scene, (20, 20), hills=.3, stones=.2, detail=.08)
    stones = [land.rock(scene, (x, 0, 3+x*.4), (.9-.15*x, .6, .5), seed=x+1, level=4) for x in range(4)]
    start = [ob.location.copy() for ob in stones]
    hits = land.fall(scene, stones, 5, floor, push=lambda ob: (0, -1, 0))
    assert all(h and 10 < h < 70 for h in hits), hits
    for ob, at in zip(stones, start):
        lows, places_ = [], []
        for f in range(1, 97, 5):
            scene.frame_set(f)
            p = points(ob)
            low = p[p[:, 2].argmin()]
            lows.append(low[2]-land.height(floor, ob.location.x, ob.location.y, ob.location.z+1))
            places_.append((ob.location.copy(), ob.rotation_quaternion.copy()))
        assert (places_[0][0]-at).length < .01 and lows[0] > 2, "It waits where it was"
        assert min(lows) > -.12 and abs(lows[-1]) < .06, lows
        (a, r), (b, s) = places_[-2:]
        assert (a-b).length < .001 and r.rotation_difference(s).angle < .01, "It lies still at the end"
        spots = points(ob)
        under = spots[spots[:, 2] < spots[:, 2].min()+.06*np.ptp(spots[:, 2])+.02]
        assert np.ptp(under[:, :2], 0).min() > .1, "It lies on a side and does not balance on a tip"


def grown_shapes():
    """Roots crawl and sink in, dripstone stands or hangs, crystals point where asked and shine."""
    scene = fresh()
    floor = land.ground(scene, (12, 12), hills=.5, stones=.2, detail=.06)
    p = points(land.root(scene, [(-3, 0), (0, 1), (3, 0)], .12, ground=floor))
    above = np.array([q[2]-land.height(floor, *q[:2]) for q in p[::23]])
    assert -.6 < above.min() < -.02 and .05 < above.max() < .45 and p[:, 0].min() < -2.8 and p[:, 0].max() > 2.7, (above.min(), above.max())
    free = points(land.root(scene, [(0, 0, 5), (.2, 0, 3)], .05, branches=0))
    assert 2.9 < free[:, 2].min() < 3.1 and 4.9 < free[:, 2].max() < 5.1
    stands, hangs = (points(land.dripstone(scene, (0, 0, 4), 2, .3, hang=hang, seed=4)) for hang in (False, True))
    assert 5.8 < stands[:, 2].max() < 6.2 and stands[:, 2].min() > 3.8 and 1.8 < hangs[:, 2].min() < 2.2 and hangs[:, 2].max() < 4.2
    wide = [np.ptp(p[np.abs(p[:, 2]-z) < .1], 0)[0] for p, z in ((stands, 4.1), (stands, 5.6))]
    assert wide[0] > 2*wide[1], wide
    down = land.crystals(scene, (1, 0, 3), .6, 7, way=(0, 0, -1))
    assert 2.35 < points(down)[:, 2].min() < 2.5 and down.children[0].type == "LIGHT" and not land.crystals(scene, glow=0).children


def heavy_hits():
    """Dust and chips begin on the frame of the hit, fly out, and are gone or lie still at the end. Steps raise dust under the feet."""
    scene = fresh(100)
    for ob in effects.hit(scene, (1, 0, 0), 20, 1.5):
        chip = ob.name.startswith("Chip")
        shown, places_ = [], []
        for f in (5, 19, 26, 90, 100):
            scene.frame_set(f)
            shown.append(not ob.hide_render)
            places_.append(np.array(ob.location))
        assert not any(shown[:2]) and shown[2] and shown[-1] == chip, (ob.name, shown)
        assert np.linalg.norm(places_[2]-[1, 0, 0]) > .02 and places_[-1][2] > -.05
        if chip:
            assert np.linalg.norm(places_[-1]-places_[-2]) < .01 and places_[-1][2] < .12, places_
    stone = land.rock(scene, (0, 0, 3), .4, level=3)
    before = len(scene.objects)
    first, = land.fall(scene, [stone], 2, dust=.8)
    puffs = list(scene.objects)[before:]
    scene.frame_set(first-1)
    assert puffs and all(ob.hide_render for ob in puffs)
    scene.frame_set(first+4)
    assert any(not ob.hide_render for ob in puffs)
    scene = fresh(72)
    body = rigs.person(1.7)
    who = rigs.Rig("Walker", scene, body)
    end = who.walk_time((0, 4, 0), (0, 0, 0))
    for f in range(1, 73):
        who.pose(f, **who.walk((0, 4, 0), (0, 0, 0), min(1, (f-1)/24/end)))
    found = effects.steps(scene, who)
    assert len(found) >= 4 and all(a[1] != b[1] for a, b in zip(found, found[1:])), found
    assert all(abs(who.where(limb, f).z-who.where(limb, 1).z) < .07 for f, limb, _ in found), found


def air_and_light():
    scene = fresh(24)
    land.rock(scene)
    camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(camera)
    camera.location, camera.rotation_euler, scene.camera = (0, -6, 1), (np.pi/2, 0, 0), camera
    specks = land.drift(scene, 20, (-2, -2, 0), (2, 2, 3), glow=2)
    for f in (1, 12, 24):
        scene.frame_set(f)
        assert all(-2.01 < ob.location.x < 2.01 and -.01 < ob.location.z < 3.01 for ob in specks)
    lamp = land.rock(scene, (3, 0, 0), name="Lamp")
    lamp.data.materials.clear()
    lamp.data.materials.append(bpy.data.materials.new("Lamp"))
    lamp.data.materials[0].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 3
    land.air(scene, sun=(120, 20), valley=(-2, -20))
    kinds = [scene.objects[n].data.materials[0].cycles.emission_sampling for n in ("Rock", "Lamp")]
    assert kinds == ["NONE", "AUTO"], f"Haze must not turn a rock into a lamp, nor a lamp off: {kinds}"
    count = [len(m.node_tree.nodes) for m in bpy.data.materials]
    land.air(scene, sun=(120, 20))
    assert [len(m.node_tree.nodes) for m in bpy.data.materials] == count, "Calling it twice must not add the haze twice"
    for time in land.SKIES:
        world = land.air(scene, time, sun=150, low=(0, 10))
        assert max(world["zenith"]) < max(world["horizon"]) and world["sun"][1] > .3, time
    for wrong in (dict(horizon="evening"), dict(near=20, far=10), dict(clouds=3), dict(low=(0, 0))):
        try:
            land.air(scene, **wrong)
        except ValueError:
            continue
        raise AssertionError(f"{wrong} should be refused")
    # Light on a person follows the sun: behind them it draws the edge, in its color.
    land.air(scene, "sunset", sun=140)
    key, _, rim = looks.subject_light(scene, scene.objects["Rock"], (0, 0, .5))
    assert rim.location.y > 0 and rim.location.x > .3 and key.location.x < 0 and key.location.y < 0, (key.location, rim.location)
    assert rim.data.color[0] > 2*rim.data.color[2] and key.data.color[2] > .5*key.data.color[0]
    land.air(scene, "day", sun=40)
    key, _, rim = looks.subject_light(scene, scene.objects["Rock"], (0, 0, .5))
    assert key.location.x > 0 and key.location.y < 0 and key.data.color[0] > key.data.color[2], "The sun in front is the key"
    lights = looks.subject_light(scene, scene.objects["Rock"], (0, 0, .5), side=-50)
    key, _, rim = (looks.Vector(x.location) for x in lights)
    assert key.x < 0 and key.y < 0 and rim.x > 0 and rim.y > 0, "Key from the front left, rim from behind on the right"
    assert all(list(x.light_linking.receiver_collection.objects) == [scene.objects["Rock"]] for x in lights)
    looks.handheld(camera, 1, 24, 0, hits=[(10, 1)])
    turns = []
    for f in range(1, 25):
        scene.frame_set(f)
        turns.append(np.degrees(np.linalg.norm(camera.delta_rotation_euler)))
    assert max(turns[:9]) < 1e-4 and np.argmax(turns) == 9 and turns[-1] < .15*turns[9], turns


for check in (blocks_join, places, grown_shapes, falling, heavy_hits, air_and_light):
    check()
    print("ok", check.__name__)
print("Passed natural sets")
