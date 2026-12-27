"""Build bodies with known joints, hide the answer and prove that autorig finds them again."""
from math import cos, pi, radians, sin
import os
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"blender-director/scripts"), str(ROOT/"tests")]
import autorig  # noqa: E402
import rigs  # noqa: E402
from blender_characters import ball, fresh, tube  # noqa: E402

TRUE = {"arm.L upper": 1, "arm.L lower": 1, "arm.L hand": 1, "leg.L thigh": 1, "leg.L shin": 1, "leg.L foot": 1, "neck": 1}


def body(scene, drop=0., detail=.005):
    """A person 1.7 m tall with fingers, arms lowered by drop degrees from a T-pose. Returns the mesh and its joints."""
    parts, at = [], {}

    def limb(a, b, r1, r2=None):
        r2 = r2 or r1
        parts.extend((tube(a, b, min(r1, r2)), ball(a, (r1,)*3), ball(b, (r2,)*3)))
    limb((0, 0, 1.00), (0, 0, 1.30), .125, .13)
    limb((0, 0, 1.40), (0, 0, 1.50), .05)
    parts.append(ball((0, -.01, 1.59), (.08, .10, .11)))
    at["neck"] = Vector((0, 0, 1.42))
    for s, side in rigs.SIDES:
        out = Vector((s*cos(radians(drop)), 0, -sin(radians(drop))))
        shoulder = Vector((s*.17, 0, 1.385))
        elbow, wrist = shoulder+out*.27, shoulder+out*.52
        limb((s*.05, 0, 1.36), shoulder, .06)
        limb(shoulder, elbow, .047, .042)
        limb(elbow, wrist, .040, .030)
        across = Vector((0, -1, 0))
        knuckles = wrist+out*.085
        for k in range(4):
            root = knuckles+across*(.036-.024*k)
            limb(wrist+across*(.018-.012*k), root, .0125)
            limb(root, root+(out+across*(.18-.12*k)).normalized()*(.075, .085, .078, .060)[k], .0085)
        limb(wrist+out*.02+across*.02, wrist+out*.055+across*.060, .012, .011)
        limb(wrist+out*.055+across*.060, wrist+out*.09+across*.080, .010, .009)
        hip, knee, ankle = Vector((s*.09, 0, .90)), Vector((s*.095, -.012, .49)), Vector((s*.10, 0, .085))
        limb(hip, knee, .080, .055)
        limb(knee, ankle, .052, .036)
        limb((s*.10, .03, .045), (s*.10, -.15, .032), .040, .030)
        at |= {f"arm{side} upper": shoulder, f"arm{side} lower": elbow, f"arm{side} hand": wrist,
               f"leg{side} thigh": hip, f"leg{side} shin": knee, f"leg{side} foot": ankle}
    mesh = rigs.fuse(scene, "Body", parts, detail)
    low, high = (f(v.co.z for v in mesh.data.vertices) for f in (min, max))
    return mesh, {n: (p-Vector((0, 0, low)))/(high-low) for n, p in at.items()}


def check(rig, true, height, slack=.04):
    for name, p in true.items():
        off = (rig.plan[name][1]-p*height)
        off.y = 0 if name == "neck" else off.y
        assert off.length < slack*height, (name, [round(v, 3) for v in rig.plan[name][1]], [round(v, 3) for v in p*height])


def finds():
    """Any size, heading and arm pose, and a model lying on its back."""
    for drop, move in ((0, Matrix.Identity(4)),
                       (45, Matrix.Translation((3, -2, 5)) @ Matrix.Rotation(radians(205), 4, "Z") @ Matrix.Scale(7, 4)),
                       (0, Matrix.Rotation(radians(-90), 4, "X"))):
        scene = fresh()
        mesh, true = body(scene, drop)
        mesh.data.transform(move)
        rig = autorig.person("Hero", scene, [mesh], height=1.8)
        check(rig, true, 1.8)
        assert all(len(rig.plan.fingers[arm]) == 5 for arm in ("arm.L", "arm.R")), rig.plan.fingers
        low = min((mesh.matrix_world @ v.co).z for v in mesh.data.vertices)
        assert abs(low) < 1e-3, low
        # The standing pose hangs the arms, and walking, waving and gripping all reach.
        rest = rig.pose(None)
        for side in (".L", ".R"):
            shoulder, wrist = (rest[f"arm{side} {part}"][0] for part in ("upper", "hand"))
            assert wrist.z < shoulder.z-.45 and abs(wrist.x) > abs(shoulder.x), (side, wrist, shoulder)
        for i in range(13):
            rig.pose(None, **rig.walk((0, 1.5, 0), (0, 0, 0), i/12))
            rig.pose(None, **rig.wave(i/12, at=(1, 2, 0), yaw=40))
        assert not rig.misses, rig.misses[:3]
        up = rig.pose(None, **rig.wave(.45))
        assert up["arm.R hand"][0].z > up["arm.R upper"][0].z+.05 and up["arm.R lower"][0].z < up["arm.R hand"][0].z-.12
        palm = up["arm.R hand"][1] @ rig.limbs["arm.R"]["palm"]
        assert palm.y < -.75, palm                                               # Toward the camera.
        reach = lambda grip: (lambda tr: (tr["middle3.L"][0]-tr["arm.L hand"][0]).length)(rig.pose(None, grip={"arm.L": grip}))
        assert reach(1) < reach(0)-.02 and reach(-1) >= reach(0)-1e-4


def moves():
    """Nothing starts or stops dead, nobody freezes, and a crowd does not move in unison."""
    scene = fresh()
    a, b = (rigs.Rig(name, scene, rigs.person()) for name in ("Ann", "Ben"))
    here, there = Vector((0, 1.6, 0)), Vector((0, 0, 0))
    arrive = a.walk_time(here, there)
    assert 1.5 < arrive < 4 and a.walk_time(here, there, stride=.6) < arrive

    def settings(rig, t):
        return rig.walk(here, there, t/arrive) if t < arrive+.3 else rig.wave((t-arrive-.3)/3, at=there)
    names = ("pelvis", "chest", "head", "arm.L hand", "arm.R hand")
    for rig, life in ((a, False), (a, True)):
        track, feet = [], []
        for i in range(int((arrive+4)*24)):
            pose = settings(rig, i/24)
            tr = rig.pose(None, **(rig.alive(i/24, **pose) if life else pose))
            track.append([tr[n][0] for n in names])
            if i/24 >= arrive:                                                   # The feet stay where the walk put them.
                feet.append([tr[f"leg{side} {part}"][0].xy for side in (".L", ".R") for part in ("foot", "toes")])
        slide = max((p-q).length for row in feet for p, q in zip(row, feet[0]))
        assert len(feet) > 80 and slide < 5e-4, f"Standing feet slide {1000*slide:.1f} mm"
        steps = [[q-p for p, q in zip(one, two)] for one, two in zip(track, track[1:])]
        for one, two in zip(steps, steps[1:]):
            for name, p, q in zip(names, one, two):
                assert (q-p).length < (.022 if "hand" in name else .006), (life, name, len(track), (q-p).length)
        still = [max(v.length for v in step[:3]) for step in steps]
        assert not life or sum(d < 2e-5 for d in still) < 3, "The body freezes"
    assert not a.misses, a.misses[:3]
    ann, ben = (rig.pose(None, **rig.alive(2, **rig.wave(.45)))["arm.R hand"][0] for rig in (a, b))
    assert .005 < (ann-ben).length < .3, (ann, ben)
    own = rigs.V((.3, -.2, 0))                                                   # A foot the user places stays the user's.
    assert (a.alive(2, reach={"leg.L": own})["reach"]["leg.L"]-own).length < 1e-9


def dressed():
    """A plate stays stiff, small parts that touch stay together, and a raised arm lifts clothes without hiding the hair."""
    scene = fresh()
    mesh, true = body(scene, 0)
    shoulder, elbow, wrist = (true[f"arm.R {part}"]*1.7 for part in ("upper", "lower", "hand"))
    plate = tube(elbow-(wrist-elbow)*.16, elbow+(wrist-elbow)*.93, .058)          # This armor bends higher up.
    flower = [ball((-.125, -.125, 1.33), (.016,)*3), ball((-.148, -.120, 1.318), (.010,)*3)]
    bpy.ops.object.select_all(action="DESELECT")
    for ob in (mesh, plate, *flower):
        ob.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    counts = [len(ob.data.vertices) for ob in (mesh, plate, *flower)]
    bpy.ops.object.join()
    lock = tube((-.055, -.06, 1.60), (-.175, -.100, 1.15), .014)
    bpy.context.view_layer.objects.active = lock
    cut = lock.modifiers.new("Cut", "REMESH")
    cut.mode, cut.voxel_size = "VOXEL", .006
    bpy.ops.object.modifier_apply(modifier=cut.name)
    before = [v.co.copy() for v in lock.data.vertices]
    rig = autorig.person("Hero", scene, [mesh, lock])
    hair, skin = (next(ob for ob in rig.parts if ("Loose hair" in ob.vertex_groups) == loose) for loose in (True, False))
    assert [m.type for m in hair.modifiers] == ["ARMATURE", "SHRINKWRAP"]

    def shape(ob):
        graph = bpy.context.evaluated_depsgraph_get()
        graph.update()
        return [ob.matrix_world @ v.co for v in ob.evaluated_get(graph).data.vertices]
    edge = lambda pts, own: [(pts[i]-pts[j]).length for i, j in zip(own, own[7:]+own[:7])]
    starts = [sum(counts[:k]) for k in range(5)]
    plain, stiff = [v.co.copy() for v in skin.data.vertices], [list(range(*starts[k:k+2])) for k in (1, 2, 3)]
    stiff = [stiff[0], stiff[1]+stiff[2]]
    rig.pose(None, **rig.wave(.45))
    bpy.context.view_layer.update()
    now = shape(skin)
    for name, own, slack in (("plate", stiff[0], .018), ("flower", stiff[1], .0005)):
        worst = max(abs(p-q) for p, q in zip(edge(plain, own), edge(now, own)))
        assert worst < slack, (name, worst)
    from mathutils.bvhtree import BVHTree

    def hidden():
        """How far the hair sinks into the body in front of the shoulder."""
        bpy.context.view_layer.update()
        tree, deep = BVHTree.FromObject(skin, bpy.context.evaluated_depsgraph_get()), 0
        for p in shape(hair):
            q, normal, _, _ = tree.find_nearest(p)
            deep = max(deep, (q-p).dot(normal)) if p.z < 1.45 else deep
        return deep
    rig.pose(None, turn={"arm.R upper": (-60, 0, 0)})
    slides = hidden()
    hair.modifiers[1].show_viewport = False
    assert slides < .012 and hidden() > 2*slides+.005, f"Hair is {slides:.3f} m inside the body, {hidden():.3f} without sliding"
    assert len(before) == len(hair.data.vertices)


def cloth():
    """A lifted leg leaves the other thigh alone, and the middle of a skirt hangs from the hips."""
    scene = fresh()
    mesh, _ = body(scene, 0)
    bpy.ops.object.select_all(action="DESELECT")
    for ob in (*(tube((s*.0345, 0, .80), (s*.0345, 0, .60), .034) for s in (1, -1)), mesh):
        cut = ob.modifiers.new("Cut", "REMESH") if ob != mesh else None
        if cut:                                                                  # Trouser legs that press together.
            cut.mode, cut.voxel_size = "VOXEL", .008
            bpy.context.view_layer.objects.active = ob
            bpy.ops.object.modifier_apply(modifier=cut.name)
        ob.select_set(True)
        bpy.context.view_layer.objects.active = ob
    bpy.ops.object.join()
    rings, around = 24, 48
    spots = [((.185+.05*i/rings)*sin(2*pi*k/around), (.16+.05*i/rings)*cos(2*pi*k/around), 1.02-.50*i/rings)
             for i in range(rings+1) for k in range(around)]
    quads = [(i*around+k, i*around+(k+1) % around, (i+1)*around+(k+1) % around, (i+1)*around+k) for i in range(rings) for k in range(around)]
    data = bpy.data.meshes.new("Skirt")
    data.from_pydata(spots, [], quads)
    skirt = bpy.data.objects.new("Skirt", data)
    scene.collection.objects.link(skirt)
    rig = autorig.person("Hero", scene, [mesh, skirt])
    legs, skirt = (next(ob for ob in rig.parts if ("Skirt" in ob.name) == wears) for wears in (False, True))

    def shapes(**pose):
        rig.pose(None, **pose)
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return [[ob.matrix_world @ v.co for v in ob.evaluated_get(graph).data.vertices] for ob in (legs, skirt)]
    rest, up = shapes(), shapes(reach={"leg.L": (.12, -.40, .40)})
    other = [(p-q).length for p, q in zip(rest[0], up[0]) if p.x < -.006 and .35 < p.z < .80 and abs(p.x) < .25]
    lifted = [(p-q).length for p, q in zip(rest[0], up[0]) if .02 < p.x < .16 and .45 < p.z < .60]
    assert len(other) > 300 and max(other) < .05 and min(lifted) > .1, (max(other), min(lifted))
    hem = {k: (rest[1][rings*around+k]-up[1][rings*around+k]).length for k in range(around)}
    middle, side = max(hem[0], hem[around//2]), max(hem[k] for k in range(around//8, 3*around//8))
    assert middle < .10 and side > 2*middle, (middle, side)


def low_hands():
    """Hands that hang lower than the crotch keep their fingers. They are no coat tails."""
    scene = fresh()
    mesh, _ = body(scene, 72)
    rig = autorig.person("Hero", scene, [mesh])
    crotch = rig.plan["leg.L thigh"][1].z
    assert rig.plan["middle2.L"][1].z < .85*crotch, "the test needs lower hands"
    ob = rig.parts[0]
    names = [g.name for g in ob.vertex_groups]
    at = [ob.matrix_world @ v.co for v in ob.data.vertices]
    for side in (".L", ".R"):
        for finger in ("thumb", "index", "middle", "ring", "pinky"):
            _, a, b = rig.plan[f"{finger}2{side}"]
            near = sorted(range(len(at)), key=lambda i: (at[i]-(a+b)/2).length)[:12]
            for i in near:
                share = sum(g.weight for g in ob.data.vertices[i].groups if names[g.group][:-3] == finger and names[g.group].endswith(side))
                assert share > .6, f"{finger}{side} has only {share:.2f} of its own skin"


def wide_hips():
    """Arms of someone with narrow shoulders and wide hips hang beside the hips, not inside them."""
    plan = rigs.Plan().bone("chest", None, (0, 0, 1.), (0, 0, 1.3))
    turns = np.linspace(0, 2*pi, 10, endpoint=False)    # A simple model with few points, so a hand can be far from all of them.
    skin = np.array([(w*cos(a), .75*w*sin(a), z) for z in np.arange(.5, 1.2, .11) for w in [.08+.11*np.exp(-((z-.83)/.13)**2)] for a in turns])
    for s, side in rigs.SIDES:
        plan.arm("arm"+side, "chest", (s*.11, 0, 1.25), (s*.32, .012, 1.25), (s*.53, 0, 1.25), (s*.60, 0, 1.25), human=True)
        assert autorig.hang(plan, "arm"+side, skin, .024, 1.68)
        upper, lower, hand = plan.limbs["arm"+side]["bones"]
        at = Vector((s*.11, 0, 1.25))
        for bone in (upper, lower):
            at = at+plan.stance[bone] @ (plan[bone][2]-plan[bone][1])
        assert s*at.x > .18, f"The hand hangs at {s*at.x:.3f}, inside hips of .190"


def lifted_arms():
    """The sides of the body and the clothes on them stay when arms go up that hung close to them."""
    scene = fresh()
    mesh, _ = body(scene, 76)
    vest = rigs.fuse(scene, "Vest", [tube((0, 0, 1.02), (0, 0, 1.24), .142)], .008)
    make = autorig._plan

    def bare(*known):                                   # Without the hints about the flanks, which come from a coarser look.
        plan = make(*known)
        plan.ribs.clear()
        return plan
    autorig._plan = bare
    try:
        rig = autorig.person("Hero", scene, [mesh, vest])
    finally:
        autorig._plan = make
    low, pit = rig.plan["spine"][1].z, rig.plan["arm.L upper"][1].z-.20
    side = [abs(at.x) < .15 and low < at.z < pit for ob in rig.parts for at in (ob.matrix_world @ v.co for v in ob.data.vertices)]
    assert sum(side) > 300, sum(side)

    def seen():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return [ob.matrix_world @ v.co for ob in rig.parts for v in ob.evaluated_get(graph).data.vertices]
    rig.pose(None)
    before = seen()
    for way, turn in (("front", (-90, 0, 0)), ("side", (0, -110, 0))):
        rig.pose(None, turn={"arm.L upper": turn, "arm.R upper": (turn[0], -turn[1], 0)})
        moved = max((a-b).length for a, b, own in zip(before, seen(), side) if own)
        assert moved < .02, f"arms to the {way} drag the body by {100*moved:.0f} cm"


def files():
    """The example in the guide, with a file that has an old skeleton, a prop, long hair and glowing materials."""
    scene = fresh()
    mesh, true = body(scene, 30, .009)
    glow = bpy.data.materials.new("Glow")
    tree = glow.node_tree
    tree.nodes.clear()
    out, mix, rays, clear, light = (tree.nodes.new("ShaderNode"+n) for n in
                                    ("OutputMaterial", "MixShader", "LightPath", "BsdfTransparent", "Emission"))
    light.inputs["Color"].default_value = (.8, .2, .1, 1)
    for a, b in ((rays.outputs["Is Camera Ray"], mix.inputs[0]), (clear.outputs[0], mix.inputs[1]),
                 (light.outputs[0], mix.inputs[2]), (mix.outputs[0], out.inputs["Surface"])):
        tree.links.new(a, b)
    mesh.data.materials.clear()
    mesh.data.materials.append(glow)
    hair = [tube((s*.10, .02, 1.62), (s*.15, -.02, 1.15), .02) for s in (1, -1)]
    for lock in hair:
        lock.name = "Hair"
    old = rigs.Rig("Old", scene, rigs.person(1.7), [mesh, *hair])
    for f in (1, 20):
        old.pose(f, at=(0, -f/10, 0), turn={"spine": (f, 0, 0)})
    box = ball((2, 0, .5), (.5, .5, .5))
    box.name = "Prop"
    text = (ROOT/"blender-director/references/rigging.md").read_text(encoding="utf-8")
    example = {}
    exec(text.split("```python\n")[1].split("```")[0], example)
    before = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp)/"models").mkdir()
        bpy.ops.export_scene.gltf(filepath=str(Path(tmp)/"models/hero.glb"))
        os.chdir(tmp)
        try:
            scene = fresh()
            scene.frame_end = 140
            example["build"](scene, {"style": "clay"}, {})
        finally:
            os.chdir(before)
    kinds = [ob.type for ob in scene.objects]
    assert kinds.count("ARMATURE") == 1 and "Prop" not in scene.objects, [ob.name for ob in scene.objects]
    skins = [ob for ob in scene.objects if ob.type == "MESH" and ob.find_armature()]
    rig = skins[0].find_armature()
    assert "arm.L upper" in rig.pose.bones and scene.camera and rig.animation_data
    for name, p in true.items():
        assert (rig.data.bones[name].head_local.xz-(p*1.75).xz).length < .05*1.75, (name, rig.data.bones[name].head_local, p*1.75)
    for ob in skins:
        for v in ob.data.vertices if "Hair" in ob.name else ():
            assert not any(ob.vertex_groups[g.group].name.startswith("arm") and g.weight > .02 for g in v.groups), "An arm pulls the hair"
    skin = next(ob for ob in skins if "Hair" not in ob.name).data.materials[0].node_tree
    assert not any(n.type == "EMISSION" for n in skin.nodes) and any(n.type == "BSDF_PRINCIPLED" for n in skin.nodes)


def refuses():
    """Unsuitable models end with a sentence that says what to do."""
    def told(words, make, kind=ValueError):
        scene = fresh()
        try:
            autorig.person("X", scene, make(scene))
        except kind as error:
            assert words in str(error), (words, str(error))
        else:
            raise AssertionError(f"Accepted a model that should fail with: {words}")

    def half(scene):
        mesh, _ = body(scene, 0, .012)
        for v in mesh.data.vertices:
            if v.co.x > .1:
                v.co.x, v.co.y = .1, v.co.y+2*(v.co.x-.1)
        return [mesh]

    def tight(scene):
        return [rigs.fuse(scene, "Tight", [tube((0, 0, .1), (0, 0, 1.4), .2), ball((0, 0, 1.55), (.12,)*3),
                                           *(tube((s*.2, 0, .6), (s*.2, 0, 1.3), .05) for s in (1, -1)),
                                           *(ball((s*.09, -.08, .05), (.06, .16, .05)) for s in (1, -1))], .015)]
    told("No model at", lambda scene: "missing.glb")
    told("Cannot open .md", lambda scene: ROOT/"README.md")
    told("no mesh", lambda scene: [])
    told("do not match", half)
    told("Use a", tight)

    for wide, detail in ((.2, .02), (.24, .022), (.2, .025), (.16, .025), (.24, .015)):
        told("Use ", lambda scene: [rigs.fuse(scene, "Post", [tube((0, 0, 0), (0, 0, 1.6), wide), tube((-.5, 0, 1.6), (.5, 0, 1.6), .1)], detail)])
    normal = autorig.joints
    autorig.joints = lambda *some: np.max([])           # Whatever comes up empty inside ends the same way.
    try:
        told("cannot be told apart", lambda scene: [body(scene, 0, .02)[0]])
    finally:
        autorig.joints = normal


if __name__ == "__main__":
    chosen = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    for test in (finds, moves, dressed, cloth, low_hands, wide_hips, lifted_arms, files, refuses):
        if not chosen or test.__name__ in chosen:
            test()
            print("Passed", test.__name__, flush=True)
