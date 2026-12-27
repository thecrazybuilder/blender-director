"""Check that studio_cast_rig.py brings in a character with the controls that Blender Studio's rigs have. Runs in a separate Blender process.

The character is a small puppet made here, so no file of anybody else is needed."""
import sys
import tempfile
from math import radians
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector as V

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import studio_cast_rig

BONES = {"root": (None, (0, 0, 0), (0, .2, 0)), "MSTR-Torso": ("root", (0, 0, .92), (0, 0, 1.0)), "FK-Spine": ("MSTR-Torso", (0, 0, .95), (0, 0, 1.12)),
         "FK-RibCage": ("FK-Spine", (0, 0, 1.12), (0, 0, 1.38)), "FK-Neck": ("FK-RibCage", (0, 0, 1.38), (0, 0, 1.46)),
         "FK-Head": ("FK-Neck", (0, 0, 1.46), (0, 0, 1.70)), "MSTR-Jaw": ("FK-Head", (0, -.02, 1.50), (0, -.10, 1.48)),
         "TGT-Eyes": ("root", (0, -1.2, 1.58), (0, -1.3, 1.58)), "FK-Ponytail1": ("FK-Head", (0, .10, 1.66), (0, .20, 1.60)),
         "FK-Ponytail2": ("FK-Ponytail1", (0, .20, 1.60), (0, .22, 1.46))}
SIDES = {"Eye": ("FK-Head", (.035, -.06, 1.58), (.035, -.10, 1.58)), "ACT-Eyelid_Upper": ("FK-Head", (.035, -.10, 1.60), (.035, -.10, 1.63)),
         "FK-Shoulder": ("FK-RibCage", (.04, 0, 1.36), (.17, 0, 1.36)), "FK-UpperArm": ("FK-Shoulder", (.17, 0, 1.36), (.43, .015, 1.36)),
         "FK-Forearm": ("FK-UpperArm", (.43, .015, 1.36), (.67, 0, 1.36)), "FK-Hand": ("FK-Forearm", (.67, 0, 1.36), (.80, 0, 1.36)),
         "FK-Thigh": ("MSTR-Torso", (.09, 0, .90), (.09, -.012, .48)), "FK-Shin": ("FK-Thigh", (.09, -.012, .48), (.09, 0, .08)),
         "FK-Foot": ("FK-Shin", (.09, 0, .08), (.09, -.13, .02)), "FK-Toes": ("FK-Foot", (.09, -.13, .02), (.09, -.19, .02))}
NOTE = dict(group="CH-puppet", poses={"face-default": "Puppet_rest", "mouth-smile": "Puppet_smile"}, jaw=20, lid=.02, eyes=.5)


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def puppet(path):
    """A figure of boxes in a collection of its own, with controls, two face poses, hair on a scalp and a script."""
    scene, top = fresh(), bpy.data.collections.new("CH-puppet")
    scene.collection.children.link(top)
    rig = bpy.data.objects.new("RIG-puppet", bpy.data.armatures.new("RIG-puppet"))
    top.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    every = {**BONES, **{n+side: (up if up in BONES else up+side, (s*a[0], *a[1:]), (s*b[0], *b[1:]))
                         for n, (up, a, b) in SIDES.items() for s, side in ((1, ".L"), (-1, ".R"))}}
    for n, (up, a, b) in every.items():
        bone = rig.data.edit_bones.new(n)
        bone.head, bone.tail = a, b
        if up:
            bone.parent = rig.data.edit_bones[up]
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.pose.bones["root"]["ik_arm"] = 1.
    for n in ("MSTR-Jaw", "FK-Head"):
        rig.pose.bones[n].rotation_mode = "XYZ"

    def skin(name, parts):
        """One mesh of balls, each on one bone."""
        points, faces, groups = [], [], {}
        for bone, center, size in parts:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10)
            ob, first = bpy.context.object, len(points)
            points += [tuple(c+s*x for c, s, x in zip(center, size, v.co)) for v in ob.data.vertices]
            faces += [[first+i for i in p.vertices] for p in ob.data.polygons]
            groups.setdefault(bone, []).extend(range(first, len(points)))
            bpy.data.objects.remove(ob)
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(points, [], faces)
        ob = bpy.data.objects.new(name, mesh)
        top.objects.link(ob)
        ob.parent = rig
        for bone, own in groups.items():
            ob.vertex_groups.new(name=bone).add(own, 1, "REPLACE")
        ob.modifiers.new("Armature", "ARMATURE").object = rig
        return ob
    middle = lambda n: (V(every[n][1])+V(every[n][2]))/2
    parts = [("FK-Spine", (0, 0, 1.0), (.14, .09, .14)), ("FK-RibCage", (0, 0, 1.26), (.16, .10, .15)), ("FK-Neck", (0, 0, 1.43), (.05, .05, .07)), ("FK-Head", (0, .01, 1.59), (.10, .11, .12))]
    for side in (".L", ".R"):
        for n, size in (("FK-UpperArm", (.15, .045, .045)), ("FK-Forearm", (.14, .04, .04)), ("FK-Hand", (.07, .02, .04)),
                        ("FK-Thigh", (.07, .07, .24)), ("FK-Shin", (.05, .05, .23)), ("FK-Foot", (.04, .11, .045))):
            at = middle(n+side)
            parts.append((n+side, (at.x, at.y-.02*(n == "FK-Foot"), .045 if n == "FK-Foot" else at.z), size))
    skin("GEO-puppet_body", parts)
    scalp = skin("GEO-puppet_hair", [("FK-Head", (0, .03, 1.64), (.09, .09, .07))])
    grown = scalp.modifiers.new("Fringe", "PARTICLE_SYSTEM").particle_system
    grown.name = "Fringe"
    grown.settings.type, grown.settings.count, grown.settings.hair_step, grown.settings.hair_length = "HAIR", 40, 4, .08
    guide = bpy.data.objects.new("GEO-puppet_hair-Fringe", bpy.data.meshes.new("guide"))
    guide.data.from_pydata([v.co[:] for v in scalp.data.vertices], [], [])
    top.objects.link(guide)
    guide.parent = rig
    guide.vertex_groups.new(name="FK-Head").add(range(len(guide.data.vertices)), 1, "REPLACE")
    guide.modifiers.new("Armature", "ARMATURE").object = rig
    for name, turn in (("Puppet_rest", 0), ("Puppet_smile", 14)):
        action = bpy.data.actions.new(name)
        action.use_fake_user = True
        rig.animation_data_create().action = action
        rig.pose.bones["MSTR-Jaw"].rotation_euler.x = radians(turn)
        rig.pose.bones["MSTR-Jaw"].keyframe_insert("rotation_euler", frame=1)
        rig.pose.bones["FK-Head"].rotation_euler.x = radians(30)        # A stray key on the body, which a face must not move.
        rig.pose.bones["FK-Head"].keyframe_insert("rotation_euler", frame=1)
    rig.animation_data_clear()
    for b in rig.pose.bones:
        b.matrix_basis.identity()
    bpy.data.texts.new("hair_script.py").write("raise SystemExit")
    bpy.data.texts["hair_script.py"].use_module = True
    rig["script"] = bpy.data.texts["hair_script.py"]
    bpy.ops.wm.save_as_mainfile(filepath=str(path))


def now(who, bone, tail=False):
    """Where one of the artists' controls is."""
    bpy.context.view_layer.update()
    her = who.her.evaluated_get(bpy.context.evaluated_depsgraph_get())
    b = her.pose.bones[bone]
    return her.matrix_world @ (b.tail if tail else b.head)


def spread(ob):
    """The middle of what is drawn."""
    real = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    points = np.empty(3*len(real.data.points), np.float32)
    real.data.position_data.foreach_get("vector", points)
    return points.reshape(-1, 3) @ np.array(real.matrix_world.to_3x3()).T+np.array(real.matrix_world.translation)


def check_body(file):
    who = studio_cast_rig.Player(fresh(), "Pip", file, NOTE)
    assert not bpy.data.texts, "a script came along"
    assert not who.her.pose.bones["root"]["ik_arm"], "limbs follow a hand control"
    who.pose(None)
    for ours, theirs in (("arm.R", "FK-Hand.R"), ("leg.L", "FK-Foot.L")):
        assert (who.where(ours)-now(who, theirs)).length < .002, (ours, who.where(ours), now(who, theirs))
    high = who.joints["head"][1].z
    who.pose(None, **who.wave(.45, at=(1, 2, 0), yaw=30))
    hand = now(who, "FK-Hand.R")
    assert hand.z > high-.35 and (hand-V((1, 2, hand.z))).length < .9, hand
    assert (who.where("arm.R")-hand).length < .003
    there = (0, -2, 0)
    for u in (.3, .6):                                  # Feet stay on the floor and under the body.
        who.pose(None, **who.walk((0, 0, 0), there, u))
        feet = [now(who, "FK-Toes"+side).z for side in (".L", ".R")]
        assert min(feet) < .035 and max(feet) < .25, feet
    who.misses.clear()
    who.pose(None, **who.alive(1., at=(0, 0, .8)))      # On a table
    assert not who.misses and abs(now(who, "FK-Toes.L").z-.82) < .02, (who.misses, now(who, "FK-Toes.L"))
    who.pose(None, **who.alive(1., at=(0, 0, .02)))     # On tiptoe
    assert now(who, "FK-Toes.L").z < .03, now(who, "FK-Toes.L")


def check_face(file):
    who = studio_cast_rig.Player(fresh(), "Pip", file, NOTE)
    jaw, lid = who.her.pose.bones["MSTR-Jaw"], who.her.pose.bones["ACT-Eyelid_Upper.L"]
    who.pose(1, look=(0, -5, 1.58))
    straight = now(who, "TGT-Eyes")
    who.pose(10, look=(0, -5, 1.58), face={"happy": 1.})
    assert abs(jaw.rotation_euler.x-radians(14)) < 1e-3, jaw.rotation_euler
    assert (now(who, "FK-Head", True)-now(who, "FK-Head")).normalized().z > .99, "a face pose moved the head"
    who.pose(20, look=(0, -5, 1.58), blink=1.)
    assert abs(jaw.rotation_euler.x) < 1e-4 and lid.location.y < -.015, (jaw.rotation_euler, lid.location)
    who.pose(30, look=(3, -2, 1.58), attention=0)
    assert now(who, "TGT-Eyes").x > straight.x+.15, (straight, now(who, "TGT-Eyes"))
    bpy.context.scene.frame_set(10)
    assert abs(jaw.rotation_euler.x-radians(14)) < 1e-3, "the smile was not kept"
    try:
        who.pose(None, face={"hapy": 1.})
    except ValueError as error:
        assert "happy" in str(error), error
    else:
        raise AssertionError("a wrong expression was accepted")


def check_hair(file):
    scene = fresh()
    who = studio_cast_rig.Player(scene, "Pip", file, NOTE)
    hair, = [ob for ob in who.meshes if ob.type == "CURVES"]
    assert len(hair.data.curves) == 40 and not hair.hide_render, len(hair.data.curves)
    who.pose(None)
    still = spread(hair).mean(0)
    assert np.abs(still-(0, .03, 1.66)).max() < .06, still
    who.pose(None, at=(2, 0, 0), turn={"head": (60, 0, 0)})
    moved = spread(hair).mean(0)
    assert abs(moved[0]-2) < .03 and moved[1] < still[1]-.08, (still, moved)
    names = {ob.name for ob in scene.objects if not ob.hide_render}
    assert "GEO-puppet_hair-Fringe" not in names, "a guide is drawn"


def check_two_sizes(file):
    scene = fresh()
    small, tall = studio_cast_rig.Player(scene, "Small", file, NOTE, height=.4), studio_cast_rig.Player(scene, "Tall", file, NOTE)
    small.pose(None, **small.alive(1., at=(-.6, 0, 0), face={"happy": 1.}))
    tall.pose(None, **tall.alive(1., at=(.6, 0, 0)))
    for who, high in ((small, .4), (tall, 1.71)):
        head = now(who, "FK-Head", True)
        assert abs(head.z-high) < .05*high, (who.rig.name, head)
        assert (now(who, "FK-Hand.L")-who.where("arm.L")).length < .004, who.rig.name
    assert small.her.pose.bones["MSTR-Jaw"].rotation_euler.x > .2 and abs(tall.her.pose.bones["MSTR-Jaw"].rotation_euler.x) < 1e-4, "both have one face"
    ids = [ob for ob in small.meshes if ob in tall.meshes]
    assert not ids, ids


with tempfile.TemporaryDirectory() as temp:
    made = Path(temp)/"puppet.blend"
    puppet(made)
    for check in (check_body, check_face, check_hair, check_two_sizes):
        check(made)
        print(check.__name__, "passed", flush=True)
print("STUDIO CAST PASSED")
