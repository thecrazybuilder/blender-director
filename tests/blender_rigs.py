"""Check that the built-in actor's skin bends smoothly and never jumps. Runs in a separate Blender process, no rendering."""
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import actors
import motion


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def points(ob):
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    out = np.empty(len(even.data.vertices)*3)
    even.data.vertices.foreach_get("co", out)
    return out.reshape(-1, 3)


def skin():
    """Every vertex follows bones with weights that add up to one."""
    actor = actors.Human("A", fresh())
    names = [g.name for g in actor.body.vertex_groups]
    assert set(names) <= set(actor.rig.data.bones.keys())
    total = [sum(g.weight for g in v.groups) for v in actor.body.data.vertices]
    assert min(total) > .97 and max(total) < 1.03, (min(total), max(total))
    used = {names[g.group] for v in actor.body.data.vertices for g in v.groups}
    for side in (".L", ".R"):
        assert {n+side for n in ("clavicle", "upper_arm_half", "upper_arm_root", "forearm_twist", "thigh_root", "thumbc", "digit3c")} <= used


def sweep():
    """Slow, even movement of a limb must move the skin evenly too."""
    actor = actors.Human("A", fresh())
    def arm(up, out, r=.50):
        a, b = radians(up), radians(out)
        return Vector((.208 + r*sin(a)*sin(b), -r*sin(a)*cos(b), 1.365 - r*cos(a)))
    paths = {
        "raise sideways": [dict(left_hand=arm(a, 88)) for a in range(8, 173, 3)],
        "raise forward": [dict(left_hand=arm(a, 10)) for a in range(8, 173, 3)],
        "circle at shoulder height": [dict(left_hand=arm(90, b)) for b in range(-35, 100, 3)],
        "circle overhead": [dict(left_hand=arm(155, b)) for b in range(-60, 120, 4)],
        "bend the elbow": [dict(left_hand=arm(80, 40, r)) for r in np.linspace(.55, .16, 40)],
        "close the hand": [dict(curl=(c, c)) for c in np.linspace(0, 1, 30)],
        "turn the hand": [dict(left_hand=(.35, -.3, 1.1), hand_rot=(actors.rz(radians(a)), None)) for a in range(-150, 60, 4)],
        "lift the leg": [dict(hips=(0, .02*u, .90), left_foot=(.12, -.30*sin(u*pi/2), .55*u)) for u in np.linspace(0, 1, 40)],
        "crouch": [dict(hips=(0, .1*u, .91-.42*u), lean=.5*u, left_foot=(.13, 0, 0), right_foot=(-.13, 0, 0)) for u in np.linspace(0, 1, 40)],
    }
    for name, poses in paths.items():
        actor.previous.clear()
        actor.pose(None, **poses[0])
        old, steps = points(actor.body), []
        for pose in poses[1:]:
            actor.pose(None, **pose)
            new = points(actor.body)
            steps.append(np.linalg.norm(new-old, axis=1).max())
            old = new
        steps = np.array(steps)
        assert steps.max() < .075, (name, "jump", steps.max(), int(steps.argmax()))
        assert steps.max() < 4*np.median(steps) + .012, (name, "uneven", steps.max(), np.median(steps))


def bends():
    """Joints keep their thickness, and skin does not tear or fold up in hard poses."""
    actor = actors.Human("A", fresh())
    mesh = actor.body.data
    edges = np.empty(len(mesh.edges)*2, int)
    mesh.edges.foreach_get("vertices", edges)
    a, b = edges.reshape(-1, 2).T
    rest = np.empty(len(mesh.vertices)*3)
    mesh.vertices.foreach_get("co", rest)
    rest = rest.reshape(-1, 3)
    size = np.linalg.norm(rest[a]-rest[b], axis=1)
    long = size > .004
    for name, pose in {
        "arms out": dict(left_hand=(.74, -.05, 1.38), right_hand=(-.74, -.05, 1.38)),
        "overhead": dict(left_hand=(.22, -.05, 1.90), right_hand=(-.22, -.05, 1.90)),
        "crouch": dict(hips=(0, .12, .50), lean=.55, left_foot=(.15, 0, 0), right_foot=(-.15, 0, 0)),
    }.items():
        actor.pose(None, **pose)
        now = points(actor.body)
        ratio = np.linalg.norm(now[a]-now[b], axis=1)[long]/size[long]
        # A folded armpit opens up a lot when the arm goes straight up.
        assert np.quantile(ratio, .999) < 4, (name, np.quantile(ratio, .999))
        assert (ratio < .08).mean() < .002, (name, (ratio < .08).mean())


def takeover():
    """Motion transfer drives the main bones. The helpers must follow without keys."""
    sc = fresh()
    first = actors.Human("Source", sc)
    for f in range(1, 6):
        first.pose(f, left_hand=(.3+.05*f, -.2, 1.0+.12*f), left_foot=(.12, -.05*f, .03*f))
    second = actors.Human("Target", sc)
    second.rig.animation_data_clear()
    used = motion.retarget(first.rig, second.rig, 1, 5)
    assert {"shoulder.L", "upper_arm.L", "hand.L"} <= set(used), used
    sc.frame_set(5)
    bpy.context.view_layer.update()
    one, two = points(first.body), points(second.body)
    fingers = {g.index for g in first.body.vertex_groups if g.name.startswith(("digit", "thumb"))}
    keep = [v.index for v in first.body.data.vertices if not any(g.group in fingers for g in v.groups)]
    assert np.linalg.norm(one-two, axis=1)[keep].max() < .035, np.linalg.norm(one-two, axis=1)[keep].max()


for check in (skin, sweep, bends, takeover):
    check()
    print("Passed", check.__name__)
