"""Check saved scenes in a separate factory-startup Blender process without rendering."""
import json
import sys
import tempfile
from math import radians
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import audit
import looks
from actors import Human
from acting_detail import Cue, Take
from performance import Beat, Impact, Performance


def fresh(end):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, end
    sc.render.fps, sc.render.fps_base = 24, 1
    return sc


def reopen(path, rules, step=1):
    report = path.with_suffix(".json")
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    audit.evaluate(str(path), None, None, rules, step, str(report))
    return json.loads(report.read_text())


def mechanical(path):
    sc = fresh(6)
    bpy.ops.mesh.primitive_cube_add(size=1)
    load = bpy.context.object
    load.name = "Load"
    impulse = Impact(1, (0, 0, -2), 1)
    for fr in range(1, 7):
        load.location = impulse.sample(fr, 24)
        load.keyframe_insert(data_path="location", frame=fr)
    sc.frame_set(1)
    for style in looks.STYLES:
        key, fill, *_ = looks.apply(sc, style, target=(0, 0, 0))
        power, base, pos = key.data.energy, fill.data.energy, key.location.copy()
        key, fill, *_ = looks.apply(sc, style, target=(0, 0, 0),
                                   light_stops={"key": 1, "fill": -1}, light_angle=90)
        assert abs(key.data.energy - power*2) < .001 and abs(fill.data.energy - base*.5) < .001
        assert (key.location - Vector((-pos.y, pos.x, pos.z))).length < .001
    try:
        looks.apply(sc, "ink", target=(0, float("nan"), 0))
    except ValueError:
        assert key.name in sc.objects
    else:
        raise AssertionError("Invalid target accepted")
    looks.restore(sc)
    load.scale.x = 2
    assert abs(max(p.x for p in looks.framing_points(load)) - 1) < .001
    load.scale.x = 1
    subjects = [load, (-1, -2, 1), (3, 4, -2)]
    points = looks.framing_points(*subjects)
    center = Vector([(min(a)+max(a))*.5 for a in zip(*points)])
    for w, h in ((1280, 640), (720, 1280)):
        sc.render.resolution_x, sc.render.resolution_y = w, h
        cam = looks.compose(sc, subjects, anchor=(.35, .63), margin=.12,
                            focus=load, fstop=4, activate=False)
        bpy.context.view_layer.update()
        assert sc.camera is None
        x, y, _ = world_to_camera_view(sc, cam, center)
        assert abs(x-.35) < .0001 and abs(y-.63) < .0001
        assert abs(cam.data.dof.focus_distance - world_to_camera_view(sc, cam, load.location).z) < .001
        for point in points:
            x, y, z = world_to_camera_view(sc, cam, point)
            assert min(x, y, 1-x, 1-y) >= .1199 and cam.data.clip_start < z < cam.data.clip_end
    sc.render.resolution_x = sc.render.resolution_y = 640
    data = bpy.data.cameras.new("Overhead")
    data.type, data.ortho_scale = "ORTHO", 4
    cam = bpy.data.objects.new("Overhead", data)
    sc.collection.objects.link(cam)
    cam.location = (0, 0, 5)
    sc.camera = cam
    report = reopen(path, {"cuts": [4], "checks": [
        {"type": "screen_contact", "a": [[-1,0,0],[1,0,0]], "b": [[0,-1,1],[0,1,1]],
         "gap_m": .05, "clearance": .01, "allow": [[2,2]], "min_samples": 2},
        {"type": "framing", "a": {"object": "Load", "bounds": True}, "margin": .02, "min_height": .1},
        {"type": "tangency", "a": [0,0,0], "b": [0,0,-2], "clearance": .04},
        {"type": "motion", "landmarks": {"load": {"object": "Load"}},
         "direction": [0,0,-1], "measure": "peak", "min_travel": .01}
    ]})
    assert report["rig_count"] == 0
    contact, framing, tangent, recoil = report["checks"]
    assert contact["failed"] == 3 and contact["run_count"] == 1, contact
    assert framing["failed"] == 0 and tangent["run_count"] == 2
    assert recoil["failed"] == 0 and recoil["sampled"] == 6, recoil


def person(path):
    sc = fresh(36)
    actor = Human("Listener", sc)
    Take([Cue(1)], performance=Performance([Beat(5, "yield", hold=.8)]), fps=24).bake(actor)
    assert not actor.clamps
    # A separate mechanical hinge in the same shot has no humanoid bone mapping.
    bpy.ops.object.armature_add(location=(.75, 0, .5))
    rig = bpy.context.object
    rig.name = "Signal"
    arm = rig.pose.bones[0]
    arm.name = "Lever"
    arm.rotation_mode = "XYZ"
    for fr, angle in [(5, 0), (24, .6)]:
        arm.rotation_euler.z = angle
        arm.keyframe_insert(data_path="rotation_euler", frame=fr)
    looks.compose(sc, [(-1, 0, 0), (1.5, 0, 2)])
    features = {b: {"object": actor.rig.name, "bone": b}
                for b in ("head", "pelvis", "upper_arm.L", "upper_arm.R")}
    rule = {"type": "motion", "landmarks": features, "range": [5, 24], "min_travel": .01}
    report = reopen(path, {"checks": [
        dict(rule, direction=[0,0,-1]), dict(rule, direction=[0,0,1]),
        {"type": "plant", "a": {"object": actor.rig.name, "bone": "foot.L"}, "limit": .001},
        {"type": "motion", "landmarks": {"lever": {"object": "Signal", "bone": "Lever", "tip": True}},
         "range": [5, 24], "direction": [0,0,-1], "min_travel": .12},
        {"type": "framing", "a": [features["head"], {"object": "Signal", "bone": "Lever", "tip": True}]}
    ]}, step=3)
    assert report["rig_count"] == 2 and report["rigs"]["Signal"] == {}
    down, up, plant, lever, framing = report["checks"]
    assert down["motion"]["range"] == [5, 24]
    assert down["failed"] == 0 and up["failed"] == 4, (down, up)
    assert plant["failed"] == 0, plant
    assert lever["failed"] == 0 and framing["failed"] == 0, (lever, framing)


def clay():
    sc = fresh(1)
    red = bpy.data.materials.new("Red")
    boxes = {}
    for name, scale in (("plain", (1, 1, 1)), ("small", (.1, .2, .3)), ("mirrored", (-1, 1, 1)), ("hidden", (0, 0, 0))):
        bpy.ops.mesh.primitive_cube_add(size=2)
        boxes[name] = bpy.context.object
        boxes[name].scale = scale  # The scene has not been updated since.
        boxes[name].data.materials.append(red)
    looks.apply(sc, "clay")
    marks = "_anim_look_size"
    for name, size in (("plain", (2, 2, 2)), ("small", (.2, .4, .6)), ("mirrored", (2, 2, 2)), ("hidden", (2, 2, 2))):
        assert max(abs(a-b) for a, b in zip(boxes[name][marks], size)) < 1e-5, (name, list(boxes[name][marks]))
        assert boxes[name].material_slots[0].material != red
    looks.apply(sc, "cel")
    assert not any(marks in box for box in boxes.values())
    looks.apply(sc, "clay")
    looks.restore(sc)
    for box in boxes.values():
        assert marks not in box and box.material_slots[0].material == red
    assert not [m for m in bpy.data.materials if m != red], list(bpy.data.materials)


def camera_moves():
    """A point chosen in the picture is seen there, and a measured camera move plays back as measured."""
    sc = fresh(49)
    camera = looks.camera(sc, target=(0, 0, 1), azimuth=30, elevation=12, lens=40)
    sc.render.resolution_x, sc.render.resolution_y = 1280, 540
    for x, y in ((.5, .5), (.1, .8), (.93, .22)):
        point = looks.picture_point(camera, x, y, distance=7)
        seen = world_to_camera_view(sc, camera, point)
        assert abs(seen.x-x) < 1e-4 and abs(seen.y-y) < 1e-4, (x, y, seen)
        assert abs((point-camera.matrix_world.translation).length-7) < 1e-4
    ground = looks.picture_point(camera, .3, .1, floor=0)
    assert abs(ground.z) < 1e-5 and abs(world_to_camera_view(sc, camera, ground).x-.3) < 1e-4
    for wrong in (dict(), dict(distance=3, floor=0)):
        try:
            looks.picture_point(camera, .5, .5, **wrong)
        except ValueError:
            continue
        raise AssertionError("Give one of distance and floor")
    target, rows = Vector((0, 0, 1)), [(3, 0, 0, 0), (3.5, .05, .02, .05), (4.2, .16, .02, .16), (5, .2, -.05, .3)]
    for turn in (0, 1):
        looks.travel(camera, 1, rows, target, turn=turn)
        start = None
        for seconds, right, up, closer in rows:
            sc.frame_set(1+round((seconds-3)*24))
            bpy.context.view_layer.update()
            seen = world_to_camera_view(sc, camera, target)
            start = start or seen.copy()
            # The picture travels left when the camera goes right. Widths measure both directions.
            size = start.z/seen.z
            moved = start.x-seen.x, (start.y-seen.y)*540/1280
            assert abs(moved[0]-right) < .012 and abs(moved[1]-up) < .012, (turn, seconds, moved, right, up)
            assert abs(size-2.718281828**closer) < .05, (turn, size, closer)


def placed_in_the_picture():
    """What is put at a place in the picture is there, as large as asked, and falls along the path it was given."""
    sc = fresh(48)
    sc.render.resolution_x, sc.render.resolution_y = 1280, 540
    face = Vector((.4, -2, 1.6))
    cam = looks.camera(sc, target=face, azimuth=25, elevation=5, lens=65, height=.5, at=(.7, .62), roll=6, fstop=2)
    bpy.context.view_layer.update()
    seen = world_to_camera_view(sc, cam, face)
    assert abs(seen.x-.7) < 1e-4 and abs(seen.y-.62) < 1e-4, seen
    up = cam.matrix_world.to_3x3().normalized().col[1]*.23
    assert abs((world_to_camera_view(sc, cam, face+up)-seen).y-.23/.5) < 1e-3, "A head as tall as .23 m fills 46% of .5 m"
    assert abs(cam.data.dof.focus_distance-seen.z) < 1e-4 and cam.data.dof.use_dof and abs(up.normalized().z) < .995
    ball = bpy.data.objects.new("Ball", None)
    sc.collection.objects.link(ball)
    for f in (1, 48):
        ball.location = f*.05, 0, 1
        ball.keyframe_insert("location", frame=f)
    looks.track(cam, ball, 1, 48, smooth=0, height=[(1, 3), (48, 1)], at=[(1, .3, .5), (48, .6, .7)])
    rock = bpy.data.objects.new("Rock", None)
    sc.collection.objects.link(rock)
    path = [(10, .8, 1.3, 4), (16, .7, .4, 3.6), (22, .5, -.4, 3)]
    looks.fly(cam, rock, path, spin=(120, 0, 0))
    for f, x, y in ((1, .3, .5), (48, .6, .7)):
        sc.frame_set(f)
        seen = world_to_camera_view(sc, cam, ball.matrix_world.translation)
        assert abs(seen.x-x) < 1e-3 and abs(seen.y-y) < 1e-3 and rock.hide_render, (f, seen)
    for f, x, y, away in path:
        sc.frame_set(f)
        seen = world_to_camera_view(sc, cam, rock.matrix_world.translation)
        assert abs(seen.x-x) < 1e-3 and abs(seen.y-y) < 1e-3 and not rock.hide_render, (f, seen)
        assert abs((rock.location-cam.location).length-away) < 1e-3 and abs(rock.rotation_euler.x-radians(120*(f-10)/24)) < 1e-3

clay()
camera_moves()
placed_in_the_picture()
with tempfile.TemporaryDirectory() as folder:
    mechanical(Path(folder) / "machine.blend")
    person(Path(folder) / "actor.blend")
print("Passed saved-scene checks for an unrigged load, a human actor and a mechanical hinge.")
