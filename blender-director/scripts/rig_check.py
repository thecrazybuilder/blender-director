"""Bend every joint of a character in a saved scene, measure the skin and draw the hardest poses.

    rig_check.py SCENE.blend [--rig NAME] [--out sheet.png]

Runs a separate background Blender. Never saves the .blend.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
TILE = 300


def inspect(blend, out, rig=None, timeout=None):
    """Write a numbered picture sheet to out and return the measurements."""
    from director import require_blender
    with tempfile.TemporaryDirectory() as tmp:
        report, params = Path(tmp)/"result.json", Path(tmp)/"params.json"
        params.write_text(json.dumps(dict(blend=str(Path(blend).resolve()), rig=rig, out=str(Path(out).resolve()),
                                          report=str(report), temp=tmp)), encoding="utf-8")
        res = subprocess.run([require_blender(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                              "-P", str(Path(__file__).resolve()), "--", str(params)],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if not report.exists():
            raise RuntimeError("The pose test failed\n"+res.stdout[-2000:])
        answer = json.loads(report.read_text(encoding="utf-8"))
        if "error" in answer:
            raise ValueError(answer["error"])
        return answer


def _points(ob, graph):
    import numpy as np
    even = ob.evaluated_get(graph)
    out = np.empty(len(even.data.vertices)*3)
    even.data.vertices.foreach_get("co", out)
    m = np.array(ob.matrix_world)
    return out.reshape(-1, 3) @ m[:3, :3].T+m[:3, 3]


class Skin:
    """Everything bound to one armature, as a single set of points."""

    def __init__(self, rig, meshes):
        import bpy
        import numpy as np
        from mathutils.kdtree import KDTree
        import rigs
        self.rig, self.meshes = rig, meshes
        names = [b.name for b in rig.data.bones if b.use_deform]
        column = {n: i for i, n in enumerate(names)}
        self.names, edges, pieces, weights, start, count = names, [], [], [], 0, 0
        for ob in meshes:
            for mod in ob.modifiers:
                if mod.type != "ARMATURE":  # Measure the bend itself, before smoothing.
                    mod.show_viewport = False
            groups = {g.index: column[g.name] for g in ob.vertex_groups if g.name in column}
            n = len(ob.data.vertices)
            w = np.zeros((n, len(names)))
            for v in ob.data.vertices:
                for g in v.groups:
                    if g.group in groups:
                        w[v.index, groups[g.group]] = g.weight
            e = np.empty(len(ob.data.edges)*2, int)
            ob.data.edges.foreach_get("vertices", e)
            e = e.reshape(-1, 2)
            piece = rigs._pieces(n, e)
            edges.append(e+start)
            pieces.append(piece+count)
            weights.append(w)
            start, count = start+n, count+piece.max()+1
        self.edges, self.piece, self.weights = np.concatenate(edges), np.concatenate(pieces), np.concatenate(weights)
        total = self.weights.sum(1)
        self.loose = int((total < .05).sum())
        self.weights /= np.maximum(total, 1e-6)[:, None]
        self.rest = self.now()
        self.size = float(np.ptp(self.rest, axis=0).max())
        self.long = np.linalg.norm(self.rest[self.edges[:, 0]]-self.rest[self.edges[:, 1]], axis=1)
        # Where separate pieces touch, such as a hand and a sleeve. Rows of piece, other piece, two points.
        rows, trees = [], {}
        counts = np.bincount(self.piece)
        order = np.argsort(self.piece, kind="stable")
        members = np.split(order, np.cumsum(counts)[:-1])
        for k in np.argsort(-counts)[:12] if count > 1 else ():
            trees[k] = KDTree(counts[k])
            for i in members[k].tolist():
                trees[k].insert(self.rest[i], i)
            trees[k].balance()
        for p in np.argsort(-counts)[:400]:
            own = members[p]
            for i in own[np.linspace(0, len(own)-1, min(len(own), 160)).astype(int)].tolist():
                for k, tree in trees.items():
                    if k != p:
                        _, j, d = tree.find(self.rest[i])
                        if d < .012*self.size:
                            rows.append((p, k, i, j))
        self.touch = np.array(rows, int).reshape(-1, 4)

    def now(self):
        import bpy
        import numpy as np
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return np.concatenate([_points(ob, graph) for ob in self.meshes])

    def measure(self, bone):
        """Compare the skin near a bent joint with the same skin at rest."""
        import numpy as np
        now = self.now()
        a, b = self.edges.T
        family = [i for i, n in enumerate(self.names) if n == bone.name or bone in self.rig.data.bones[n].parent_recursive]
        follow = self.weights[:, family].sum(1)
        ratio = np.linalg.norm(now[a]-now[b], axis=1)/np.maximum(self.long, 1e-9)
        real = self.long > .0015*self.size
        out = dict(stretch=round(float(np.quantile(ratio[real], .9995)), 2) if real.any() else 1.)
        joint = np.array(self.rig.matrix_world @ bone.head_local)
        blend = (follow > .3) & (follow < .7)
        reach = np.linalg.norm(self.rest-joint, axis=1)
        if blend.sum() > 8:
            kept = np.linalg.norm(now[blend]-joint, axis=1)/np.maximum(reach[blend], 1e-9)
            out["thickness"] = round(float(np.quantile(kept, .1)), 2)
        lengths = [b.length for b in (bone, bone.parent) if b]
        smear = (follow > .1) & (follow < .9) & (reach > 1.4*max(lengths)+.03*self.size)
        moved = (follow > .1).sum()
        out["smear"] = round(float(smear.sum()/max(moved, 1)), 3)
        if len(self.touch):
            p, k, i, j = self.touch.T
            apart = (np.linalg.norm(now[i]-now[j], axis=1)-np.linalg.norm(self.rest[i]-self.rest[j], axis=1))/self.size
            # A part is loose when it leaves everything it touched. An arm may leave the hip it rested on.
            worst = {}
            for a in np.unique(p):
                worst[a] = min((np.quantile(apart[(p == a) & (k == b)], .1), b) for b in np.unique(k[p == a]))
            piece = max(worst, key=lambda a: worst[a][0])
            gap, other = worst[piece]
            out["gap"] = round(max(0., float(gap)), 3)
            out["between"] = [self._name(np.flatnonzero(self.piece == q)[0]) for q in (piece, other)]
        return out

    def _name(self, vertex):
        for ob in self.meshes:
            if vertex < len(ob.data.vertices):
                return ob.name
            vertex -= len(ob.data.vertices)


def _digits(image, number):
    """Stamp a small number in the corner."""
    font = ["111101101101111", "010110010010111", "111001111100111", "111001111001111", "101101111001001",
            "111100111001111", "111100111101111", "111001001001001", "111101111101111", "111101111001111"]
    image[-34:, :16*len(str(number))+10, :3] = .02
    for k, digit in enumerate(str(number)):
        for i, bit in enumerate(font[int(digit)]):
            if bit == "1":
                y, x = image.shape[0]-8-4*(i//3+1), 8+16*k+4*(i % 3)
                image[y:y+4, x:x+4, :3] = .95


def evaluate(blend, rig, out, temp):
    from math import atan2, degrees, radians
    import bpy
    import numpy as np
    from mathutils import Matrix, Vector
    import looks
    bpy.ops.wm.open_mainfile(filepath=blend, load_ui=False, use_scripts=False)
    sc = bpy.context.scene
    bound = {}
    for ob in sc.objects:
        for mod in ob.modifiers if ob.type == "MESH" else ():
            if mod.type == "ARMATURE" and mod.object:
                bound.setdefault(mod.object.name, []).append(ob)
    if not bound:
        raise ValueError("No mesh in this scene is attached to a skeleton. Bind it with rigs.Rig(...) first.")
    if rig is None:
        rig = max(bound, key=lambda n: sum(len(o.data.vertices) for o in bound[n]))
    if rig not in bound:
        raise ValueError(f"No bound skeleton called {rig}. Choose from: {', '.join(bound)}")
    ob = sc.objects[rig]
    ob.animation_data_clear()
    for bone in ob.pose.bones:
        for con in bone.constraints:
            con.mute = con.mute or con.type in ("IK", "SPLINE_IK")
        if not any(not c.mute for c in bone.constraints):
            bone.matrix_basis = Matrix.Identity(4)
    skin = Skin(ob, bound[rig])

    def bend(name, axis, angle):
        bone = ob.pose.bones[name]
        rest = bone.bone.matrix_local.to_3x3()
        before = bone.matrix_basis.copy()
        turned = Matrix.Rotation(radians(angle), 3, axis)
        bone.matrix_basis = (rest.inverted() @ turned @ rest).to_4x4()
        return lambda: setattr(bone, "matrix_basis", before)

    weight = skin.weights.sum(0)
    used = {n for n, w in zip(skin.names, weight) if w > .5}
    joints = []
    for bone in ob.data.bones:
        family = {bone.name, *(b.name for b in bone.children_recursive)}
        free = not any(not c.mute for c in ob.pose.bones[bone.name].constraints)
        if bone.parent and free and family & used and used-family:
            joints.append(bone)
    joints.sort(key=lambda b: -b.length)
    results = []
    for bone in joints[:60]:
        hint = ob.pose.bones[bone.name].get("bend_axis")
        if hint is not None:
            if not any(hint):  # A control, not a joint.
                continue
            tests = [(Vector(hint), 95)]
        else:
            y = bone.vector.normalized()
            x = y.cross(Vector((0, 1, 0)) if abs(y.y) < .8 else Vector((1, 0, 0))).normalized()
            tests = [(a, s*50) for a in (x, y.cross(x)) for s in (1, -1)]
        worst = None
        for axis, angle in tests:
            undo = bend(bone.name, axis, angle)
            row = skin.measure(bone)
            undo()
            row.update(bone=bone.name, bend=angle, axis=[round(v, 3) for v in axis])
            row["score"] = round(max(row["stretch"]/3, .75/max(row.get("thickness", 1), .05), row["smear"]/.12, row.get("gap", 0)/.03), 2)
            if worst is None or row["score"] > worst["score"]:
                worst = row
        results.append(worst)
    results.sort(key=lambda r: -r["score"])
    problems = []
    if skin.loose:
        problems.append(f"{skin.loose} points do not follow any bone and will stay behind. Bind the meshes again.")
    for r in results:
        where = r["bone"]
        if r["stretch"] > 3:
            problems.append(f"{where}: skin stretches {r['stretch']} times. Move the joint to the middle of the body part, or model the limb further from the body.")
        if r.get("thickness", 1) < .75:
            problems.append(f"{where}: the joint pinches to {r['thickness']:.0%} of its thickness. Turn on Preserve Volume, or add more faces around the joint.")
        if r["smear"] > .12:
            problems.append(f"{where}: {r['smear']:.0%} of the skin it moves is far from the joint. Check that its bone runs through the middle of the part.")
        if r.get("gap", 0) > .03:
            problems.append(f"{where}: part of {r['between'][0]} comes away from {r['between'][1]}. Merge the parts with rigs.fuse(), or attach it to the right bone with hard={{...}}.")
    # Pictures: the whole character, then the joints with the highest scores, with both sides counted once.
    shown, seen = [], set()
    for r in results:
        key = r["bone"].replace(".R", ".L")
        if key not in seen and len(shown) < 7:
            seen.add(key)
            shown.append(r)
    keep = {o.name for o in bound[rig]}
    for other in sc.objects:
        if other.name not in keep:
            other.hide_render = True
    for mesh in bound[rig]:
        for mod in mesh.modifiers:
            mod.show_viewport = True
    sc.compositing_node_group = None
    low, high = skin.rest.min(0), skin.rest.max(0)
    middle = Vector((low+high)/2)
    # Workbench shades form clearly and draws at once, even without a graphics card.
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.render_aa = "8"
    shade = sc.display.shading
    shade.light, shade.color_type, shade.show_cavity, shade.cavity_type = "STUDIO", "MATERIAL", True, "BOTH"
    shade.show_shadows = shade.show_xray = shade.use_dof = False
    sc.view_settings.view_transform, sc.view_settings.look = "Standard", "None"
    sc.view_settings.exposure, sc.view_settings.gamma = 0, 1
    for mat in {s.material for o in bound[rig] for s in o.material_slots if s.material}:
        for node in mat.node_tree.nodes if mat.node_tree else ():
            if node.type == "BSDF_PRINCIPLED" and not node.inputs["Base Color"].is_linked:
                mat.diffuse_color = node.inputs["Base Color"].default_value
    world = sc.world = bpy.data.worlds.new("Pose test")
    world.color = (.16, .18, .21)
    sc.render.film_transparent = False
    sc.render.resolution_x = sc.render.resolution_y = TILE
    sc.render.resolution_percentage, sc.render.use_motion_blur = 100, False
    sc.render.image_settings.media_type = "IMAGE"
    sc.render.image_settings.file_format = "PNG"
    sheet = np.zeros((TILE*2, TILE*4, 4), np.float32)
    sheet[..., 3] = 1
    size = max(skin.size/1.8, .05)
    for i, r in enumerate([None, *shown]):
        undo, view = (lambda: None), dict(target=middle, azimuth=30, elevation=8, height=skin.size*1.25/size)
        if r:
            bone = ob.data.bones[r["bone"]]
            undo = bend(r["bone"], Vector(r["axis"]), r["bend"])
            span = max(bone.length, bone.parent.length, .12*skin.size)
            axis = ob.matrix_world.to_3x3() @ Vector(r["axis"])
            side = degrees(atan2(axis.x, -axis.y)) if axis.xy.length > .3 else 20
            if ".L" in r["bone"] and axis.x < 0 or ".R" in r["bone"] and axis.x > 0:
                side += 180  # Look from the character's outer side.
            view.update(target=ob.matrix_world @ bone.head_local, azimuth=side, height=min(skin.size*1.25, 4*span)/size)
        looks.camera(sc, scale=size, lens=60, **view)
        path = Path(temp)/f"{i}.png"
        sc.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        undo()
        image = bpy.data.images.load(str(path))
        pixels = np.empty(TILE*TILE*4, np.float32)
        image.pixels.foreach_get(pixels)
        pixels = pixels.reshape(TILE, TILE, 4)
        _digits(pixels, i+1)
        y, x = 1-i//4, i % 4
        sheet[y*TILE:(y+1)*TILE, x*TILE:(x+1)*TILE] = pixels
    final = bpy.data.images.new("Sheet", TILE*4, TILE*2)
    final.pixels.foreach_set(sheet.ravel())
    final.filepath_raw, final.file_format = out, "JPEG" if out.endswith(".jpg") else "PNG"
    final.save()
    for r in results:
        r.pop("axis")
        r.pop("between", None)
    return dict(rig=rig, others=[n for n in bound if n != rig], meshes=sorted(keep), joints_tested=len(results), passed=not problems,
                problems=problems[:12], pictures=["1 at rest", *(f"{i} {r['bone']} bent {r['bend']}°" for i, r in enumerate(shown, 2))],
                measurements=results[:16])


def main():
    if "--" in sys.argv:  # Inside Blender.
        params = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
        try:
            answer = evaluate(params["blend"], params["rig"], params["out"], params["temp"])
        except ValueError as error:
            answer = dict(error=str(error))
        Path(params["report"]).write_text(json.dumps(answer), encoding="utf-8")
        return
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("blend", type=Path)
    p.add_argument("--rig", help="Skeleton name. The most detailed character by default")
    p.add_argument("--out", type=Path, help="Picture sheet. Next to the scene by default")
    a = p.parse_args()
    out = a.out or a.blend.with_name(a.blend.stem+"-poses.png")
    print(json.dumps(dict(inspect(a.blend, out, a.rig), sheet=str(out)), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
