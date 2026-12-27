"""Build small scenes with one deliberate fault each and see whether faults.py finds that one and nothing else. No rendering or download."""
import json
import sys
from math import sin
from pathlib import Path

import bpy
import numpy as np

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts")]
import actors  # noqa: E402
import faults  # noqa: E402
import looks  # noqa: E402
import plants  # noqa: E402


def scene_with(height=0., still=False, target=1.45, view=2.2, turn=18.):
    """Someone who stands on a floor, breathes and looks past the camera."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.frame_start, scene.frame_end, scene.render.fps = 1, 60, 24
    scene.render.resolution_x, scene.render.resolution_y = 1280, 720
    bpy.ops.mesh.primitive_plane_add(size=40)
    bpy.context.object.name = "Floor"
    someone = actors.Human("Ada", scene)
    for f in range(1, 61, 1 if not still else 59):
        someone.pose(f, hips=(0, 0 if still else .012*sin(f/9), .905))
    someone.rig.location.z = height
    looks.camera(scene, target=(0, 0, target), azimuth=turn, elevation=2, lens=50, height=view)
    return scene, someone


def box(name, at, size):
    bpy.ops.mesh.primitive_cube_add(size=1, location=at)
    ob = bpy.context.object
    ob.name, ob.scale = name, size
    return ob


def told(scene):
    found, _ = faults.scan(scene, [10, 30, 50])
    rows = faults.gather("s", found)
    json.dumps(rows)
    return " | ".join(row["fault"] for row in rows)


def quiet():
    for settings in ({}, dict(view=.8), dict(view=6, target=1), dict(turn=60), dict(turn=180)):
        scene, _ = scene_with(**settings)
        assert not told(scene), (settings, told(scene))


def geometry():
    scene, someone = scene_with()
    eye = faults.Eye(scene)
    one = faults.Someone(eye, *faults._people(scene)[0])
    face = one.at((0, 0, -.03))
    toward = (scene.camera.location-face).normalized()
    box("Sign", face+toward*.7, (.4, .4, .4))
    assert "Sign hides the face of Ada" in told(scene), told(scene)
    scene, _ = scene_with()
    dof = scene.camera.data.dof
    dof.use_dof, dof.aperture_fstop, dof.focus_distance = True, 1.4, 1.2
    assert "Ada is out of focus" in told(scene), told(scene)
    dof.focus_distance = (scene.camera.location-face).length
    assert not told(scene), told(scene)
    scene, _ = scene_with(target=1.10, view=1.2)
    assert "cuts off the head" in told(scene), told(scene)
    scene, _ = scene_with()
    behind = face-toward*3
    box("Lamp post", (behind.x, behind.y, 2), (.10, .10, 4))
    assert "Lamp post stands right behind Ada" in told(scene), told(scene)
    scene, _ = scene_with()
    box("Wall", face-toward*4, (12, 12, 12))
    assert "behind" not in told(scene), "A wall behind someone is fine"
    scene, _ = scene_with()
    box("Leaf", scene.camera.location-toward*.18, (.3, .06, .3))
    assert "right in front of the lens" in told(scene), told(scene)


def bodies():
    scene, _ = scene_with(height=.09)
    assert "Ada floats 9 cm above Floor" in told(scene) or "Ada floats 8 cm above Floor" in told(scene), told(scene)
    scene, _ = scene_with(height=-.10)
    assert "below the surface of Floor" in told(scene), told(scene)
    scene, someone = scene_with(height=.012)
    assert "floats" not in told(scene), told(scene)     # Thick soles are fine for an adult. For somebody 30 cm tall the same gap is a flaw.
    scene, someone = scene_with(height=.012)
    someone.rig.scale = (.17,)*3
    looks.camera(scene, target=(0, 0, .25), azimuth=18, elevation=2, lens=50, height=.4)
    assert "Ada floats 1" in told(scene), told(scene)
    scene, _ = scene_with(still=True)
    assert "does not move at all" in told(scene), told(scene)
    # A hold in the middle of a shot, between two parts that move.
    scene, someone = scene_with()
    for f in range(20, 50):
        someone.pose(f, hips=(0, 0, .905+.012*sin(20/9)))
    assert "Ada freezes for 1.2 s" in told(scene), told(scene)
    # Blades of grass are not the ground.
    scene, _ = scene_with(height=0)
    box("Tall grass", (0, 0, .06), (3, 3, .12))
    assert not told(scene), told(scene)
    scene, _ = scene_with(height=0)
    plants.grass(scene, 0., area=(0, 0, 1.5), tall=.12)
    assert not told(scene), told(scene)


def pictures():
    y, x = np.mgrid[0:180, 0:320]
    good = np.repeat((.05+.8*x/320)[:, :, None], 3, 2)
    assert not faults.judge(good, [], "realistic")
    burnt = good.copy()
    burnt[:60, 200:] = 1
    assert "burnt out to white, mostly at the top right" in faults.judge(burnt, [], "realistic")[0][0]
    assert not faults.judge(burnt, [], "ink"), "Paper may be white"
    assert "flat" in faults.judge(np.full((180, 320, 3), .5)+.05*good, [], "realistic")[0][0]
    face = [dict(name="Ada", box=[.5, .3, .4], facing=10)]
    dark = good.copy()
    dark[50:130, 135:185] = .03
    assert "too dark to read" in faults.judge(dark, face, "realistic")[0][0]
    same = good.copy()
    same[40:140, 60:260] = .4
    assert "melts into the background" in faults.judge(same, face, "realistic")[0][0]


for check in (quiet, geometry, bodies, pictures):
    check()
    print("ok", check.__name__)
print("Passed faults")
