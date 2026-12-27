"""Rig characters made from plain shapes, walk them, and prove the pose test finds broken rigs."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"blender-director/scripts"))
import rig_check  # noqa: E402
import rigs  # noqa: E402


def fresh():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    return bpy.context.scene


def ball(at, size):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, location=at)
    bpy.context.object.scale = size
    return bpy.context.object


def tube(a, b, r):
    a, b = Vector(a), Vector(b)
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=r, depth=(b-a).length, location=(a+b)/2,
                                        rotation=(b-a).to_track_quat("Z", "Y").to_euler())
    return bpy.context.object


def model(scene, plan, thick, detail=.012):
    """A plain body around a plan, with separate eyes."""
    parts = []
    for name, (_, a, b) in plan.items():
        r = thick*(1.7 if name in ("pelvis", "spine", "chest", "head") else .55 if "foot" in name or "tail" in name else .8)
        parts += [tube(a, b, r), ball(a, (r, r, r)), ball(b, (r, r, r))]
    body = rigs.fuse(scene, "Body", parts, detail)
    _, a, b = plan["head"]
    middle = (a+b)/2
    face = middle.y-1.7*thick if abs(b.z-a.z) > abs(b.y-a.y) else b.y-1.5*thick
    eyes = [ball((s*.6*thick, face, middle.z+.3*thick), (.4*thick,)*3) for s in (1, -1)]
    for i, eye in enumerate(eyes):
        eye.name = f"Eye {i}"
    return body, eyes


def points(ob):
    graph = bpy.context.evaluated_depsgraph_get()
    return rig_check._points(ob, graph)


def binds():
    for plan, thick in ((rigs.animal(), .055), (rigs.person(), .06)):
        scene = fresh()
        body, eyes = model(scene, plan, thick)
        rig = rigs.Rig("Test", scene, plan, [body, *eyes])
        rest = points(body)
        total = [sum(g.weight for g in v.groups) for v in body.data.vertices]
        assert min(total) > .99 and max(total) < 1.01
        assert max(len(v.groups) for v in body.data.vertices) <= 4
        head = eyes[0].vertex_groups["head"].index
        assert all(any(g.group == head and g.weight > .5 for g in v.groups) for v in eyes[0].data.vertices)
        rig.pose(None)
        bpy.context.view_layer.update()
        moved = np.abs(points(body)-rest).max(1)        # Arms that were modeled held out are lowered.
        arms = {g.index for g in body.vertex_groups if g.name.startswith("arm")}
        still = np.array([not any(g.group in arms for g in v.groups) for v in body.data.vertices])
        assert moved[still].max() < 1e-4 and (still.all() or moved[~still].max() > .1), "The rest pose moved the model"


def walks():
    for plan, gaits in ((rigs.animal(), ("walk", "trot")), (rigs.person(), ("walk",))):
        for gait in gaits:
            for start, end in (((0, 1, 0), (0, -1.6, 0)), ((0, 0, 0), (2, -1, 0)), ((0, 0, 0), (0, -.15, 0))):
                scene = fresh()
                rig = rigs.Rig("Walker", scene, plan)
                legs = [n for n, spec in plan.limbs.items() if spec["planted"]]
                size, before, steps = rig.leg_length(legs[0]), None, 120
                for i in range(steps+1):
                    pose = rig.walk(start, end, i/steps, gait)
                    tr = rig.pose(None, **pose)
                    now = {}
                    for leg in legs:
                        ankle, turned = tr[f"{leg} foot"]
                        bone = plan[f"{leg} foot"]
                        # A foot lands on its heel, lies flat and leaves from its toes.
                        spots = [Vector((*bone[2].xy, min(bone[2].z, 0))), *([plan.limbs[leg]["heel"]] if "heel" in plan.limbs[leg] else [])]
                        now[leg] = [ankle+turned @ (spot-bone[1]) for spot in spots], pose["reach"][leg].z < 1e-6
                        assert not now[leg][1] or min(spot.z for spot in now[leg][0]) > -1e-4, (gait, leg, i, "sank")
                    at = tr[rig.root][0]
                    assert sum(down for _, down in now.values()) >= (2 if gait == "walk" and len(legs) == 4 else 1)
                    if before:
                        for leg in legs:
                            if now[leg][1] and before[0][leg][1]:
                                still = [(a-b).length < 1e-4 for a, b in zip(now[leg][0], before[0][leg][0])]
                                assert any(still), (gait, leg, i, "slid")
                        assert (at-before[1]).length < .10*size, (gait, i, "lurched")
                    before = now, at.copy()
                assert not [m for m in rig.misses if m[2] > .02*size], (gait, end, rig.misses[:4])
                # Both ends stand at rest, facing along the path.
                home = rig.pose(None, at=end, yaw=pose["yaw"])
                last = rig.pose(None, **rig.walk(start, end, 1, gait))
                assert max((home[n][0]-last[n][0]).length for n in home) < .01, (gait, end, "did not settle")


def stops():
    """A way with pauses: the feet stay down, nobody jumps between two parts, and people take fitting steps."""
    rig = rigs.Rig("Shy", fresh(), rigs.person())
    a, b, c = (0, 1, 0), (0, .2, 0), (1.2, -.6, 0)
    way, before = [(0, a), (1.6, b), (2.4, b), (4.6, c)], None
    for f in range(-3, 121):
        tr = rig.pose(None, **rig.go(f/24, way))
        now = [tr[n][0].copy() for n in (rig.root, "head", "leg.L foot", "leg.R foot")]
        if before:
            jumps = [(p-q).length for p, q in zip(now, before)]
            assert max(jumps[:2]) < .07 and max(jumps) < .20, (f, jumps)
            assert min(jumps[2:]) < .03, (f, "both feet fly", jumps)
        before = now
    assert not [m for m in rig.misses if m[2] > .01], rig.misses[:4]
    home = rig.pose(None)[rig.root][0]
    ends = (tr[rig.root][0]-Vector(c)).length-home.length, rig.go(1.7, way)["at"]
    assert abs(ends[0]) < .02 and np.allclose(ends[1], b, atol=1e-5), ends
    for wrong, words in (([(0, a), (.3, c)], "too fast"), ([(1, a), (0, b)], "in order")):
        try:
            rig.go(.1, wrong)
        except ValueError as error:
            assert words in str(error), error
        else:
            raise AssertionError(words)


def waves():
    """A big wave dips the body, tilts the head and swings the hand further. A calm one keeps the body still. The elbow never locks."""
    rig = rigs.Rig("Glad", fresh(), rigs.person())
    seen = {}
    for big in (1, 2):
        poses = [rig.pose(None, **rig.wave(k/72, big=big)) for k in range(73)]
        hips, hand = ([tr[n][0] for tr in poses] for n in (rig.root, "arm.R hand"))
        shoulder = [tr["arm.R upper"][0] for tr in poses]
        long = sum((rig.joints[n][2]-rig.joints[n][1]).length for n in ("arm.R upper", "arm.R lower"))
        assert max((p-q).length for p, q in zip(hand[16:56], shoulder[16:56])) < .96*long, big
        assert max((p-q).length for p, q in zip(hand, hand[1:])) < .16, "The hand jumps"
        assert (hips[0]-hips[-1]).length < .003
        seen[big] = np.ptp([p.z for p in hips]), max(p.z for p in hand), np.ptp([p.x for p in hand[22:48]])
    assert seen[1][0] < .01 and .03 < seen[2][0] < .12, seen
    assert seen[2][1] > seen[1][1]+.03 and seen[2][2] > 1.2*seen[1][2], seen
    assert not [m for m in rig.misses if m[2] > .01], rig.misses[:4]


def stout():
    """A round body with short, thick arms: hands beside the thighs stay hands, and a raised arm is not thrown behind the back."""
    scene, plan = fresh(), rigs.Plan()
    plan.bone("pelvis", None, (0, 0, .34), (0, 0, .42)).bone("spine", "pelvis", (0, 0, .42), (0, 0, .56)).bone("chest", "spine", (0, 0, .56), (0, 0, .72))
    plan.bone("neck", "chest", (0, 0, .72), (0, 0, .78)).bone("head", "neck", (0, 0, .78), (0, 0, 1.2))
    parts = [ball((0, .01, .50), (.27, .23, .29)), ball((0, 0, .97), (.29, .25, .235))]
    for s, side in rigs.SIDES:
        plan.leg("leg"+side, "pelvis", (s*.13, 0, .34), (s*.135, -.015, .19), (s*.135, 0, .05), (s*.14, -.10, .016))
        plan.bone("shoulder"+side, "chest", (s*.05, 0, .70), (s*.23, 0, .69))
        plan.arm("arm"+side, "shoulder"+side, (s*.23, 0, .69), (s*.36, .012, .56), (s*.47, 0, .43), (s*.545, -.005, .34), human=True)
        parts += [tube((s*.13, 0, .38), (s*.135, 0, .05), .1), ball((s*.14, -.05, .05), (.085, .135, .055)), tube((s*.23, 0, .69), (s*.36, .012, .56), .07),
                  tube((s*.36, .012, .56), (s*.47, 0, .43), .061), ball((s*.36, .012, .56), (.066,)*3), ball((s*.49, 0, .405), (.066, .045, .066)),
                  tube((s*.50, 0, .39), (s*.545, 0, .325), .03)]
    body = rigs.fuse(scene, "Stout", parts, detail=.014)
    rig = rigs.Rig("Stout", scene, plan, [body])
    legs = {g.index for g in body.vertex_groups if g.name.startswith(("leg", "pelvis"))}
    tips = [v for v in body.data.vertices if abs(v.co.x) > .5 and v.co.z < .42]
    assert len(tips) > 20 and max(sum(g.weight for g in v.groups if g.group in legs) for v in tips) < .02, "Fingertips follow the legs"
    # It is modeled with its arms held out, and stands with them hanging.
    stands = rig.pose(None)
    down = (stands["arm.R hand"][0]-stands["arm.R upper"][0]).normalized()
    assert down.z < -.93 and stands["arm.R hand"][0].x < -.27, down
    # The side of the body stays where it is when the arm goes up.
    flank = [v.index for v in body.data.vertices if -.29 < v.co.x < -.2 and .42 < v.co.z < .52 and abs(v.co.y) < .16]
    seen = []
    for f, pose in ((1, {}), (2, rig.wave(.45))):
        rig.pose(f, **pose)
        scene.frame_set(f)
        even = body.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices
        seen.append(np.array([even[i].co[:] for i in flank]))
    moved = np.linalg.norm(seen[1]-seen[0], axis=1)
    assert len(flank) > 30 and np.quantile(moved, .95) < .03, np.quantile(moved, [.5, .95, 1])
    for i in range(12, 30):
        tr = rig.pose(None, **rig.wave(i/40))
        start, elbow, hand = (tr[n][0] for n in ("arm.R upper", "arm.R lower", "arm.R hand"))
        assert hand.y < start.y-.03 and hand.z > start.z and elbow.z < start.z-.05 and elbow.y < start.y+.08, (i, start, elbow, hand)
    # Short legs far apart waddle: the body leans over the foot that carries it. A slim adult keeps the hips nearly level.
    slim = rigs.Rig("Slim", scene, rigs.person(1.7))
    for who, least, most in ((rig, 5, 10), (slim, 0, 3)):
        lean = []
        for i in range(30, 70):
            pose = who.walk((0, .9, 0), (0, -.9, 0), i/100)
            tr = who.pose(None, **pose)
            stand = min(pose["reach"], key=lambda n: pose["reach"][n].z)
            tilt = np.degrees(np.arcsin((tr["pelvis"][1] @ Vector((0, 0, 1))).x))
            lean.append(tilt*(1 if stand.endswith(".L") else -1) if who is rig else abs(tilt))
        assert least <= max(lean) < most and (who is slim or min(lean) > -1.5), ("stout" if who is rig else "slim", min(lean), max(lean))
    # A hand that is told to go into the belly still stays outside.
    tr = rig.pose(None, reach={"arm.R": (-.05, -.10, .5)})
    assert tr["arm.R hand"][0].y < -.2, tr["arm.R hand"][0]


def guide():
    """The code in the rigging guide runs as written, and directions mean what it says."""
    text = (ROOT/"blender-director/references/rigging.md").read_text(encoding="utf-8")
    blocks = [part.split("```")[0] for part in text.split("```python\n")[2:]]  # tests/blender_autorig.py runs the first.
    stage, creature = ({"rigs": rigs} for _ in range(2))
    exec(blocks[0], stage)
    scene = fresh()
    scene.frame_end = 48
    stage["build"](scene, {"style": "clay"}, {})
    assert scene.camera and len([o for o in scene.objects if o.type == "ARMATURE"]) == 1
    exec(next(block for block in blocks if "rigs.Plan()" in block), creature)
    plan = creature["plan"]
    assert plan.chains["trunk"] == ["trunk1", "trunk2", "trunk3"]
    rig = rigs.Rig("Creature", fresh(), plan)
    goal = Vector((.25, -.4, .45))
    tr = rig.pose(1, turn={"head": (30, 0, 0)}, reach={"claw.L": goal}, curve={"trunk": (-60, 0, 0)})
    assert (tr["claw.L hand"][0]-goal).length < 1e-4 and not rig.misses
    ahead = Vector((0, -1, 0))
    assert (tr["head"][1] @ ahead).z < -.4                                      # Down.
    assert (rig.pose(2, turn={"head": (0, 0, 30)})["head"][1] @ ahead).x > .4   # Its left.
    assert (rig.pose(3, turn={"head": (0, 30, 0)})["head"][1] @ rigs.Z).x > .4  # Leans to its left.
    rig.finish()
    for wrong in (dict(turn={"hed": (0, 0, 0)}), dict(reach={"trunk": goal}), dict(curve={"tail": (0, 0, 0)})):
        try:
            rig.pose(1, **wrong)
        except ValueError as error:
            assert "Use:" in str(error)
        else:
            raise AssertionError(wrong)
    import motion
    roles = motion.bones(rigs.Rig("Person", fresh(), rigs.person()).rig)
    assert {"pelvis", "head", "thigh.L", "shin.R", "foot.L", "upper_arm.R", "forearm.L", "hand.R"} <= set(roles), roles


def catches():
    """Break a good rig in each way the pose test should notice."""
    def build(harm=None):
        scene = fresh()
        plan = rigs.animal()
        body, eyes = model(scene, plan, .055, .016)
        rig = rigs.Rig("Test", scene, plan, [body, *eyes], hard={eyes[0]: "chest"} if harm == "eye" else None)
        if harm == "loose":
            for group in body.vertex_groups:
                group.remove(list(range(60)))
        elif harm == "rigid":  # Every point follows one bone.
            for v in body.data.vertices:
                best = max(v.groups, key=lambda g: g.weight).group
                for g in list(v.groups):
                    body.vertex_groups[g.group].add((v.index,), float(g.group == best), "REPLACE")
        elif harm == "thin":
            for mod in body.modifiers:
                mod.use_deform_preserve_volume = False
        rig.pose(1)
        with tempfile.TemporaryDirectory() as tmp:
            blend, out = Path(tmp)/"rig.blend", Path(tmp)/"sheet.png"
            bpy.ops.wm.save_as_mainfile(filepath=str(blend))
            answer = rig_check.evaluate(str(blend), None, str(out), tmp)
            assert out.stat().st_size > 20000
        return answer
    good = build()
    assert good["passed"], good["problems"]
    assert good["joints_tested"] > 15 and len(good["pictures"]) == 8
    for harm, words in (("loose", "do not follow"), ("rigid", "stretches"), ("thin", "pinches"), ("eye", "comes away")):
        answer = build(harm)
        assert not answer["passed"] and any(words in p for p in answer["problems"]), (harm, answer["problems"], answer["measurements"][:3])


if __name__ == "__main__":
    for test in (binds, walks, stops, waves, stout, guide, catches):
        test()
        print("Passed", test.__name__, flush=True)
