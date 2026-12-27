"""Cloth that hangs, swings and folds: the clothes of people, who wear them by themselves, and capes, flags, curtains or blankets.

It is Blender's own cloth simulation. Clothes are held where real ones sit on a body and stay close to where the skin would carry them,
so that nothing slips off or tears. Building a scene leaves the cloth alone. It is worked out right before frames are drawn, see settle()."""
from math import sin

import bpy
import numpy as np
from mathutils import Matrix, Vector as V
from mathutils.bvhtree import BVHTree

WIND = 600                      # Strength of a wind field for a push of one meter per second squared.
LEAD = 14                       # Frames before the first one, in which cloth settles into folds.
FINE = .009                     # Length of an edge of clothes, as a share of the height of the person.
# Kilograms per square meter, how much it resists stretching, how much it resists folds, and how much the air slows it.
KINDS = {"silk": (.12, 8, .05, 1.5), "cotton": (.25, 12, 1, 2), "wool": (.4, 15, 4, 2), "canvas": (.5, 30, 12, 2), "leather": (.8, 40, 40, 1)}


def _nodes(name, build):
    """A geometry node group with one mesh in and one out."""
    tree = bpy.data.node_groups.get(name)
    if tree is None:
        tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
        for way in ("INPUT", "OUTPUT"):
            tree.interface.new_socket("Geometry", in_out=way, socket_type="NodeSocketGeometry")
        first, last = tree.nodes.new("NodeGroupInput"), tree.nodes.new("NodeGroupOutput")
        build(tree, first.outputs[0], last.inputs[0])
    return tree


def _read(tree, name, kind):
    node = tree.nodes.new("GeometryNodeInputNamedAttribute")
    node.data_type = kind
    node.inputs["Name"].default_value = name
    return node.outputs["Attribute"]


def _math(tree, kind, a, b=None, vector=False):
    node = tree.nodes.new("ShaderNodeVectorMath" if vector else "ShaderNodeMath")
    node.operation = kind
    for socket, value in zip([s for s in node.inputs if s.enabled or not vector], (a, b)):
        if hasattr(value, "links"):
            tree.links.new(value, socket)
        elif value is not None:
            socket.default_value = value
    return node.outputs["Value"] if vector and kind in ("LENGTH", "DOT_PRODUCT") else node.outputs[0]


def _remember(tree, mesh, out):
    """Keep the place that the skeleton gives to the cloth, and the way that leads out of the body there."""
    for name, kind in (("Worn", "GeometryNodeInputPosition"), ("Out", "GeometryNodeInputNormal")):
        store = tree.nodes.new("GeometryNodeStoreNamedAttribute")
        store.data_type, store.domain = "FLOAT_VECTOR", "POINT"
        store.inputs["Name"].default_value = name
        tree.links.new(mesh, store.inputs["Geometry"])
        tree.links.new(tree.nodes.new(kind).outputs[0], store.inputs["Value"])
        mesh = store.outputs[0]
    tree.links.new(mesh, out)


def _hold(tree, mesh, out):
    """Let cloth go only so far from there: freely at first, and never further than the amount in Give, or into the skin."""
    worn, give = _read(tree, "Worn", "FLOAT_VECTOR"), _read(tree, "Give", "FLOAT")
    away = _math(tree, "SUBTRACT", tree.nodes.new("GeometryNodeInputPosition").outputs[0], worn, True)
    ways = _read(tree, "Out", "FLOAT_VECTOR")
    raised, along = tree.nodes.new("ShaderNodeVectorMath"), tree.nodes.new("GeometryNodeBlurAttribute")
    raised.operation, along.data_type = "SCALE", "FLOAT_VECTOR"
    tree.links.new(ways, raised.inputs[0])
    tree.links.new(_math(tree, "DOT_PRODUCT", away, ways, True), raised.inputs["Scale"])
    tree.links.new(_math(tree, "SUBTRACT", away, raised.outputs[0], True), next(i for i in along.inputs if i.enabled and i.name == "Value"))
    along.inputs["Iterations"].default_value = 12               # Evenly along the skin, or cloth folds over itself. A skirt may do as it likes.
    tree.links.new(_read(tree, "Flat", "FLOAT"), along.inputs["Weight"])
    away = _math(tree, "ADD", raised.outputs[0], next(o for o in along.outputs if o.enabled), True)
    far = _math(tree, "MAXIMUM", _math(tree, "LENGTH", away, vector=True), 1e-6)
    most = _math(tree, "MAXIMUM", give, 1e-5)
    share = _math(tree, "DIVIDE", _math(tree, "MULTIPLY", most, _math(tree, "TANH", _math(tree, "DIVIDE", far, most))), far)
    scale = tree.nodes.new("ShaderNodeVectorMath")
    scale.operation = "SCALE"
    tree.links.new(away, scale.inputs[0])
    tree.links.new(share, scale.inputs["Scale"])
    moved = scale.outputs[0]
    sunk = _math(tree, "ADD", _math(tree, "DOT_PRODUCT", moved, ways, True), _read(tree, "Room", "FLOAT"))
    lift = tree.nodes.new("ShaderNodeVectorMath")
    lift.operation = "SCALE"
    tree.links.new(ways, lift.inputs[0])
    tree.links.new(_math(tree, "MULTIPLY", _math(tree, "MINIMUM", sunk, 0.), -1.), lift.inputs["Scale"])
    place = tree.nodes.new("GeometryNodeSetPosition")
    tree.links.new(mesh, place.inputs["Geometry"])
    tree.links.new(_math(tree, "ADD", worn, _math(tree, "ADD", moved, lift.outputs[0], True), True), place.inputs["Position"])
    tree.links.new(place.outputs[0], out)


def _maker(tree):
    """Short ways to add a node with settings and to find a socket that is in use by its name."""
    def node(kind, **settings):
        one = tree.nodes.new(kind)
        for name, value in settings.items():
            setattr(one, name, value)
        return one
    return node, lambda some, name: next(s for s in some if s.enabled and s.name == name)


def _above(below, gap):
    """Cloth that lies on another garment keeps a small gap to it, or the lower one would show through between their points."""
    def build(tree, mesh, out):
        node, socket = _maker(tree)
        info, at = node("GeometryNodeObjectInfo", transform_space="RELATIVE"), node("GeometryNodeInputPosition").outputs[0]
        info.inputs["Object"].default_value = below
        spot, way = node("GeometryNodeProximity", target_element="FACES"), node("GeometryNodeSampleNearestSurface", data_type="FLOAT_VECTOR")
        tree.links.new(info.outputs["Geometry"], spot.inputs[0])
        tree.links.new(info.outputs["Geometry"], way.inputs["Mesh"])
        tree.links.new(node("GeometryNodeInputNormal").outputs[0], socket(way.inputs, "Value"))
        away, ways = _math(tree, "SUBTRACT", at, spot.outputs["Position"], True), socket(way.outputs, "Value")
        high = _math(tree, "DOT_PRODUCT", away, ways, True)
        flat = _math(tree, "SUBTRACT", _math(tree, "MULTIPLY", spot.outputs["Distance"], spot.outputs["Distance"]), _math(tree, "MULTIPLY", high, high))
        fits = _math(tree, "MULTIPLY", _math(tree, "LESS_THAN", flat, gap*gap), _math(tree, "LESS_THAN", spot.outputs["Distance"], 5*gap))       # Not beyond its edge.
        push, even = _math(tree, "MULTIPLY", fits, _math(tree, "MAXIMUM", _math(tree, "SUBTRACT", gap, high), 0.)), node("GeometryNodeBlurAttribute", data_type="FLOAT")
        tree.links.new(push, socket(even.inputs, "Value"))
        even.inputs["Iterations"].default_value = 3
        lift, place = node("ShaderNodeVectorMath", operation="SCALE"), node("GeometryNodeSetPosition")
        tree.links.new(ways, lift.inputs[0])
        tree.links.new(_math(tree, "MAXIMUM", push, socket(even.outputs, "Value")), lift.inputs["Scale"])
        tree.links.new(mesh, place.inputs["Geometry"])
        tree.links.new(lift.outputs[0], place.inputs["Offset"])
        tree.links.new(place.outputs[0], out)
    return build


def cover(top, bottom, size):
    """Let a shirt lie on the trousers as they really move."""
    top.modifiers.new("Above", "NODES").node_group = _nodes(f"Cloth above {bottom.name}", _above(bottom, .0035*size))
    top.modifiers.move(len(top.modifiers)-1, next(i for i, m in enumerate(top.modifiers) if m.name in ("Lining", "Soft")))


def _tuck(tree, mesh, out):
    """The band of a hem or cuff, with its turned-in edge, moves with the cloth above it. By themselves its layers would be pushed through each other."""
    node, socket = _maker(tree)
    worn, inside = _read(tree, "Worn", "FLOAT_VECTOR"), node("FunctionNodeCompare", data_type="FLOAT", operation="GREATER_THAN")
    tree.links.new(_read(tree, "Lining", "FLOAT"), socket(inside.inputs, "A"))
    socket(inside.inputs, "B").default_value = .5
    moved = _math(tree, "SUBTRACT", node("GeometryNodeInputPosition").outputs[0], worn, True)
    keep, flat, front = node("GeometryNodeStoreNamedAttribute", data_type="FLOAT_VECTOR", domain="POINT"), node("GeometryNodeSetPosition"), node("GeometryNodeDeleteGeometry", domain="POINT")
    keep.inputs["Name"].default_value = "Moved"
    tree.links.new(mesh, keep.inputs["Geometry"])
    tree.links.new(moved, socket(keep.inputs, "Value"))
    tree.links.new(keep.outputs[0], flat.inputs["Geometry"])
    tree.links.new(worn, flat.inputs["Position"])
    tree.links.new(flat.outputs[0], front.inputs["Geometry"])
    tree.links.new(inside.outputs[0], front.inputs["Selection"])
    near, take, place = node("GeometryNodeSampleNearest", domain="POINT"), node("GeometryNodeSampleIndex", data_type="FLOAT_VECTOR", domain="POINT"), node("GeometryNodeSetPosition")
    for some in (near, take):
        tree.links.new(front.outputs[0], some.inputs["Geometry"])
    tree.links.new(worn, near.inputs["Sample Position"])
    tree.links.new(near.outputs[0], take.inputs["Index"])
    tree.links.new(_read(tree, "Moved", "FLOAT_VECTOR"), socket(take.inputs, "Value"))
    tree.links.new(mesh, place.inputs["Geometry"])
    tree.links.new(inside.outputs[0], place.inputs["Selection"])
    tree.links.new(_math(tree, "ADD", worn, socket(take.outputs, "Value"), True), place.inputs["Position"])
    tree.links.new(place.outputs[0], out)


def _rims(faces, count):
    """The open edges of a garment, as groups of points: the neckline, the sleeves, the hem."""
    seen = {}
    for f in faces:
        for a, b in zip(f, (*f[1:], f[0])):
            key = min(a, b), max(a, b)
            seen[key] = seen.get(key, 0)+1
    group = {}
    for (a, b), times in seen.items():
        if times == 1:
            one, two = group.get(a, {a}), group.get(b, {b})
            both = one | two
            for i in both:
                group[i] = both
    return [sorted(g) for g in {id(g): g for g in group.values()}.values() if len(g) >= 6]


def _show(m, on):
    m.show_viewport = m.show_render = on


def _cloth(ob, kind, held, touches, gap):
    if kind not in KINDS:
        raise ValueError(f"No cloth called {kind}. Use: {', '.join(KINDS)}")
    m = ob.modifiers.new("Cloth", "CLOTH")
    s, hit = m.settings, m.collision_settings
    s.mass, stretch, fold, s.air_damping = KINDS[kind]
    s.quality = 7
    s.tension_stiffness = s.compression_stiffness = stretch
    s.shear_stiffness, s.bending_stiffness = .4*stretch, fold
    s.tension_damping = s.compression_damping = s.shear_damping = 5
    s.bending_damping, s.vertex_group_mass = .5, held
    hit.collision_quality, hit.distance_min, hit.collection = 2, gap, touches
    m.settings.effector_weights.wind = 0
    _show(m, False)                                             # Until settle(), so that building a scene stays quick.
    ob["fabric"] = True
    return m


def _twin(body):
    """The same hidden body once more. Blender mixes up cloths that touch one object at the same time."""
    other = body.copy()
    body.users_collection[0].objects.link(other)
    return other


def _touching(ob, others):
    group = bpy.data.collections.new(ob.name+" touches")
    for other in others:
        group.objects.link(other)
    return group


def _outside(ob, body, gap):
    last = ob.modifiers.new("Outside the body", "SHRINKWRAP")
    last.target, last.wrap_method, last.wrap_mode, last.offset = body, "NEAREST_SURFACEPOINT", "OUTSIDE", gap
    _show(last, False)


def hang(ob, held="top", touches=(), kind="cotton", wind=None, loose=0., on=None):
    """Turn a mesh into cloth: a flag, a cape, a curtain, a blanket. It needs points every 2 to 5 cm to fold.

    held    what does not fall: "top", "left", "right" for an edge, "corners", None, a vertex group, or a function of a point of the mesh.
            It follows the object and its parent
    touches objects that it lies on or that push it
    wind    a function that gives the wind at a second, in meters per second squared, as for the hair of people
    loose   more cloth than the frame it hangs in, as a share: .25 lets a curtain that was made flat fall in folds
    on      (figure, bone) for something to wear, such as a cape on (mira, "chest"). Model it where it belongs while the figure stands
            straight at the center, before any pose. It rests on the body of a person by itself"""
    inner = None
    if on:
        figure, bone = on
        inner = getattr(figure, "under", None)
        if bone not in figure.joints:
            raise ValueError(f"There is no {bone}. Choose one of {', '.join(figure.joints)}")
        ob.data.transform(ob.matrix_basis)
        ob.matrix_basis = Matrix.Identity(4)
        ob.vertex_groups.new(name=bone).add(range(len(ob.data.vertices)), 1, "REPLACE")
        ob.modifiers.new("Skeleton", "ARMATURE").object = figure.rig
        touches = [*touches, *([_twin(inner)] if inner else [])]
    mesh, points = ob.data, np.array([v.co for v in ob.data.vertices])
    low, high = points.min(0), points.max(0)
    near = .02*max(high-low)
    wide = int(np.argmax((high-low)[:2]))
    ways = {"top": lambda p: p[2] > high[2]-near, "left": lambda p: p[wide] < low[wide]+near, "right": lambda p: p[wide] > high[wide]-near,
            "corners": lambda p: p[2] > high[2]-near and (p[wide] < low[wide]+near or p[wide] > high[wide]-near), None: lambda p: False}
    if held in ob.vertex_groups if isinstance(held, str) else False:
        name = held
    else:
        rule = ways.get(held) if held is None or isinstance(held, str) else held
        if rule is None:
            raise ValueError(f"Hold it by top, left, right, corners, None, a function or a vertex group, not by {held}")
        group = ob.vertex_groups.new(name="Held")
        name = group.name
        chosen = [i for i, p in enumerate(points) if rule(p)]
        if held is not None and not chosen:
            raise ValueError("No point of the mesh is held there")
        if chosen:
            group.add(chosen, 1, "REPLACE")
    long = np.median([(mesh.vertices[a].co-mesh.vertices[b].co).length for a, b in (e.vertices for e in mesh.edges)])*max(ob.scale)
    if long > .12*max(1, max(high-low)*max(ob.scale)/2):
        raise ValueError(f"The points of {ob.name} are {long*100:.0f} cm apart. Subdivide the mesh to 2 to 5 cm, or it cannot fold")
    for other in touches:
        if not any(m.type == "COLLISION" for m in other.modifiers):
            other.modifiers.new("Collision", "COLLISION")
            other.collision.thickness_outer, other.collision.cloth_friction = .004, 8
    group = _touching(ob, touches) if touches else None
    m = _cloth(ob, kind, name, group, .012 if inner else .004)
    if inner:
        _outside(ob, inner, .012)                               # Room for a shirt.
    m.settings.shrink_min = -loose
    m.collision_settings.use_self_collision, m.collision_settings.self_distance_min = True, .004
    if wind:
        blow([ob], wind)
    return m


def blow(obs, wind, scene=None):
    """Let a wind move cloth. It is a function that gives meters per second squared at a second."""
    scene = scene or bpy.context.scene
    fps = scene.render.fps/scene.render.fps_base
    field = bpy.data.objects.new(obs[0].name+" wind", None)
    scene.collection.objects.link(field)
    # Keyframes on a force field make Blender 5.2 look for a rigid-body world even for cloth alone.
    # Animate a parent instead and share its strength through a simple property driver.
    control = bpy.data.objects.new(field.name+" control", None)
    scene.collection.objects.link(control)
    field.parent = control
    field.empty_display_size = control.empty_display_size = .01
    control.rotation_mode = "QUATERNION"
    with bpy.context.temp_override(object=field, active_object=field, selected_objects=[field], scene=scene):
        bpy.ops.object.forcefield_toggle()
    field.field.type, field.field.noise, field.field.flow = "WIND", 1.5, 0
    group = bpy.data.collections.new(field.name)
    group.objects.link(field)
    for f in range(scene.frame_start-LEAD, scene.frame_end+2):
        way, t = V(wind(max(0, f-1)/fps)), f/fps
        way += .4*way.cross(V((0, 0, 1)))*(sin(6.9*t)+.6*sin(14.7*t+1))         # Air never comes from one side only, and that makes waves.
        control.rotation_quaternion = way.to_track_quat("Z", "Y") if way.length > 1e-6 else (1, 0, 0, 0)
        control["strength"] = WIND*way.length
        control.keyframe_insert("rotation_quaternion", frame=f)
        control.keyframe_insert('["strength"]', frame=f)
    driver = field.driver_add("field.strength").driver
    driver.type = "AVERAGE"
    source = driver.variables.new().targets[0]
    source.id, source.data_path = control, '["strength"]'
    for ob in obs:
        for m in ob.modifiers:
            if m.type == "CLOTH":
                m.settings.effector_weights.collection, m.settings.effector_weights.wind = group, 1


def _hang(points, faces, weights, names, size, bottom, over=None):
    """How tightly each point is held, 0 to 1, how far it may go, in meters, and where it hangs in the air, 0 to 1.

    over is what hangs over it, as points and faces, such as a shirt over trousers."""
    own = lambda *parts: weights[:, [i for i, n in enumerate(names) if any(p in n for p in parts)]].sum(1)
    arms, legs, top = own("arm."), own("leg."), own("neck", "shoulder")
    up = np.zeros_like(points)
    for f in faces:
        up[f] += np.cross(points[f[2]]-points[f[0]], points[f[-1]]-points[f[1]])
    up = (up/np.maximum(np.linalg.norm(up, axis=1, keepdims=True), 1e-12))[:, 2]
    held = np.full(len(points), .02)
    high = points[:, 2].max()
    if not bottom:                                              # A shirt rests on the shoulders.
        held = np.maximum(held, .30*np.clip((up-.25)/.4, 0, 1)*np.clip(top+arms, 0, 1))
    skirt = False
    for rim in _rims(faces, len(points)):
        z, arm, leg = points[rim][:, 2].mean(), arms[rim].mean(), legs[rim].mean()
        if bottom and z > high-.06*size:
            amount, reach = 1., .03*size                        # A belt.
        elif arm > .5:
            amount, reach = .25, .02*size                       # A cuff or the end of a sleeve.
        elif z > high-.16*size and not bottom:
            amount, reach = .8, .02*size                        # A neckline, straps.
        elif leg > .5 and np.ptp(points[rim][:, 0]) < .09*size:
            amount, reach = .20, .02*size                       # Around an ankle.
        else:
            skirt = skirt or z < .4*size
            continue
        gap = np.sqrt(((points[:, None]-points[rim][None])**2).sum(2).min(1))
        held = np.maximum(held, amount*np.clip(1-gap/reach, 0, 1)**.5)
    held = np.maximum(held, .12*np.clip(arms, 0, 1))
    give = size*(.004+.05*(1-held)**4)
    for limb, most in (arms, .012), (0*legs if skirt else legs, .03):           # Less than the limb is thick, or it would slip off.
        give = give+np.clip(limb*1.5, 0, 1)*(np.minimum(give, most*size)-give)
    free = np.clip(legs*3, 0, 1)*skirt                                          # A skirt hangs in the air below the hip.
    give = give+20*size*free**2
    if over is not None:                                        # Trousers stay flat below a shirt, or they would push through it.
        tree, out = BVHTree.FromPolygons(over[0].tolist(), over[1]), _ways(points, faces)
        near = np.array([tree.find_nearest(p)[3] for p in points])
        below = np.array([tree.ray_cast(V(p), V(n), .08*size)[0] is not None for p, n in zip(points, out)])
        hidden = np.maximum(np.clip(2-near/(.02*size), 0, 1), below)
        held, give = np.maximum(held, .6*hidden), give*(1-hidden)+.0015*size*hidden
    return held, give, free


def wear(rig, ob, inner, size, bottom, room, kind="cotton", over=None):
    """Make a garment of a person into cloth. Its points already follow the skeleton. room is how far each is from the skin."""
    mesh = ob.data
    points = np.array([v.co for v in mesh.vertices])
    faces = [list(p.vertices) for p in mesh.polygons]
    names = [g.name for g in ob.vertex_groups]
    weights = np.zeros((len(points), len(names)))
    for v in mesh.vertices:
        for g in v.groups:
            weights[v.index, g.group] = g.weight
    held, give, free = _hang(points, faces, weights, names, size, bottom, over)
    pins = ob.vertex_groups.new(name="Held")
    for i, amount in enumerate(held.tolist()):
        pins.add([i], amount, "REPLACE")
    body = BVHTree.FromPolygons([v.co for v in inner.data.vertices], [p.vertices for p in inner.data.polygons])
    lining = np.array([n.dot(body.find_nearest(p)[1]) < -.2 for p, n in zip(map(V, points), map(V, _ways(points, faces)))])
    if lining.any():                                            # With the band around it, which is one piece with it.
        lining = np.array([np.linalg.norm(points[lining]-p, axis=1).min() < .008*size for p in points])
    for name, values in (("Flat", 1-free), ("Lining", lining*(free < .1)), ("Give", give), ("Room", np.clip(room-.002*size, 0, .01*size)+.2*size*free)):
        mesh.attributes.new(name, "FLOAT", "POINT").data.foreach_set("value", values.astype(np.float32))
    loose = float(np.clip(np.median(room)/(.012*size), 0, 1))
    edges = np.array([e.vertices[:] for e in mesh.edges])
    long = np.median(np.linalg.norm(points[edges[:, 0]]-points[edges[:, 1]], axis=1))/size
    group = _touching(ob, [_twin(inner)])
    smooth = ob.modifiers["Smooth"]
    smooth.levels = smooth.render_levels = max(0, min(3, round(np.log2(long/FINE))))
    for name, build in (("Worn", _remember), ("Cloth", None), ("Close", _hold)):
        if build:
            ob.modifiers.new(name, "NODES").node_group = _nodes("Cloth "+name, build)
        else:
            m = _cloth(ob, kind, pins.name, group, .0018*size)
            m.settings.pin_stiffness, m.settings.quality = 10, 12
            m.settings.air_damping *= .35                       # At a walk a skirt swings with the legs. It does not stream behind like a flag.
            m.settings.shrink_min = -.02-.05*loose              # A little more cloth than the body needs makes the folds.
    _outside(ob, inner, .0022*size)
    if lining.any():
        ob.modifiers.new("Lining", "NODES").node_group = _nodes("Cloth Lining", _tuck)
    end = ob.modifiers.new("Soft", "SUBSURF")
    end.levels, end.render_levels = 0, 1


def _ways(points, faces):
    """The way out of a surface at each of its points."""
    out = np.zeros_like(points)
    for f in faces:
        out[f] += np.cross(points[f[2]]-points[f[0]], points[f[-1]]-points[f[1]])
    return out/np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)


def _thick(points, faces, out, garment, size):
    """How far a garment lies outside of each point of the body. Around its edge that runs out gently."""
    tree, thick = BVHTree.FromPolygons(garment[0].tolist(), garment[1]), np.zeros(len(points))
    for i, (p, n) in enumerate(zip(points, out)):
        n, gone = V(n), 0.
        for _ in range(4):                                      # Pass the lining, which faces inward.
            hit = tree.ray_cast(V(p)+n*(gone-.01*size), n, .06*size-gone)
            if hit[0] is None:
                break
            gone += hit[3]+1e-5
            if hit[1].dot(n) > 0:
                thick[i] = max(0, gone-.01*size)+.0016*size
                break
    pairs = np.array(sorted({tuple(sorted((f[i], f[i-1]))) for f in faces for i in range(len(f))}))
    a, b = np.vstack([pairs, pairs[:, ::-1]]).T
    slope = .3*np.linalg.norm(points[a]-points[b], axis=1)
    for _ in range(20):
        np.maximum.at(thick, a, thick[b]-slope)
    return thick


def under(rig, world, faces, shares, size, wearing=None):
    """The body below the clothes, for cloth to rest on. Nobody sees it. Hands are left out, because a skirt would hang on them.

    wearing is a garment as points and faces that lies below the cloth, such as the trousers below a shirt."""
    names = list(rig.joints)
    hands = shares[:, [i for i, n in enumerate(names) if any("hand" in above for above in rig._above(n))]].sum(1)
    faces = [f for f in faces if hands[f].mean() < .5]
    out = _ways(world, faces)
    thick = _thick(world, faces, out, wearing, size) if wearing else np.zeros(len(world))
    ob = rig._mesh("Under the clothes", world+out*(thick-.002*size)[:, None], [], [[(a, 0) for a in f] for f in faces], None)
    rig.weigh(ob, shares)
    ob.hide_render, ob["soft"] = True, bool(wearing)              # Hands and seats feel the body and the real clothes, not this one.
    ob.modifiers.new("Collision", "COLLISION")
    ob.collision.thickness_outer, ob.collision.thickness_inner, ob.collision.cloth_friction = .002*size, .03*size, 1
    ob.collision.use_culling = ob.collision.use_normal = True
    return ob


def _found(scene):
    return [(ob, m) for ob in scene.objects if ob.get("fabric") for m in ob.modifiers if m.type == "CLOTH"]


def settle(scene, first=None, last=None, check=None):
    """Work out all cloth for frames of a scene that are about to be drawn. Without frames, for the whole scene. Returns how many it took.
    Check is called before every frame and can stop the work."""
    found = _found(scene)
    if not found:
        return 0
    first, last = scene.frame_start if first is None else first, scene.frame_end if last is None else last
    turns = []                                                  # Cloths that touch the same thing take turns, or they would disturb each other.
    for ob, m in found:
        group = m.collision_settings.collection
        solid = {other.name for other in group.objects} if group else set()
        turn = next((t for t in turns if not t[0] & solid), None)
        if turn is None:
            turns.append(turn := (set(), []))
        turn[0].update(solid)
        turn[1].append((ob, m))

    def each(some, action):
        for ob, m in some:
            with bpy.context.temp_override(scene=scene, active_object=ob, object=ob, point_cache=m.point_cache):
                action()
    each(found, bpy.ops.ptcache.free_bake)
    for _, some in turns:
        rest(scene)
        for frame in (first-LEAD-1, first-LEAD):                # Or the body would seem to rush in from wherever it was before.
            scene.frame_set(frame)
        for ob, m in some:
            _show(m, True)
            m.point_cache.frame_start, m.point_cache.frame_end = first-LEAD, last+1
        for frame in range(first-LEAD, last+2):
            if check:
                check()
            scene.frame_set(frame)
        each(some, bpy.ops.ptcache.bake_from_cache)             # Otherwise the next small change to the scene throws it away.
    for ob, _ in found:
        for one in ob.modifiers:
            if one.type == "CLOTH" or one.name == "Outside the body":
                _show(one, True)
    return last+2-first+LEAD


def ready(scene, frames, frame, done):
    """Before drawing one of a few frames: work out the cloth for it and for the ones that follow closely.
    Returns the last frame that is ready and how many had to be worked out."""
    if frame <= done:
        return done, 0
    last = frame
    for f in sorted(frames):
        if last < f <= last+LEAD:
            last = f
    return last, settle(scene, frame, last)


def rest(scene):
    """Put the cloth back to how the skeleton carries it, which is quick to look at."""
    for ob, m in _found(scene):
        for one in ob.modifiers:
            if one == m or one.name == "Outside the body":
                _show(one, False)
