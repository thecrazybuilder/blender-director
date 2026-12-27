"""Fur for animals, monsters and plush toys. It follows every movement of the skin. Runs inside Blender.

    import fur
    fur.grow(cat, length=.012)      # After building the character, before or after posing it."""
from __future__ import annotations

from heapq import heapify, heappop, heappush

import bpy
import numpy as np
from mathutils.kdtree import KDTree

import rigs
import strands


def _colors(ob, tri_loops, bary, slot):
    """The color of the skin at each root: plain colors, painted corners or pictures."""
    out = np.full((len(slot), 3), .4)
    mesh = ob.data
    for i, holder in enumerate(ob.material_slots):
        mat, own = holder.material, slot == i
        if not mat or not own.any():
            continue
        shader = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if mat.node_tree else None
        socket = shader.inputs["Base Color"] if shader else None
        out[own] = (socket.default_value if socket else mat.diffuse_color)[:3]
        node = socket.links[0].from_node if socket and socket.links else None
        if node is None:
            continue
        out[own] = mat.diffuse_color[:3]
        todo, seen = [node], set()
        while todo:                                     # The first picture or color layer behind the color.
            node = todo.pop(0)
            if node.name in seen:
                continue
            seen.add(node.name)
            if node.type == "TEX_IMAGE" and node.image and node.image.size[0] and mesh.uv_layers:
                wide, high = node.image.size
                pixels = np.empty(wide*high*node.image.channels, np.float32)
                node.image.pixels.foreach_get(pixels)
                pixels = pixels.reshape(high, wide, -1)[:, :, :3]
                if node.image.colorspace_settings.name == "sRGB":
                    pixels = np.where(pixels <= .04045, pixels/12.92, ((pixels+.055)/1.055)**2.4)
                uv = np.empty(len(mesh.loops)*2)
                (mesh.uv_layers.active or mesh.uv_layers[0]).uv.foreach_get("vector", uv)
                at = (uv.reshape(-1, 2)[tri_loops[own]]*bary[own][:, :, None]).sum(1) % 1
                out[own] = pixels[(at[:, 1]*high).astype(int).clip(0, high-1), (at[:, 0]*wide).astype(int).clip(0, wide-1)]
                break
            layer = mesh.color_attributes.get(getattr(node, "layer_name", "") or getattr(node, "attribute_name", ""))
            if node.type in ("VERTEX_COLOR", "ATTRIBUTE") and layer:
                tone = np.empty(len(layer.data)*4)
                layer.data.foreach_get("color", tone)
                tone = tone.reshape(-1, 4)[:, :3]
                if layer.domain == "POINT":
                    loops = np.empty(len(mesh.loops), int)
                    mesh.loops.foreach_get("vertex_index", loops)
                    tone = tone[loops]
                out[own] = (tone[tri_loops[own]]*bary[own][:, :, None]).sum(1)
                break
            todo += [link.from_node for i in node.inputs for link in i.links]
    return out


def _from(starts, points, edges):
    """How far each point is from the starts, along the skin."""
    near = [[] for _ in points]
    long = np.linalg.norm(points[edges[:, 0]]-points[edges[:, 1]], axis=1)
    for (a, b), d in zip(edges.tolist(), long.tolist()):
        near[a].append((b, d))
        near[b].append((a, d))
    far = [np.inf]*len(points)
    todo = [(0., i) for i in starts]
    for _, i in todo:
        far[i] = 0.
    heapify(todo)
    while todo:
        d, i = heappop(todo)
        if d > far[i]:
            continue
        for j, step in near[i]:
            if d+step < far[j]:
                far[j] = d+step
                heappush(todo, (d+step, j))
    far = np.array(far)
    return np.where(np.isfinite(far), far, far[np.isfinite(far)].max(initial=0))


def _nodes():
    """Fur sits on the moving skin. Each saved hair stands for several."""
    name = "Fur on skin"
    tree = bpy.data.node_groups.get(name)
    if tree:
        return tree
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket("Fur", in_out="INPUT", socket_type="NodeSocketGeometry")
    for label, kind in (("Hairs", "NodeSocketInt"), ("Spread", "NodeSocketFloat"), ("Skin", "NodeSocketObject"), ("Map", "NodeSocketString")):
        tree.interface.new_socket(label, in_out="INPUT", socket_type=kind)
    tree.interface.new_socket("Fur", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    new, link = tree.nodes.new, tree.links.new
    start, end, ride, copy, move, shift, scale, curve = (new(k) for k in ("NodeGroupInput", "NodeGroupOutput", "GeometryNodeDeformCurvesOnSurface",
        "GeometryNodeDuplicateElements", "GeometryNodeSetPosition", "FunctionNodeRandomValue", "ShaderNodeVectorMath", "GeometryNodeCurveOfPoint"))
    copy.domain, shift.data_type, scale.operation = "SPLINE", "FLOAT_VECTOR", "SCALE"
    link(start.outputs["Fur"], ride.inputs[0])
    # Hairs remember which way the skin below them faces, for soft light.
    skin, spots, spot, facing, near, keep = (new(k) for k in ("GeometryNodeObjectInfo", "GeometryNodeInputNamedAttribute", "GeometryNodeInputNamedAttribute",
        "GeometryNodeInputNormal", "GeometryNodeSampleUVSurface", "GeometryNodeStoreNamedAttribute"))
    link(start.outputs["Skin"], skin.inputs["Object"])
    skin.transform_space = "RELATIVE"
    spots.data_type = near.data_type = keep.data_type = "FLOAT_VECTOR"
    spot.data_type, keep.domain = "FLOAT_VECTOR", "CURVE"
    link(start.outputs["Map"], spots.inputs["Name"])
    spot.inputs["Name"].default_value, keep.inputs["Name"].default_value = "surface_uv_coordinate", "Skin normal"
    link(skin.outputs["Geometry"], near.inputs["Mesh"])
    link(facing.outputs[0], next(i for i in near.inputs if i.enabled and i.name == "Value"))
    link(next(o for o in spots.outputs if o.enabled), near.inputs["UV Map" if "UV Map" in near.inputs else "Source UV Map"])
    link(next(o for o in spot.outputs if o.enabled), near.inputs["Sample UV"])
    link(ride.outputs[0], keep.inputs["Geometry"])
    link(next(o for o in near.outputs if o.enabled), next(i for i in keep.inputs if i.enabled and i.name == "Value"))
    link(keep.outputs[0], copy.inputs["Geometry"])
    link(start.outputs["Hairs"], copy.inputs["Amount"])
    low, high = [i for i in shift.inputs if i.enabled][:2]
    low.default_value, high.default_value = (-1,)*3, (1,)*3
    link(curve.outputs["Curve Index"], shift.inputs["ID"])
    link(next(o for o in shift.outputs if o.enabled), scale.inputs[0])
    link(start.outputs["Spread"], scale.inputs["Scale"])
    link(copy.outputs["Geometry"], move.inputs["Geometry"])
    link(scale.outputs[0], move.inputs["Offset"])
    link(move.outputs[0], end.inputs[0])
    return tree


def _plush(long=False):
    """Soft fur shines little and is lit like the skin it covers, so it looks even and soft from every side. In long fur single locks show more."""
    mat = bpy.data.materials.new("Long soft fur" if long else "Short fur")
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    base, out = nodes["Principled BSDF"], next(n for n in nodes if n.type == "OUTPUT_MATERIAL")
    tone, way, turn, own, mix, thin, both = (nodes.new(k) for k in ("ShaderNodeAttribute", "ShaderNodeAttribute", "ShaderNodeVectorTransform", "ShaderNodeNewGeometry",
        "ShaderNodeMix", "ShaderNodeBsdfTranslucent", "ShaderNodeMixShader"))
    tone.attribute_name, way.attribute_name = "Shade", "Skin normal"
    turn.vector_type, turn.convert_from, turn.convert_to = "NORMAL", "OBJECT", "WORLD"
    link(way.outputs["Vector"], turn.inputs[0])
    mix.data_type = "VECTOR"
    mix.inputs[0].default_value = .45 if long else .22
    link(turn.outputs[0], mix.inputs[4])
    link(own.outputs["Normal"], mix.inputs[5])
    link(mix.outputs[1], base.inputs["Normal"])
    link(tone.outputs["Color"], base.inputs["Base Color"])
    link(tone.outputs["Color"], thin.inputs["Color"])
    base.inputs["Roughness"].default_value, base.inputs["Specular IOR Level"].default_value = .6, .15
    base.inputs["Sheen Weight"].default_value, base.inputs["Sheen Roughness"].default_value = .35, .4
    both.inputs[0].default_value = .22 if long else .12
    link(base.outputs[0], both.inputs[1])
    link(thin.outputs[0], both.inputs[2])
    link(both.outputs[0], out.inputs["Surface"])
    return mat


def grow(who, length=.02, color=None, *, parts=None, dense=1., mess=.35, clumps=.4, lie=.6, face=.3, feet=.5, ears=.5, tail=1.2, crown=1., plush=False, seed=4, name="Fur"):
    """Cover a character or a mesh with fur in the colors of its skin. Returns the fur object, one for each covered part.

    who     what rigs.Rig, faces.Creature or autorig.person returned, or a mesh object such as a rug
    length  of the longest ordinary hair in meters: about 1/40 of the height of the head for a cat, 1/10 for a teddy bear, 1/4 for a yak
    color   one color for all, or None for the colors of the skin
    parts   the meshes to cover, or None for the biggest one of a character
    dense   1 is normal. Use more for a close-up and less for a crowd.
    mess, clumps, lie   0 to 1: how much hairs differ, how much their tips stick together, and how flat they lie on the skin
    plush   True for the short, even, velvety coat of most cartoon animals, "long" for a shaggy one that is just as soft. False shines like real hair
    face, feet, ears, tail   length around the nose, on hands and feet, on ears and on a tail, against the rest. Fingers get less
    crown   length on top and at the back of the head, for a mop of hair"""
    rig = who if hasattr(who, "parts") else None
    if parts is None:
        parts = [max((ob for ob in rig.parts if ob.type == "MESH"), key=lambda ob: float(np.prod(np.array(ob.dimensions)+1e-3)))] if rig else [who]
    if not 0 < length < 5:
        raise ValueError("length is in meters")
    return [made for k, ob in enumerate(parts) if (made := _cover(ob, rig, length, color, dense, mess, clumps, lie, dict(face=face, feet=feet, ears=ears, tail=tail, crown=crown), plush, seed+k, name))]


def _cover(ob, rig, length, color, dense, mess, clumps, lie, share, plush, seed, name):
    pick = np.random.default_rng(seed)
    mesh = ob.data
    if mesh.uv_layers.get(name):
        raise ValueError(f"{ob.name} has fur already")
    if mesh.users > 1:
        mesh = ob.data = mesh.copy()
    at = rigs._mesh_points(mesh, "co", mesh.vertices, 3)
    m = np.array(ob.matrix_world)
    world = at @ m[:3, :3].T+m[:3, 3]
    scale = abs(np.linalg.det(m[:3, :3]))**(1/3)
    edges = rigs._mesh_points(mesh, "vertices", mesh.edges, 2, int)
    mesh.calc_loop_triangles()
    tris = rigs._mesh_points(mesh, "vertices", mesh.loop_triangles, 3, int)
    corners = rigs._mesh_points(mesh, "loops", mesh.loop_triangles, 3, int)
    slots = np.empty(len(tris), int)
    mesh.loop_triangles.foreach_get("material_index", slots)
    normals = rigs._normals(world, tris)
    # Fur runs away from the nose, along the back and down the legs, as on real animals.
    head = rig.plan["head"] if rig and "head" in rig.plan else None
    if head:
        weight = np.zeros(len(at))
        group = ob.vertex_groups.get("head")
        if group:
            weight = np.array([next((g.weight for g in v.groups if g.group == group.index), 0.) for v in mesh.vertices])
        own = np.flatnonzero(weight > .5) if (weight > .5).any() else np.arange(len(at))
        nose = own[np.argmin(world[own, 1]+.3*np.abs(world[own, 0]))]
        size = np.ptp(world[own], axis=0).max()
    else:
        nose, size = int(np.argmin(world[:, 1]-world[:, 2])), np.ptp(world, axis=0).max()
    far = rigs.relax(_from([nose], world, edges), edges, 10, .5)
    way = np.zeros((len(at), 3))
    a, b = edges.T
    step = (world[b]-world[a])*((far[b]-far[a])/np.maximum(((world[b]-world[a])**2).sum(1), 1e-12))[:, None]
    for axis in range(3):
        way[:, axis] = np.bincount(a, step[:, axis], len(at))+np.bincount(b, step[:, axis], len(at))
    way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
    way = rigs.relax(way+np.array([0, 0, -.35]), edges, 14, .5)
    way -= normals*(way*normals).sum(1)[:, None]
    way /= np.maximum(np.linalg.norm(way, axis=1, keepdims=True), 1e-9)
    # Short on the face, the feet and the ears.
    long, brush = np.ones(len(at)), np.zeros(len(at))
    ease = lambda t: np.clip(t, 0, 1)**2*(3-2*np.clip(t, 0, 1))
    if head:
        long = share["face"]+(1-share["face"])*ease((far/size-.15)/.75)
        kinds = {g.index: g.name for g in ob.vertex_groups}
        ends = {bone: share["feet"] for spec in rig.limbs.values() for bone in (spec["bones"][2], spec.get("toes")) if bone}
        ends.update({link: share["ears" if chain.startswith("ear") else "tail"] for chain, links in rig.plan.chains.items() if chain.startswith(("ear", "tail")) for link in links})
        ends.update({link: .4*share["feet"] for digits in rig.plan.fingers.values() for chain in digits for link in rig.plan.chains[chain]})
        factor = np.array([sum(g.weight*ends.get(kinds[g.group], 1.) for g in v.groups)/max(1e-6, sum(g.weight for g in v.groups)) if v.groups else 1. for v in mesh.vertices])
        long *= rigs.relax(factor, edges, 6, .5)
        if share["tail"] > 3:                           # A bushy tail is a brush: its hairs stand off and stick together in tufts.
            brush = np.clip((long-1.5)/2, 0, 1)
        if share["crown"] != 1:
            low, high = world[own].min(0), world[own].max(0)
            top = ease(((world[:, 2]-low[2])/(high[2]-low[2])-.45)/.4)*ease((world[:, 1]-low[1])/(high[1]-low[1])/.45)*np.clip(2*weight-1, 0, 1)
            long *= 1+(share["crown"]-1)*rigs.relax(top*(factor > .9), edges, 4, .5)
            brush = np.maximum(brush, .7*top*(share["crown"] > 1))
    bald = np.zeros(len(at), bool)
    for e in getattr(rig, "eyes", ()):
        d = np.linalg.norm((world-np.array(e["middle"]))/[1, 1, e["tall"]], axis=1)/e["size"]
        long *= .22+.78*ease((d-1.1)/1.5)
        bald |= d < 1.12
    lips = getattr(rig, "lips", None)
    skin = np.ones(len(tris), bool)
    if lips and lips["ob"] is ob:
        skin = ~np.isin(slots, lips["bare"])
        long *= .35+.65*ease(np.linalg.norm(lips["rest"][:, None]-world[None], axis=2).min(0)/(.5*lips["size"]))
    skin &= ~bald[tris].any(1)
    area = np.linalg.norm(np.cross(world[tris[:, 1]]-world[tris[:, 0]], world[tris[:, 2]]-world[tris[:, 0]]), axis=1)/2*skin
    if not area.sum():
        return None
    # Thin hairs in large numbers. The file keeps one of each group, and Blender adds its neighbors when it draws.
    total, copies = area.sum(), 7
    count = int(np.clip(dense*2.2*total/(length*length)*10, 6000, 60000*max(1., dense)))
    thick = np.clip(1.5*total/(count*copies*length*.8), length*.004, length*(.09 if plush is True else .05))
    # Short hair needs more of it than long hair.
    chance = area/np.maximum(long[tris].mean(1), .3)
    tri = pick.choice(len(tris), count, p=chance/chance.sum())
    u, v = pick.random((2, count))
    u, v = np.where(u+v > 1, 1-u, u), np.where(u+v > 1, 1-v, v)
    bary = np.column_stack([1-u-v, u, v])
    blend = lambda values: (values[tris[tri]]*bary.reshape(count, 3, *[1]*(values.ndim-1))).sum(1)
    root, normal, flow, reach, brush = blend(world), blend(normals), blend(way), blend(long)*length, blend(brush)
    lie, mess, clumps = lie*(1-.40*brush), np.maximum(mess, .55*brush), np.maximum(clumps, .5*brush)
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
    side = np.cross(normal, flow)
    wild = pick.normal(size=(count, 3))
    flow = flow+side*(.45*mess[:, None]*wild[:, :1])
    flow -= normal*(flow*normal).sum(1)[:, None]
    flow /= np.maximum(np.linalg.norm(flow, axis=1, keepdims=True), 1e-9)
    reach = reach*np.clip(1+.30*mess*wild[:, 1], .4, 1.6)
    rise = np.radians(np.clip(78-62*lie+16*mess*wild[:, 2], 6, 88))
    steps = 5
    t = np.linspace(0, 1, steps)
    lines = root[:, None]+reach[:, None, None]*(flow[:, None]*(np.cos(rise)[:, None]*t+.25*lie[:, None]*t*t)[:, :, None]
                                                + normal[:, None]*(np.sin(rise)[:, None]*(t-.42*lie[:, None]*t*t))[:, :, None])
    if clumps.max() > 0:
        groups = pick.choice(count, max(1, count//14), replace=False)
        tree = KDTree(len(groups))
        for i, g in enumerate(groups.tolist()):
            tree.insert(root[g], i)
        tree.balance()
        lead = groups[[tree.find(p)[1] for p in root.tolist()]]
        pull = (lines[lead, -1]-root[lead])*(reach/np.maximum(reach[lead], 1e-9))[:, None]+root[lead]-lines[:, -1]
        near = np.linalg.norm(root-root[lead], axis=1) < 1.2*reach
        lines += (clumps*.75*near)[:, None, None]*pull[:, None]*(t**1.6)[None, :, None]
    # Every face gets its own place on a map, so that each hair finds its spot on the moving skin.
    layer = mesh.uv_layers.new(name=name, do_init=False)
    begin, sides = (np.empty(len(mesh.polygons), int) for _ in range(2))
    mesh.polygons.foreach_get("loop_start", begin)
    mesh.polygons.foreach_get("loop_total", sides)
    face, grid = np.repeat(np.arange(len(sides)), sides), int(np.ceil(np.sqrt(len(sides))))
    turn = 2*np.pi*(np.arange(len(face))-np.repeat(begin, sides))/np.repeat(sides, sides)
    uv = np.column_stack([(face % grid+.5+.42*np.cos(turn))/grid, (face//grid+.5+.42*np.sin(turn))/grid]).astype(np.float32)
    layer.uv.foreach_set("vector", uv.ravel())
    ob.add_rest_position_attribute = True
    data = bpy.data.hair_curves.new(name)
    data.add_curves([steps]*count)
    data.set_types(type="CATMULL_ROM")
    back = np.linalg.inv(m)
    data.position_data.foreach_set("vector", (lines.reshape(-1, 3) @ back[:3, :3].T+back[:3, 3]).astype(np.float32).ravel())

    def save(label, kind, domain, values, key="value"):
        (data.attributes.get(label) or data.attributes.new(label, kind, domain)).data.foreach_set(key, np.asarray(values, np.float32).ravel())
    save("radius", "FLOAT", "POINT", (thick/scale*np.clip(reach/length, .35, 1)[:, None]*(1-.85*t**1.5)[None]).ravel())
    save("surface_uv_coordinate", "FLOAT2", "CURVE", (uv[corners[tri]]*bary[:, :, None]).sum(1), "vector")
    tone = np.tile(np.asarray(color, float), (count, 1)) if color is not None else _colors(ob, corners[tri], bary, slots[tri])
    tone = (1. if plush else .62)*np.maximum(tone, .003)*np.exp((.12 if plush is True else .22)*pick.normal(size=count)*(.4+mess))[:, None]
    shade = np.ones((count, steps, 4))
    shade[:, :, :3] = np.clip(tone[:, None]*(.80+.32*t if plush is True else .58+.60*t)[None, :, None], 0, .95)
    save("Shade", "FLOAT_COLOR", "POINT", shade, "color")
    made = bpy.data.objects.new(f"{ob.name} • {name.lower()}", data)
    (ob.users_collection or [bpy.context.scene.collection])[0].objects.link(made)
    data.materials.append(_plush(plush == "long") if plush else strands.material(tone.mean(0)))
    made.parent = ob
    data.surface, data.surface_uv_map = ob, name
    made["soft"] = True
    tree = _nodes()
    mod = made.modifiers.new(name, "NODES")
    mod.node_group = tree
    keys = {i.name: i.identifier for i in tree.interface.items_tree if i.in_out == "INPUT"}
    getattr(mod.properties.inputs, keys["Hairs"]).value = copies
    getattr(mod.properties.inputs, keys["Skin"]).value, getattr(mod.properties.inputs, keys["Map"]).value = ob, name
    getattr(mod.properties.inputs, keys["Spread"]).value = float(.55*np.sqrt(total/count)/scale)
    return made
