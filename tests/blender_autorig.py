"""Build bodies with known joints, hide the answer and prove that autorig finds them again."""
from math import cos, radians, sin
import os
from pathlib import Path
import sys
import tempfile

import bpy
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


if __name__ == "__main__":
    chosen = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
    for test in (finds, files, refuses):
        if not chosen or test.__name__ in chosen:
            test()
            print("Passed", test.__name__, flush=True)
