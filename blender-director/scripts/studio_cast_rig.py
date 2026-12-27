"""Bring a finished character by professional artists into a stage, on the same skeleton as every other figure. Used by studio_cast.actor().

The characters come with their own rig, called CloudRig, and with expressions, mouth shapes and hands that the artists posed. Bones of our
skeleton carry their controls, so walks, gestures, moods and touches work the same way, and the artists' own shapes make the face."""
from math import radians
from pathlib import Path
import re
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector as V
from mathutils.kdtree import KDTree

if str(Path(__file__).resolve().parent) not in sys.path:        # Blender runs this file by itself to draw a picture.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import autorig
import faces
import rigs

DIGITS = "Thumb", "Index", "Middle", "Ring", "Pinky"
# The names that different generations of the rig use for the same control.
TRUNK = ("MSTR-Pelvis", "MSTR-Spine_Torso", "MSTR-Spine1_Torso", "MSTR-Torso", "TORSO-Spine")
SPINE = ("FK-Spine", "FK-Spine1", "FK-Belly", "FK-Spine2", "FK-RibCage", "FK-Spine3", "FK-Chest")
LIMBS = {"clavicle": ("MSTR-Clavicle", "FK-Shoulder"), "upper": ("FK-UpperArm", "FK-Upperarm"), "lower": ("FK-Forearm",), "hand": ("FK-Wrist", "FK-Hand"),
         "thigh": ("FK-Thigh",), "shin": ("FK-Knee", "FK-Shin"), "foot": ("FK-Foot",), "toes": ("FK-Toes", "FK-Toe")}
FINGER = "FK-Finger_{}{}{}", "FK-{}{}{}", "FK-{}_{}{}"
GAZE = "MSTR-TGT-Eyes", "TGT-Eyes", "Eyes_Target"
# Parts that hands go through or that never touch anything.
SMALL = re.compile(r"eye|teeth|tooth|tongue|gum|brow|lash|hair|highlight|cornea|ring|necklace|chain|button|pin|buckle|zipper|watch|bracelet|shade|glass|strap|"
                   r"goggle|freckle|binocular|handkerchief|scarf|beard|moustache|proxy|viewport|nomask|nose|compass", re.I)
# Controls that belong to the body. A face that the artists saved never moves them.
BODY = re.compile(r"(FK-(?!Tongue)|IK-|TIP-IK|MSTR-(Spine|Torso|Hips|TGT|P-)|ROOT-(Neck|Head|UpperArm|Thigh)|P-root|root|TGT|PRP-|Properties|action_props|HNG|.*Ponytail|.*Hair)")
# What each feeling is made of, from the shapes the artists posed. Shapes a character does not have come from the single controls instead.
MOODS = {
    "happy": {"eye-content": .7, "mouth-smile": 1.}, "laughing": {"eye-content": 1., "mouth-laugh": 1.}, "sad": {"eye-sad": 1., "mouth-sad": 1.},
    "crying": {"eye-sad": 1., "eye-closure": .45, "mouth-cry": 1.}, "angry": {"eye-angry": 1., "mouth-angry": 1.}, "afraid": {"eye-afraid": 1., "mouth-afraid": 1.},
    "surprised": {"eye-afraid": .8, "eyebrows-up": .6, "mouth-o": .9}, "pain": {"eye-narrow": 1., "eyebrows-inner-up": .4, "mouth-teeth": 1.},
    "disgusted": {"eye-narrow": .8, "mouth-sad": .8}, "sly": {"eye-sly": 1., "mouth-smile": .8}, "worried": {"eye-sad": .8, "mouth-sad": .45},
    "screaming": {"eye-afraid": 1., "mouth-scream": 1.}, "tired": {"eye-relaxed": 1., "eye-closure": .2, "mouth-sad": .2}}
# Shapes that can stand in for each other, best first.
LIKE = {"mouth-laugh": ("mouth-grin", "mouth-smile"), "mouth-cry": ("mouth-sad",), "mouth-angry": ("mouth-teeth", "mouth-sad"), "mouth-afraid": ("mouth-e", "mouth-sad"),
        "mouth-teeth": ("mouth-e", "mouth-i"), "mouth-scream": ("mouth-a",), "mouth-o": ("mouth-u",), "mouth-u": ("mouth-o",), "mouth-e": ("mouth-i",), "mouth-i": ("mouth-e",),
        "mouth-smile": ("mouth-grin",), "eye-sly": ("eye-narrow",), "eye-relaxed": ("eye-content",), "eye-angry": ("eye-focus",)}


def plain(name):
    """A name as the artists gave it, also for the second copy of a character."""
    return re.sub(r"\.\d{3}$", "", name)


def _bags(action):
    return [bag for layer in action.layers for strip in layer.strips for bag in strip.channelbags]


def load(scene, file, group, poses):
    """The character's collection, its skeleton, its meshes, and the poses that were asked for. No scripts come along."""
    texts = set(bpy.data.texts)
    with bpy.data.libraries.load(str(file), link=False) as (there, here):
        if group not in there.collections:
            raise ValueError(f"{Path(file).name} has no collection {group}")
        here.collections = [group]
        names = [n for n in dict.fromkeys(poses) if n in there.actions]
        here.actions = list(names)
    for text in set(bpy.data.texts)-texts:
        bpy.data.texts.remove(text)
    top, actions = here.collections[0], dict(zip(names, here.actions))
    scene.collection.children.link(top)
    everything = list(top.all_objects)
    skeletons = [ob for ob in everything if ob.type == "ARMATURE"]
    rig = max(skeletons, key=lambda ob: len(ob.data.bones))
    shapes = {b.custom_shape for ob in skeletons for b in ob.pose.bones if b.custom_shape}
    for ob in everything:
        if ob in shapes or ob.type == "ARMATURE" and ob != rig:
            ob.hide_render = ob.hide_viewport = True
    meshes = [ob for ob in everything if ob.type == "MESH" and ob not in shapes and not ob.hide_render and len(ob.data.polygons)
              and not any(c.hide_render for c in top.children_recursive if ob.name in c.objects)]
    for ob in meshes:
        if re.search("teeth|tooth", ob.name, re.I):     # Light that sinks in too deep turns small teeth blue.
            for slot in ob.material_slots:
                for node in slot.material.node_tree.nodes if slot.material and slot.material.node_tree else ():
                    if node.type == "BSDF_PRINCIPLED":
                        node.inputs["Subsurface Weight"].default_value = min(.1, node.inputs["Subsurface Weight"].default_value)
    return top, rig, meshes, actions


class Reader(bpy.types.RenderEngine):
    """Blender works out the strands on a scalp only while it renders. This renders nothing and reads them."""
    bl_idname, bl_label, wanted = "BLENDER_DIRECTOR_READER", "Read strands", None

    def render(self, graph):
        Reader.wanted(graph)


def _strands_of(scalp, graph):
    """The points of all strands on a scalp at rest, for each kind of hair: [(name, settings, points, how far
    along the guide each point is, points of the guides, looked up paint)]."""
    out, real, back = [], scalp.evaluated_get(graph), np.array(scalp.matrix_world.inverted())
    for m in real.modifiers:
        if m.type != "PARTICLE_SYSTEM":
            continue
        p = m.particle_system
        t, parents, keys = p.settings, len(p.particles), len(p.particles[0].hair_keys) if p.particles else 0
        if not parents or keys < 2:
            continue
        kids, steps = len(p.child_particles)//parents, 2**t.render_step

        def strand(which):
            points = np.array([p.co_hair(real, particle_no=k, step=step) for k in which for step in range(steps+1)]).reshape(-1, steps+1, 3)
            long = np.maximum(1, np.where(np.any(points != 0, 2), np.arange(steps+1), 0).max(1))        # Many strands of a lock are cut shorter.
            at = np.rint(np.linspace(0, 1, keys)*long[:, None]).astype(int)
            return points[np.arange(len(points))[:, None], at] @ back[:3, :3].T+back[:3, 3], np.rint(at/steps*(keys-1)).astype(int)
        (lines, at), found = strand(range(parents)), {}
        strands, at = strand(range(parents, parents+parents*kids)) if kids else (lines, at)
        for k, layer in enumerate(scalp.data.uv_layers):
            found[layer.name] = "FLOAT2", "vector", np.array([p.uv_on_emitter(m, particle=p.particles[i], particle_no=i, uv_no=k) for i in range(parents)])
        if scalp.data.color_attributes:
            tree = KDTree(len(scalp.data.vertices))
            for v in scalp.data.vertices:
                tree.insert(v.co, v.index)
            tree.balance()
            under = [tree.find(line[0])[1] for line in lines]
            corner = {loop.vertex_index: loop.index for loop in scalp.data.loops}
            for layer in scalp.data.color_attributes:
                found[layer.name] = "FLOAT_COLOR", "color", np.array([layer.data[v if layer.domain == "POINT" else corner.get(v, 0)].color[:] for v in under])
        out.append((p.name, dict(shape=t.shape, root=t.root_radius, tip=t.tip_radius, much=t.radius_scale, close=t.use_close_tip, paint=t.material),
                    strands, at, lines, found))
    return out


def fur(scalps, guides):
    """Hair that the artists bend with a script, as strands that follow the skeleton by themselves. Scripts in downloads never run."""
    scalps, out, read = [ob for ob in scalps if any(m.type == "PARTICLE_SYSTEM" for m in ob.modifiers)], [], {}
    if not scalps:
        return out
    for slot in [slot for ob in scalps for slot in ob.material_slots if slot.material]:
        slot.material.use_transparent_shadow = False            # Cycles 5.3 can crash on see-through hair in haze. Nobody sees the difference.
    room = bpy.data.scenes.new("strands")
    eye = bpy.data.objects.new("strands", bpy.data.cameras.new("strands"))
    for ob in (eye, *scalps):
        room.collection.objects.link(ob)
    bpy.utils.register_class(Reader)
    room.camera, room.render.engine = eye, Reader.bl_idname
    room.render.resolution_x = room.render.resolution_y = 8
    Reader.wanted = lambda graph: read.update({ob.name: _strands_of(ob, graph) for ob in scalps})
    try:
        bpy.ops.render.render(scene=room.name)
    finally:
        bpy.utils.unregister_class(Reader)
        bpy.data.scenes.remove(room)
        bpy.data.cameras.remove(eye.data)
    if len(read) < len(scalps):
        raise RuntimeError(f"Blender could not read the hair of {scalps[0].name}")
    for scalp in scalps:
        done = set()
        for name, t, strands, at, lines, found in read.get(scalp.name, ()):
            guide = guides.get(f"{plain(scalp.name)}-{name}")
            if guide is None:                                   # Fur that grows on skin follows it anyway.
                continue
            (count, keys, _), parents = strands.shape, len(lines)
            along = 1-np.arange(keys)/(keys-1)
            along = along**(1+t["shape"]) if t["shape"] < 0 else along**(1/max(1e-3, 1-t["shape"]))
            width = (along*(t["root"]-t["tip"])+t["tip"])*t["much"]/2
            if t["close"]:
                width[-1] = 0
            hair = bpy.data.hair_curves.new(f"{scalp.name} {name}")
            hair.add_curves([keys]*count)
            hair.attributes["position"].data.foreach_set("vector", strands.astype(np.float32).ravel())
            (hair.attributes.get("radius") or hair.attributes.new("radius", "FLOAT", "POINT")).data.foreach_set("value", np.tile(width, count).astype(np.float32))
            paint = scalp.material_slots[min(t["paint"], len(scalp.material_slots))-1].material if scalp.material_slots else None
            wanted = {n.uv_map if n.type == "UVMAP" else n.attribute_name for n in paint.node_tree.nodes if n.type in ("UVMAP", "ATTRIBUTE")} if paint and paint.node_tree else set()
            for key in wanted & set(found):                     # What the paint looks up on the scalp, at the root of each lock.
                kind, field, values = found[key]
                hair.attributes.new(key, kind, "CURVE").data.foreach_set(field, np.repeat(values, count//parents, 0).astype(np.float32).ravel())
            if paint:
                hair.materials.append(paint)
            points = bpy.data.meshes.new(hair.name)             # The same points on the skeleton. The strands copy them.
            points.from_pydata(strands.reshape(-1, 3).tolist(), [], [])
            mover, ob = bpy.data.objects.new(hair.name+" mover", points), bpy.data.objects.new(hair.name, hair)
            for new in (mover, ob):
                for c in scalp.users_collection:
                    c.objects.link(new)
                new.parent, new.matrix_parent_inverse, new.matrix_basis = scalp.parent, scalp.matrix_parent_inverse, scalp.matrix_basis
            mover.hide_render = True
            for group in guide.vertex_groups:
                mover.vertex_groups.new(name=group.name)
            tree = KDTree(len(guide.data.vertices))
            for v in guide.data.vertices:
                tree.insert(v.co, v.index)
            tree.balance()
            under = np.array([tree.find(co)[1] for co in lines.reshape(-1, 3)]).reshape(parents, keys)
            under = under[np.repeat(np.arange(parents), count//parents)[:, None], at].ravel()
            order = np.argsort(under, kind="stable")
            for mine in np.split(order, np.flatnonzero(np.diff(under[order]))+1):       # Every strand of a lock moves with the guide of the lock.
                for g in guide.data.vertices[under[mine[0]]].groups:
                    mover.vertex_groups[g.group].add(mine.tolist(), g.weight, "REPLACE")
            for old in guide.modifiers:
                if old.type in ("ARMATURE", "LATTICE"):
                    new = mover.modifiers.new(old.name, old.type)
                    for key in ("object", "vertex_group", "use_vertex_groups", "use_bone_envelopes", "use_deform_preserve_volume", "strength"):
                        if hasattr(old, key):
                            setattr(new, key, getattr(old, key))
            ob.modifiers.new("move", "NODES").node_group = _copied(mover)
            out.append(ob)
            done.add(name)
        for m in [m for m in scalp.modifiers if m.type == "PARTICLE_SYSTEM" and m.particle_system.name in done]:
            scalp.modifiers.remove(m)
        if done and not scalp.show_instancer_for_render and not any(m.type == "PARTICLE_SYSTEM" for m in scalp.modifiers):
            scalp.hide_render = True
    return out


def _copied(mover):
    """Points that go where the points of another object are."""
    tree = bpy.data.node_groups.new(mover.name, "GeometryNodeTree")
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    start, other, where, number, sample, put, end = (tree.nodes.new(n) for n in ("NodeGroupInput", "GeometryNodeObjectInfo", "GeometryNodeInputPosition", "GeometryNodeInputIndex",
                                                                               "GeometryNodeSampleIndex", "GeometryNodeSetPosition", "NodeGroupOutput"))
    other.inputs["Object"].default_value, sample.data_type, sample.domain = mover, "FLOAT_VECTOR", "POINT"
    for a, out, b, into in ((start, 0, put, "Geometry"), (other, "Geometry", sample, "Geometry"), (where, 0, sample, "Value"), (number, 0, sample, "Index"),
                            (sample, 0, put, "Position"), (put, 0, end, 0)):
        tree.links.new(a.outputs[out], b.inputs[into])
    return tree


class Player(faces.Faced):
    """A character by professional artists. pose() also takes look, attention, face and blink."""
    acting, lively, droop = 1.1, 1.4, .5

    def __init__(self, scene, name, file, note, height=None):
        self.note, wanted = note, note.get("poses", {})
        self.top, self.her, self.meshes, actions = load(scene, file, note["group"], wanted.values())
        her = self.her
        natural = {b.name: b for b in her.data.bones}
        bones = {n: (b.head_local.copy(), b.tail_local.copy(), b.matrix_local.copy(), b.length) for n, b in natural.items()}
        skin, body = self._felt(scene, name)
        tall = float(skin[:, 2].max())
        self.scale = height/tall if height else 1.
        for n, (a, b, m, long) in bones.items():        # The drawn size. Turns stay the same.
            bones[n] = a*self.scale, b*self.scale, Matrix.Translation(m.translation*self.scale) @ m.to_3x3().to_4x4(), long*self.scale
        skin, size = skin*self.scale, tall*self.scale
        for v, p in zip(body.data.vertices, skin):
            v.co = p
        guides = {plain(ob.name): ob for ob in self.top.all_objects}
        self.fur = fur(self.meshes, guides)
        for ob in guides.values():                      # Guides and other helpers of the artists are no part of the picture.
            if ob.type == "MESH" and not ob.data.polygons:
                ob.hide_render = True
        self.meshes = [ob for ob in self.meshes if not ob.hide_render]+self.fur
        self.carry = {}
        plan = self._skeleton(bones, skin, size)
        self.hair = next((ob for ob in self.meshes if "hair" in ob.name.lower()), None)
        self._shapes(actions, wanted)
        super().__init__(name, scene, plan, [body])
        self.tall = size
        eyes, high = [plan[n][1] for n in ("eye.L", "eye.R") if n in plan], skin[skin[:, 2] > plan["head"][1].z]
        middle = (eyes[0]+eyes[1])/2+V((0, .08, .01))*(eyes[0]-eyes[1]).length/.062 if len(eyes) == 2 else plan["head"][2]      # As in faults.py
        self.rig["skull"] = 1.15*float(np.linalg.norm(high-np.array(middle), axis=1).max())         # Cartoon heads have any size.
        body.hide_render = body.hide_viewport = True
        self._attach_controls(scene, bones)

    # The body

    def _felt(self, scene, name):
        """One hidden skin that hands and seats can feel, as the character is modeled."""
        parts = [ob for ob in self.meshes if not SMALL.search(ob.name.replace(self.note["group"][3:], ""))]
        off = [(m, m.show_viewport) for ob in self.meshes for m in ob.modifiers if m.type in ("SOLIDIFY", "SUBSURF", "PARTICLE_SYSTEM", "MULTIRES")]
        for m, _ in off:                                # The inside of a shirt is no skin.
            m.show_viewport = False
        bpy.context.view_layer.update()
        graph, points, polys, count = bpy.context.evaluated_depsgraph_get(), [], [], 0
        for ob in parts:
            real = ob.evaluated_get(graph)
            mesh = real.to_mesh()
            at = np.array([ob.matrix_world @ v.co for v in mesh.vertices]).reshape(-1, 3)
            points.append(at)
            polys += [tuple(count+i for i in p.vertices) for p in mesh.polygons]
            count += len(at)
            real.to_mesh_clear()
        for m, was in off:
            m.show_viewport = was if m.type != "SUBSURF" else False         # Quick to pose. The picture has the full detail.
        points = np.concatenate(points)
        mesh = bpy.data.meshes.new(name+" felt")
        mesh.from_pydata(points.tolist(), [], polys)
        made = bmesh.new()                              # Some clothes are modeled inside out.
        made.from_mesh(mesh)
        bmesh.ops.recalc_face_normals(made, faces=made.faces)
        made.to_mesh(mesh)
        made.free()
        ob = bpy.data.objects.new(name+" felt", mesh)
        scene.collection.objects.link(ob)
        return points, ob

    def _skeleton(self, bones, skin, size):
        """Our plan of the body from the artists' controls, and which of our bones carries each control: {control: ((bone, share), ...)}."""
        at, end, carry = (lambda n: bones[n][0].copy()), (lambda n: bones[n][1].copy()), self.carry
        find = lambda names, side="": next((n+side for n in names if n+side in bones), None)
        unit, plan = size/1.68, rigs.Plan()
        spine = [n for n in SPINE if n in bones]
        head, neck, trunk = "FK-Head", find(("FK-Neck",)), find(TRUNK)
        hip = at(find(LIMBS["thigh"], ".L"))
        low, high = (at(spine[0]) if spine else V((0, hip.y, hip.z+.02*unit))), at(neck or head)
        top = V((*at(head).xy, max(end(head).z, end("FK-Head_Top").z if "FK-Head_Top" in bones else 0)))
        base = V((0, low.y, min(hip.z, low.z-.02*unit)))
        plan.bone("pelvis", None, base, low)
        if trunk:
            carry[trunk] = (("pelvis", 1.),)
        chest = low.lerp(high, .5) if len(spine) < 2 else at(spine[-1])
        if (high-chest).length < .3*(high-low).length:  # A short last bone. The chest begins where the ribs do.
            chest = next((at(n) for n in reversed(spine) if (high-at(n)).length >= .3*(high-low).length and n != spine[0]), low.lerp(high, .55))
        plan.bone("spine", "pelvis", low, chest).bone("chest", "spine", chest, high)
        for n in spine:
            share = min(1., max(0., (at(n)-low).length/max(1e-6, (chest-low).length)))
            carry[n] = (("spine", 1.),) if share < .05 else (("chest", 1.),) if share > .95 else (("spine", 1.), ("chest", share))
        if neck:
            plan.bone("neck", "chest", high, at(head))
            carry[neck] = (("neck", 1.),)
        plan.bone("head", "neck" if neck else "chest", at(head), top)
        carry[head] = (("head", 1.),)
        for side in (".L", ".R"):
            eye = next((n+side for n in ("CTR-Eye", "Eye", "BB-Eye", "ROOT-Eye", "Eye_Root") if n+side in bones), None)
            if eye:
                plan.bone("eye"+side, "head", at(eye), at(eye)+V((0, -.04*unit, 0)))
        for s, side in rigs.SIDES:
            thigh, shin, foot, toes = (find(LIMBS[k], side) for k in ("thigh", "shin", "foot", "toes"))
            hip, knee, ankle, ball = at(thigh), at(shin), at(foot), at(toes) if toes else end(foot)
            sole = skin[(skin[:, 0]*s > 0) & (skin[:, 2] < max(.06*unit, .8*ankle.z)) & (np.abs(skin[:, 0]-ankle.x) < .12*unit)]
            tip, heel = V((*end(toes).xy, .4*ball.z)) if toes else V((ankle.x, sole[:, 1].min(), .02*unit)), V((ankle.x, sole[:, 1].max()-.012*unit, 0))
            straight = (knee-(hip+ankle)/2).y > -.014*unit
            plan.leg("leg"+side, "pelvis", hip, knee+V((0, -.016*unit*straight, 0)), ankle, ball, bend=(0, -1, 0), tip=tip, heel=heel)
            carry.update({thigh: ((f"leg{side} thigh", 1.),), shin: ((f"leg{side} shin", 1.),), foot: ((f"leg{side} foot", 1.),)})
            if toes:
                carry[toes] = ((f"leg{side} toes", 1.),)
            clavicle, upper, lower, hand = (find(LIMBS[k], side) for k in ("clavicle", "upper", "lower", "hand"))
            start = at(clavicle) if clavicle else V((.35*at(upper).x, at(upper).y, at(upper).z))
            plan.bone("shoulder"+side, "chest", start, at(upper))
            if clavicle:
                carry[clavicle] = (("shoulder"+side, 1.),)
            carry.update({upper: ((f"arm{side} upper", 1.),), lower: ((f"arm{side} lower", 1.),), hand: ((f"arm{side} hand", 1.),)})
            lines, held = [], []
            for digit in DIGITS:
                own = [n for k in (1, 2, 3) for n in [next((f.format(digit, k, side) for f in FINGER if f.format(digit, k, side) in bones), None)] if n]
                if own:
                    points = [at(n) for n in own]+[end(own[-1])]
                    if len(own) == 2:                   # Two bones and a knuckle inside the hand.
                        points.insert(1, points[0].lerp(points[1], .5))
                        own = [own[0], None, own[1]]
                    lines.append(points)
                    held.append(own)
            wrist = at(hand)
            knuckles = sum((line[0] for line in lines[1:]), V())/len(lines[1:]) if len(lines) > 1 else end(hand)
            a, b = at(upper), at(lower)
            straight = (b-(a+wrist)/2).y < .010*unit
            plan.arm("arm"+side, "shoulder"+side, a, b+V((0, .012*unit*straight, 0)), wrist, knuckles, bend=(0, 1, 0), human=True)
            line = [np.array(p) for p in (a, b, wrist, knuckles)]
            gap = np.min([rigs._segment(skin, p, q) for p, q in zip(line, line[1:])], axis=0)
            along = (skin-line[1]) @ (line[2]-line[1])/np.sum((line[2]-line[1])**2)
            near = (along > .2) & (along < .8) & (gap < .12*unit)
            thick = float(np.median(gap[near]))/size if near.any() else .03
            trunk_skin = skin[(gap > max(2.2*thick*size, .05*unit)) & (skin[:, 0]*s > 0) & (skin[:, 2] < a.z-.06*unit) & (skin[:, 2] > .25*size)]
            autorig.hang(plan, "arm"+side, trunk_skin, thick, size, 40)
            if len(lines) in autorig.NAMES:
                elbow = plan.stance[f"arm{side} lower"]
                autorig.add_fingers(plan, "arm"+side, lines)
                plan.stance[f"arm{side} lower"] = elbow     # Elbows bend forwards. The artists' rig spreads the twist of the hand along the forearm.
                for ours, own in zip(autorig.NAMES[len(lines)], held):
                    carry.update({n: ((f"{ours}{k}{side}", 1.),) for k, n in enumerate(own, 1) if n})
        chains = {}
        for n in bones:                                 # Ponytails and long locks swing after the head.
            found = re.fullmatch(r"FK-((?:Hair_)?Ponytail|Hair_\w+?)_?(\d)(\.[LR])?", n)
            if found:
                chains.setdefault((found[1], found[3] or ""), []).append((int(found[2]), n))
        for (what, side), own in chains.items():
            own = [n for _, n in sorted(own)][:4]
            if len(own) > 1:
                ours = what.split("_")[-1].lower()+side
                plan.chain(ours, "head", [at(n) for n in own]+[end(own[-1])])
                carry.update({n: ((bone, 1.),) for n, bone in zip(own, plan.chains[ours])})
        self.eyes_at = sum((plan["eye"+side][1] for side in (".L", ".R")), V())/2 if "eye.L" in plan else at(head)
        return plan

    def _attach_controls(self, scene, bones):
        """Bones of our skeleton that ride along in the places of the artists' controls, and pull them."""
        her, gaze = self.her, next((n for n in GAZE if n in bones), None)
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.mode_set(mode="EDIT")
        made = self.rig.data.edit_bones

        def helper(name, own, parent):
            b = made.new(name)
            b.head, b.tail = (0, 0, 0), (0, bones[own][3], 0)
            b.matrix, b.length, b.parent, b.use_deform = bones[own][2], bones[own][3], made[parent], False
        for own, ways in self.carry.items():
            for k, (ours, _) in enumerate(ways):
                helper(f"to {own} {k}", own, ours)
        if gaze:                                        # The eyes look at a point that circles around them, as far away as the artists put it.
            b = made.new("gaze")
            b.head, b.tail, b.parent, b.use_deform = self.eyes_at, self.eyes_at+V((0, .05*self.scale, 0)), made["head"], False
            helper("to eyes", gaze, "gaze")
        bpy.ops.object.mode_set(mode="OBJECT")
        for b in her.pose.bones:                        # Every limb follows its joints instead of a hand or a foot.
            for key in b.keys():
                if re.match(r"ik_(?!stretch|parents|pole)", key) and isinstance(b[key], (int, float)):
                    b[key] = type(b[key])(0)
        for ob in list(self.top.all_objects):           # One object moves everything and gives it its size.
            if ob.parent is None and ob != her:
                ob.parent = her
        her.parent, her.scale = self.rig, (self.scale,)*3
        for own, ways in self.carry.items():
            for k, (_, share) in enumerate(ways):
                self._pull("COPY_TRANSFORMS", own, f"to {own} {k}", share)
        if gaze:
            c = self._pull("COPY_LOCATION", gaze, "to eyes", 1.)
            her.pose.bones[gaze].constraints.move(len(her.pose.bones[gaze].constraints)-1, 0)
            self.gaze = self.rig.pose.bones["gaze"]
            assert c
        if self.scale != 1:                             # Their skeleton is larger or smaller than ours, so the places it copies are too.
            for b in self.rig.pose.bones:
                if b.name.startswith("to "):
                    b.scale = (self.scale,)*3
        her.data.pose_position = "POSE"

    def _pull(self, kind, own, ours, share):
        c = self.her.pose.bones[own].constraints.new(kind)
        c.target, c.subtarget, c.influence = self.rig, ours, share
        return c
    gaze = None

    # The face

    def _shapes(self, actions, wanted):
        """What every single shape does to the controls: {shape: {(control, property, index): change}}."""
        def read(name):
            out = {}
            for bag in _bags(actions[name]) if name in actions else ():
                for fc in bag.fcurves:
                    found = re.match(r'pose\.bones\["(.+?)"\]\.?(.*)', fc.data_path)
                    if found and found[1] in self.her.pose.bones and not BODY.match(found[1]) and found[2] in ("location", "scale", "rotation_euler", "rotation_quaternion"):
                        out[found[1], found[2], fc.array_index] = fc.evaluate(actions[name].frame_range[0])
            return out
        self.still, saved = {}, {unit: read(name) for unit, name in wanted.items() if not unit.startswith("hand-")}
        for unit in [u for u in saved if u.endswith("-default")]:
            self.still.update(saved.pop(unit))
        for pose in saved.values():
            for key in pose:
                if key not in self.still:
                    self.still[key] = getattr(self.her.pose.bones[key[0]], key[1])[key[2]]
        self.saved = {unit: {key: v-self.still[key] for key, v in pose.items() if abs(v-self.still[key]) > 1e-5} for unit, pose in saved.items()}
        self.closed = self.saved.pop("eye-closed", None)
        self.single = self._single()
        self.sliders = dict.fromkeys([*self.saved, *self.single])
        self.lids = {"left": 0., "right": 0.}
        self.moods = {mood: self._mood(mood) for mood in MOODS}
        for sound in "aeioumf":                         # The artists' own mouths for speech.
            pose = next((u for u in (f"mouth-{sound}", *LIKE.get(f"mouth-{sound}", ())) if u in self.saved), None)
            if pose:
                self.moods[f"say {sound}"] = {pose: 1.}
        self.touched = set()
        for (bone, path, i), value in self.still.items():
            getattr(self.her.pose.bones[bone], path)[i] = value

    def _mood(self, mood):
        """A feeling from this character's own shapes, and from single controls for what the artists did not pose."""
        if mood in self.note.get("moods", {}):
            return self.note["moods"][mood]
        if f"face-{mood}" in self.saved:
            return {f"face-{mood}": 1.}
        made, usual = {}, faces.STRONG[mood]
        for unit, amount in MOODS[mood].items():
            pose = next((u for u in (unit, *LIKE.get(unit, ())) if u in self.saved), None)
            if pose or unit in ("eye-closure", "eyebrows-up", "eyebrows-inner-up"):
                made[pose or unit] = amount
            else:
                kinds = ("eye", "eyebrows") if unit.startswith("eye") else ("mouth",)
                made.update({u: v for u, v in usual.items() if u.split("-")[0] in kinds and "pupil" not in u})
        return made

    def _single(self):
        """Shapes made with single controls, for blinks, brows, speech and what the artists did not pose."""
        has, out = self.her.pose.bones, {}
        lid, low, brow, corner, jaw = (self.note.get(k, usual) for k, usual in (("lid", .04), ("lower", .02), ("brow", .015), ("corner", None), ("jaw", 24)))
        self.lid = lid
        for word, side in (("left", ".L"), ("right", ".R")):
            s = (1 if side == ".L" else -1)*self.note.get("frown", 1)
            up, down, eyebrow = ("ACT-Eyelid_Upper"+side, "ACT-Eyelid_Lower"+side, "MSTR-Eyebrow"+side)
            if up in has:
                out[f"eye-{word}-closure"] = {(up, "location", 1): -lid, (down, "location", 1): .25*low}
                out[f"eye-{word}-opened-up"] = {(up, "location", 1): .30*lid, (down, "location", 1): -.15*low}
                out[f"eye-{word}-slit"] = {(up, "location", 1): -.14*lid, (down, "location", 1): .55*low}
            if eyebrow in has:
                out[f"eyebrows-{word}-up"] = {(eyebrow, "location", 1): brow}
                out[f"eyebrows-{word}-down"] = {(eyebrow, "location", 1): -.8*brow, (eyebrow, "rotation_euler", 2): s*radians(16)}
                out[f"eyebrows-{word}-inner-up"] = {(eyebrow, "location", 1): .5*brow, (eyebrow, "rotation_euler", 2): -s*radians(17)}
        name = next((n for n in ("ACT-MouthCorner", "ACT-Lips_Corner") if n+".L" in has), None)
        hinge = next((n for n in ("MSTR-Jaw", "Jaw") if n in has), None)
        if hinge:
            out["mouth-open"] = {(hinge, "rotation_euler", 0): radians(jaw)}
            out["mouth-part-later"] = {(hinge, "rotation_euler", 0): radians(.12*jaw)}
        if name and corner:                             # Which way the corners of the mouth go: up, and out.
            (up, much), (out_, far) = corner
            for unit, parts in (("corner-puller", ((up, much), (out_, .5*far))), ("retraction", ((out_, far),)), ("pursing", ((out_, -.7*far),)), ("depression", ((up, -.8*much),))):
                out["mouth-"+unit] = {(name+side, "location", axis): amount*(-1 if axis == 0 and side == ".R" and self.note.get("mirror", True) else 1)
                                      for axis, amount in parts for side in (".L", ".R")}
        for unit, pose in (("mouth-open", "mouth-a"), ("mouth-retraction", "mouth-e"), ("mouth-pursing", "mouth-o"), ("mouth-corner-puller", "mouth-smile"), ("mouth-depression", "mouth-sad")):
            pose = next((p for p in (pose, *LIKE.get(pose, ())) if p in self.saved), None)
            if pose:
                out[unit] = self.saved[pose]
        return {unit: {key: v for key, v in parts.items() if key[0] in has} for unit, parts in out.items()}

    def _show(self, frame, amounts, eyes):
        change, shut = {}, {}
        for unit, amount in amounts.items():
            if not amount:
                continue
            if unit.endswith("-closure") and self.closed:
                shut[".L" if "left" in unit else ".R"] = min(1., amount)
                continue
            for key, much in (self.saved.get(unit) or self.single.get(unit) or {}).items():
                change[key] = change.get(key, 0.)+much*amount
        for side, amount in shut.items():               # Closed lids are closed, whatever the rest of the face does.
            for key in {k for k in (*self.closed, *change) if k[0].endswith(side) and re.search("lid|lash", k[0], re.I)}:
                change[key] = change.get(key, 0.)*(1-amount)+self.closed.get(key, 0.)*amount
        if not self.closed:
            for side in (".L", ".R"):
                key = "ACT-Eyelid_Upper"+side, "location", 1
                if key in change:
                    change[key] = max(-self.lid, change[key])
        fresh = {k[:2] for k in change}-self.touched
        before = max((f for f in self.posed if f is not None and frame is not None and f < frame), default=None)
        for bone, path in fresh if before is not None else ():      # A control that starts later was at rest until now.
            self.her.pose.bones[bone].keyframe_insert(path, frame=before)
        self.touched |= fresh
        for bone, path in self.touched:
            b = self.her.pose.bones[bone]
            for i, value in enumerate(getattr(b, path)):
                key = bone, path, i
                if key not in self.still:
                    self.still[key] = value
                getattr(b, path)[i] = self.still[key]+change.get(key, 0.)
            if frame is not None:
                b.keyframe_insert(path, frame=frame)
        if self.gaze and eyes:
            # Behind a small opening sits a huge ball. Turned as far as a real eye, its pupil would hide in the corner.
            nod, _, side = np.mean([eyes[e] for e in eyes], axis=0)*self.note.get("eyes", 1.)
            self.gaze.rotation_mode = "QUATERNION"
            self.gaze.rotation_quaternion = rigs.rotation((nod, 0, side)).to_quaternion()
            if frame is not None:
                self.gaze.keyframe_insert("rotation_quaternion", frame=frame)


def draw(film, key, out):
    """One picture with the whole character and its feelings, each with its name."""
    import tempfile

    import studio_cast
    import looks
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    scene = bpy.context.scene
    who = studio_cast.actor(scene, key, film=film)
    _, low, high = who.plan["head"]
    head, tall = (high-low).length, who.tall
    wide = max(abs((ob.matrix_world @ V(corner)).x) for ob in who.meshes for corner in ob.bound_box)
    middle = V((0, low.y, who.eyes_at.z-.12*head))
    for spot, power, size in (((-1.8, -2.6, 1.8), 150, 1.6), ((2, -1.6, .6), 50, 2), ((.8, 2, 2), 110, 1)):
        for center, unit in ((middle, head), (V((0, 0, tall/2)), tall)):
            light = bpy.data.objects.new("Light", bpy.data.lights.new("Light", "AREA"))
            light.data.energy, light.data.size, light.location = power*unit*unit*(.5 if unit == tall else .7), size*unit, center+V(spot)*unit
            light.rotation_euler = (center-light.location).to_track_quat("-Z", "Y").to_euler()
            scene.collection.objects.link(light)
    world = scene.world or bpy.data.worlds.new("World")
    scene.world, world.color = world, (.16, .17, .19)
    for node in world.node_tree.nodes if world.node_tree else ():
        if node.type == "BACKGROUND":
            node.inputs[0].default_value = (.16, .17, .19, 1)
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.type, scene.camera, render = "ORTHO", cam, scene.render
    cam.data.clip_start = .01*tall
    scene.collection.objects.link(cam)
    label = bpy.data.objects.new("Label", bpy.data.curves.new("Label", "FONT"))
    label.data.body, label.data.size, label.parent, label.location = "", .11, cam, (0, 0, -.5)
    ink = bpy.data.materials.new("Ink")
    if not ink.node_tree:
        ink.use_nodes = True
    ink.node_tree.nodes.clear()
    light, end = ink.node_tree.nodes.new("ShaderNodeEmission"), ink.node_tree.nodes.new("ShaderNodeOutputMaterial")
    ink.node_tree.links.new(light.outputs[0], end.inputs[0])
    label.data.materials.append(ink)
    scene.collection.objects.link(label)
    render.image_settings.file_format, render.resolution_percentage, scene.view_settings.view_transform = "PNG", 100, "AgX"
    render.use_persistent_data, scene.eevee.taa_render_samples = True, 12
    if looks.without_card():
        looks.engine(scene, "cycles", 6)
    side = 240

    def shot(at, scale, wide, high, words=""):
        cam.data.ortho_scale, cam.location = scale, at+V((.35, -1, .04)).normalized()*4*tall
        cam.rotation_euler = (at-cam.location).to_track_quat("-Z", "Y").to_euler()
        label.data.body, label.scale, label.location = words, (scale,)*3, (-.47*scale, .39*scale, -2*tall)
        render.resolution_x, render.resolution_y, render.filepath = wide, high, str(Path(temp)/"shot.png")
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(render.filepath, check_existing=False)
        pixels = np.array(image.pixels[:], np.float32).reshape(high, wide, -1)[..., :3]
        bpy.data.images.remove(image)
        return pixels
    with tempfile.TemporaryDirectory() as temp:
        far = tuple(middle+V((2.1, -6, .2))*tall)
        who.pose(None, **who.alive(1., look=far))
        columns, moods = [shot(V((0, 0, tall*.5)), 1.12*max(tall, 2*wide), 360, 3*side)], ["", *MOODS, "say a"]
        tiles = []
        for mood in moods:
            who.pose(None, look=far, attention=.4, face={mood: 1.} if mood else {})
            tiles.append(shot(middle, 1.5*head, side, side, mood or "at rest"))
        columns += [np.concatenate(tiles[k::5][::-1]) for k in range(5)]
    sheet = np.concatenate(columns, 1)
    image = bpy.data.images.new("Sheet", sheet.shape[1], sheet.shape[0])
    image.pixels.foreach_set(np.dstack([sheet, np.ones(sheet.shape[:2], np.float32)]).ravel())
    image.file_format, image.filepath_raw = "JPEG", str(out)
    image.save()


if __name__ == "__main__":
    draw(*sys.argv[sys.argv.index("--")+1:][:3])
