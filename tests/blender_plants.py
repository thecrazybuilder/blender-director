"""Check in Blender that grass, bushes and trees stand on the ground, leave paths free, move in the wind and take part in the haze. No rendering or download."""
import sys
from math import hypot
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
import land  # noqa: E402
import looks  # noqa: E402
import plants  # noqa: E402


def meadow(**settings):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end = 1, 48
    hill = land.ground(scene, size=(30, 30), hills=1., seed=4, stones=.1)
    looks.camera(scene, target=(0, 0, .5), azimuth=0, elevation=4, lens=35, height=3)
    return scene, hill, plants.grass(scene, hill, **settings)


def standing(scene, ob, frame):
    """Where the pieces of a scattered object stand on a frame, and the way each one points."""
    scene.frame_set(frame)
    rows = [i.matrix_world.copy() for i in bpy.context.evaluated_depsgraph_get().object_instances if i.is_instance and i.parent and i.parent.original == ob]
    return np.array([m.translation for m in rows]), np.array([(m.to_3x3() @ Vector((0, 0, 1))).normalized() for m in rows])


def grass_covers_the_ground():
    scene, hill, (grass, flowers) = meadow(flowers=4, avoid=((-1, -20, 1, 20), (5, 5, 2)))
    spots, _ = standing(scene, grass, 1)
    assert 4000 < len(spots) < 60000, len(spots)
    off = [abs(z+.01-land.height(hill, x, y)) for x, y, z in spots[::97]]
    assert max(off) < .02, f"{max(off):.3f} m off the ground"
    assert not ((np.abs(spots[:, 0]) < .99)).any(), "The path should stay free"
    assert not (np.hypot(spots[:, 0]-5, spots[:, 1]-5) < 1.6).any(), "The round clearing should stay free"
    camera = scene.camera.matrix_world.translation
    away = np.hypot(spots[:, 0]-camera.x, spots[:, 1]-camera.y)
    near, far = ((away < b) & (away > a) for a, b in ((1, 3), (10, 12)))
    assert near.sum()/8 > 2*far.sum()/44, "Grass should be thickest near the camera"
    count = len(standing(scene, flowers, 1)[0])
    assert 700 < count < 3600, f"{count} flowers"


def wind_moves_it():
    scene, _, (grass,) = meadow(area=(0, 0, 3))
    feet, up = standing(scene, grass, 1)
    later, bent = standing(scene, grass, 13)
    again, same = standing(scene, grass, 1)
    turned = np.degrees(np.arccos(np.clip((up*bent).sum(1), -1, 1)))
    assert np.abs(feet-later).max() < 1e-4, "Roots should stay where they are"
    assert np.allclose(up, same, atol=1e-6), "A frame should always look the same"
    assert 1 < turned.mean() < 15 and turned.max() < 35, (turned.mean(), turned.max())
    assert bent[:, 0].mean() > .02, "It should lean the way the wind blows"
    scene, _, (grass,) = meadow(area=(0, 0, 3), wind=None)
    assert np.allclose(standing(scene, grass, 1)[1], standing(scene, grass, 13)[1]), "No wind, no movement"


def trees_and_haze():
    scene, hill, _ = meadow(area=(0, 0, 2))
    made = plants.forest(scene, 14, ("ring", 0, 0, 8, 14), hill, height=(5, 7), kind="mixed", clear=((9, 0, 3),))
    points = np.array([made[0].matrix_world @ v.co for v in made[0].data.vertices])
    assert points[:, 2].max() < 9 and min(hypot(x-9, y) for x, y, _ in points) > 1.5, "The clearing should stay free"
    plants.bush(scene, (1, 1, land.height(hill, 1, 1)), 1.)
    tree = land.tree(scene, at=(-3, 0, land.height(hill, -3, 0)), height=5, leaves=2000, ground=hill, branches=5)
    crown = next(ob for ob in tree.children)
    spots, _ = standing(scene, crown, 1)
    assert 200 < len(spots) < 400 and np.abs(spots.mean(0)[:2]-np.array([-3, 0])).max() < 1.5 and spots[:, 2].min() > 1, spots.mean(0)
    land.air(scene, "day")
    plain = [m.name for ob in scene.objects if ob.get("soft") for m in ob.data.materials if not any(n.get("air") for n in m.node_tree.nodes)]
    assert not plain, f"No haze on {plain}"


def explains_what_is_wrong():
    scene, hill, _ = meadow(area=(0, 0, 1))
    for call, words in ((lambda: plants.grass(scene, 0.), "Give area="), (lambda: plants.grass(scene, hill, avoid=((0, 0, 90),)), "no room"),
                        (lambda: plants.forest(scene, 3, kind="palm"), "round, fir or mixed"), (lambda: plants.forest(scene, 3, (0, 0, 5, 5), hill, clear=((0, 0, 50),)), "no room")):
        try:
            call()
        except ValueError as error:
            assert words in str(error), error
        else:
            raise AssertionError(words)


for check in (grass_covers_the_ground, wind_moves_it, trees_and_haze, explains_what_is_wrong):
    check()
    print("ok", check.__name__, flush=True)
print("Passed plants")
