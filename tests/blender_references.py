"""Run in a separate background Blender. Save and audit temporary takes without rendering."""
import json
from math import floor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy

if not bpy.app.background:
    raise RuntimeError("Use a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
from reference_motion import Guide
from actors import Human
import audit


def fresh(end):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, end
    sc.render.fps, sc.render.fps_base = 24, 1
    return sc


def check(path, rules):
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    report = path.with_suffix(".json")
    audit.evaluate(str(path), None, None, {"checks":rules}, 1, str(report))
    return json.loads(report.read_text())["checks"]


def transfer(path):
    # Image coordinates, sampled at the key moments of receiving a parcel.
    track = dict(space="image", samples=[
        dict(t=0, points=dict(hips=[60,75], wrist=[92,60], parcel=[96,58])),
        dict(t=.25, points=dict(hips=[57,80], wrist=[90,68], parcel=[94,66])),
        dict(t=.5, points=dict(hips=[59,78], wrist=[91,64], parcel=[95,62]))])
    guide = Guide(track, scale=.01)
    sc = fresh(int(guide.end))
    actor = Human("Receiver", sc)
    bpy.ops.mesh.primitive_cube_add(size=.12)
    parcel = bpy.context.object
    parcel.name = "Parcel"
    for f in range(1,sc.frame_end+1):
        actor.pose(f, hips=guide.place("hips", f, (0,0,.91)),
                   left_hand=guide.place("wrist", f, (.27,-.31,1.12)),
                   left_foot=(.124,0,0), right_foot=(-.124,0,0))
        parcel.location = guide.place("parcel", f, (.31,-.40,1.14))
        parcel.keyframe_insert("location",frame=f)
    actor.finish()
    assert not actor.clamps, actor.clamps
    rule = dict(type="reference", track=track, scale=.01, tolerance=.001,
                landmarks=dict(hips={"object":actor.rig.name,"bone":"pelvis"},
                               wrist={"object":actor.rig.name,"bone":"hand.L"},
                               parcel={"object":"Parcel"}))
    # A second rule with the wrong scale must fail on all three landmarks.
    ok, wrong, foot = check(path, [rule, dict(rule, scale=.02),
                             dict(type="plant",a={"object":actor.rig.name,"bone":"foot.L"},limit=.001)])
    assert ok["failed"] == 0 and ok["sampled"] == 13, ok
    assert wrong["failed"] == 3 and wrong["frame"] == 7, wrong
    assert foot["failed"] == 0, foot
    print("Verified actor, wrist, unrigged parcel and planted foot. Detected incorrect scale.")


def point_study(path, track, name):
    guide = Guide(track, scale=.005, fps=24, speed=.8, mirror=True, axes="YZ")
    sc = fresh(floor(guide.end))
    site = bpy.data.objects.new("Control", None)
    sc.collection.objects.link(site)
    for frame in range(1, sc.frame_end+1):
        site.location = guide.place(name, frame, (1,2,3))
        site.keyframe_insert("location", frame=frame)
    rule = dict(type="reference", track=track, scale=guide.scale, axes=guide.axes, mirror=True,
                speed=guide.speed, landmarks={name:{"object":"Control"}},tolerance=.0001)
    actual, = check(path, [rule])
    assert actual["failed"] == 0 and actual["sampled"] == floor(guide.end), actual
    print("Verified retimed and mirrored control", name, actual["sampled"], "frames. Max error (m)", actual["worst"])


with TemporaryDirectory() as root:
    transfer(Path(root)/"parcel.blend")
    if "--" in sys.argv:
        filename, name = sys.argv[sys.argv.index("--")+1:]
        track = json.loads(Path(filename).read_text())
    else:
        name = "antenna"
        track = dict(space="image",samples=[
            dict(t=0,points={name:[10,20]}), dict(t=.2,points={name:[20,45]}),
            dict(t=.6,points={name:[18,25]})])
    point_study(Path(root)/"control.blend", track, name)
