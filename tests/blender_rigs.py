"""Check that the built-in actor's skin bends smoothly and never jumps. Runs in a separate Blender process, no rendering."""
import sys
from math import cos, pi, radians, sin
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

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
        assert {n+side for n in ("clavicle", "upper_arm_half", "upper_arm_root", "forearm_twist", "thigh_root", "thumbc", "digit3c", "toe")} <= used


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


def hands():
    """A resting hand curls more toward the little finger. A fist brings the fingertips back to the palm."""
    actor = actors.Human("A", fresh())
    def turn(name):
        return actor.rig.pose.bones[name+".L"].matrix_basis.to_quaternion().angle
    actor.pose(None, curl=(.5, .5))
    resting = [turn(f"digit{i}b") for i in range(4)]
    assert resting == sorted(resting) and resting[3] > 1.5*resting[0], resting
    actor.pose(None, curl=(1, 1))
    bpy.context.view_layer.update()
    bones = actor.rig.pose.bones
    for i in range(4):
        tip = bones["hand.L"].matrix.inverted() @ bones[f"digit{i}c.L"].tail
        knuckle = bones["hand.L"].matrix.inverted() @ bones[f"digit{i}.L"].head
        assert (tip-knuckle).length < .040, (i, (tip-knuckle).length)


def feet():
    """The heel lands first, the toes leave last, and whatever touches the floor stays where it is."""
    actor = actors.Human("A", fresh())
    actor.rig.data.pose_position = "REST"
    rest = points(actor.body)
    actor.rig.data.pose_position = "POSE"
    parts = {(s, part): np.flatnonzero((rest[:, 2] < .003) & (s*rest[:, 0] > 0) & where) for s in (1, -1)
             for part, where in (("heel", rest[:, 1] > .045), ("toe", (rest[:, 1] < -.132) & (rest[:, 1] > -.145)))}
    for steps, distance in ((6, 1.6), (5, 1.64)):
        frames = []
        for f in range(12*steps+1):
            actor.pose(None, **actors.walk((0, distance/2, 0), (0, -distance/2, 0), f/(12*steps), steps=steps))
            frames.append(points(actor.body))
        assert not actor.clamps, actor.clamps[:3]
        assert min(p[:, 2].min() for p in frames) > -.003, "The shoes sink into the floor"
        for (s, part), ids in parts.items():
            path = np.array([p[ids].mean(0) for p in frames])
            down = path[:, 2] < rest[ids, 2].mean()+.0015
            slide = np.linalg.norm(np.diff(path[:, :2], axis=0), axis=1)[down[1:] & down[:-1]]
            assert len(slide) > 12 and slide.max() < .001, (s, part, len(slide), slide.max())
        lift = [np.array([p[parts[1, part], 2].mean() for p in frames])[24:48] for part in ("heel", "toe")]
        assert max(lift[0]) > .05 and max(lift[1]) > .05, [max(x) for x in lift]


def waving():
    """The fingertips swing wider than the wrist, on the same side of the elbow."""
    actor = actors.Human("A", fresh())
    wrist, tip = [], []
    for phase in np.linspace(0, 1, 13):
        actor.pose(None, **actors.wave({}, "left", 1, phase))
        bpy.context.view_layer.update()
        wrist.append(actor.rig.pose.bones["hand.L"].head.x)
        tip.append(actor.rig.pose.bones["digit1c.L"].tail.x)
    assert np.ptp(tip) > 1.25*np.ptp(wrist), (np.ptp(tip), np.ptp(wrist))
    assert np.corrcoef(wrist, tip)[0, 1] > .6


def clear():
    """Nothing passes through anything else while the actor walks, turns, waves and settles."""
    actor = actors.demo(fresh())
    assert not actor.clamps, actor.clamps[:3]
    names = {g.index: g.name for g in actor.body.vertex_groups}
    def part(bones):
        ids = {v.index for v in actor.body.data.vertices if any(g.weight > .5 and names[g.group] in bones for g in v.groups)}
        return [tuple(p.vertices) for p in actor.body.data.polygons if all(i in ids for i in p.vertices)]
    fingers = [d+p for d in actors.DIGITS for p in ("", "b", "c")]
    group = {}
    for s in (".L", ".R"):
        for name, bones in dict(foot=("foot", "toe"), leg=("shin",), hand=("hand", *fingers), hip=("thigh", "thigh_root")).items():
            group[name+s] = part({b+s for b in bones} | ({"pelvis"} if name == "hip" else set()))
    pairs = [("foot.L", "foot.R"), ("leg.L", "leg.R"), ("foot.L", "leg.R"), ("foot.R", "leg.L"), ("hand.L", "hip.L"), ("hand.R", "hip.R")]
    for f in range(1, 121, 2):
        bpy.context.scene.frame_set(f)
        now = [Vector(p) for p in points(actor.body)]
        tree = {name: BVHTree.FromPolygons(now, faces) for name, faces in group.items()}
        for a, b in pairs:
            assert not tree[a].overlap(tree[b]), (f, a, b)


for check in (skin, sweep, bends, hands, feet, waving, clear, takeover):
    check()
    print("Passed", check.__name__)
