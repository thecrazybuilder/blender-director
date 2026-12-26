"""Plants for a set: grass and flowers that wave in the wind, bushes, full crowns and a forest in the distance.

Everything is made of a few small pieces that are repeated many times, so a whole meadow costs little memory and little time.
"""
from math import cos, pi, sin

import bpy
import numpy as np
from mathutils import Vector as V

import land

BREEZE = (.6, .25)                              # Direction and strength of the wind when none is given. 1 bends grass strongly.


def leaf_green(name, color, tips=None, patches=.5, gloss=.45, through=.45, petals=()):
    """A material for thin leaves that light shines through. Tips is the color of the ends, patches how much the color changes over the land."""
    material = land._nodes(bpy.data.materials.new(name))
    tree = material.node_tree
    new, link = tree.nodes.new, tree.links.new
    shader, out = tree.nodes["Principled BSDF"], next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
    tips = tips or tuple(min(1, 1.7*c+.02) for c in color)
    high, own, place, noise, one = new("ShaderNodeAttribute"), new("ShaderNodeAttribute"), new("ShaderNodeNewGeometry"), new("ShaderNodeTexNoise"), new("ShaderNodeObjectInfo")
    high.attribute_name, own.attribute_name = "Up", "Own"
    noise.inputs["Scale"].default_value, noise.inputs["Detail"].default_value = .45, 2
    link(place.outputs["Position"], noise.inputs["Vector"])

    def mix(kind, amount, a, b):
        node = new("ShaderNodeMix")
        node.data_type, node.blend_type = "RGBA", kind
        for socket, value in zip((node.inputs[0], node.inputs[6], node.inputs[7]), (amount, a, b)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, socket)
            else:
                socket.default_value = value if socket == node.inputs[0] else (*value, 1)
        return node.outputs[2]

    def math(kind, a, b, c=None):
        node = new("ShaderNodeMath")
        node.operation, node.use_clamp = kind, kind == "MULTIPLY_ADD"
        for socket, value in zip(node.inputs, (a, b, c)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, socket)
            elif value is not None:
                socket.default_value = value
        return node.outputs[0]
    shade = mix("MIX", high.outputs["Fac"], tuple(.45*c for c in color), color)
    shade = mix("MIX", math("MULTIPLY", math("POWER", high.outputs["Fac"], 2.), .8), shade, tips)
    warm = tuple(np.clip([1.9*color[0]+.02, 1.15*color[1], .8*color[2]], 0, 1))
    shade = mix("MIX", math("MULTIPLY_ADD", noise.outputs["Fac"], 2.4*patches, -.95*patches), shade, warm)
    vary = math("ADD", math("MULTIPLY", own.outputs["Fac"], .5), math("MULTIPLY", one.outputs["Random"], .5))
    dark = new("ShaderNodeHueSaturation")
    link(shade, dark.inputs["Color"])
    link(math("MULTIPLY_ADD", vary, .8, .6), dark.inputs["Value"])
    shade = dark.outputs["Color"]
    link(shade, shader.inputs["Base Color"])
    shader.inputs["Roughness"].default_value = gloss
    clear, both = new("ShaderNodeBsdfTranslucent"), new("ShaderNodeMixShader")
    link(mix("MULTIPLY", 1., shade, (1., 1.1, .55)) if not petals else shade, clear.inputs["Color"])
    both.inputs[0].default_value = through
    link(shader.outputs[0], both.inputs[1])
    link(clear.outputs[0], both.inputs[2])
    link(both.outputs[0], out.inputs["Surface"])
    return material


def _piece(name, points, faces, up, own, materials, index=None):
    """One small mesh that gets repeated. Up runs from 0 at the root to 1 at the tip, own is a number per leaf."""
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(np.asarray(points, float).tolist(), [], [tuple(int(i) for i in f) for f in faces])
    for key, values in (("Up", up), ("Own", own)):
        mesh.attributes.new(key, "FLOAT", "POINT").data.foreach_set("value", np.asarray(values, np.float32))
    for m in materials:
        mesh.materials.append(m)
    if index is not None:
        mesh.polygons.foreach_set("material_index", np.asarray(index, np.int32))
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
    mesh.update()
    return bpy.data.objects.new(name, mesh)


def _join(parts):
    """Several (points, faces, up, own, material number) as one."""
    points, faces, up, own, index, n = [], [], [], [], [], 0
    for p, f, u, o, m in parts:
        points.append(p)
        faces += [tuple(i+n for i in face) for face in f]
        up.append(u)
        own.append(o)
        index += [m]*len(f)
        n += len(p)
    return np.concatenate(points), faces, np.concatenate(up), np.concatenate(own), index


def _blade(root, way, tall, wide, lean, own, cut=5, material=0):
    """A blade of grass that bends over more and more toward its tip."""
    u = np.linspace(0, 1, cut)
    a = lean*u**1.4
    line = np.stack([np.cumsum(np.sin(a))/cut, np.cumsum(np.cos(a))/cut], 1)
    line = (line-line[0])*tall
    side = np.array([-way[1], way[0], 0])*wide/2
    thin = (1-u**2.2)[:, None]*.94+.06
    middle = np.array([*root, 0])+np.stack([line[:, 0]*way[0], line[:, 0]*way[1], line[:, 1]], 1)
    points = np.concatenate([middle-side*thin, middle+side*thin])
    return points, [(i, i+cut, i+cut+1, i+1) for i in range(cut-1)], np.tile(u, 2), np.full(2*cut, own), material


def _clump(name, chance, tall, wide, blades, radius, material):
    """A handful of blades, from which a meadow is made."""
    parts = []
    for _ in range(blades):
        r, a, b = radius*chance.random()**.5, *chance.uniform(0, 2*pi, 2)
        high = tall*chance.uniform(.45, 1.)*(1-.25*r/radius)
        parts.append(_blade((r*cos(a), r*sin(a)), (cos(b), sin(b)), high, wide*chance.uniform(.6, 1.2), chance.uniform(.25, 1.5), chance.random()))
    return _piece(name, *_join(parts)[:4], [material])


def _flower(name, chance, tall, size, stem, petals, heart):
    """One flower on a thin stalk."""
    lean, a = chance.uniform(.1, .5), chance.uniform(0, 2*pi)
    stalk = _blade((0, 0), (cos(a), sin(a)), tall, .004, lean, .4, 6)
    top = stalk[0][5]/2+stalk[0][11]/2
    parts, count = [stalk], int(chance.integers(5, 9))
    nod = V((cos(a)*lean, sin(a)*lean, 1)).to_track_quat("Z", "Y").to_matrix()
    for k in range(count):
        b = 2*pi*k/count
        ring = np.array([(.12, 0, 0), (.5, .26, .10), (.95, .16, .16), (1., 0, .15), (.95, -.16, .16), (.5, -.26, .10)])*size
        turned = np.array([(x*cos(b)-y*sin(b), x*sin(b)+y*cos(b), z) for x, y, z in ring])
        parts.append((top+turned @ np.array(nod).T, [(0, 1, 2, 3, 4, 5)], np.array([.2, .6, 1, 1, 1, .6]), np.full(6, chance.random()), 1))
    ball = np.array([(cos(b)*cos(e), sin(b)*cos(e), .8*sin(e)) for e in (0, .7, 1.4) for b in np.arange(8)*pi/4])*size*.24
    faces = [(8*i+k, 8*i+(k+1) % 8, 8*i+8+(k+1) % 8, 8*i+8+k) for i in range(2) for k in range(8)]
    parts.append((top+ball @ np.array(nod).T, faces, np.ones(24), np.full(24, .5), 2))
    points, faces, up, own, index = _join(parts)
    return _piece(name, points, faces, up, own, [stem, petals, heart], index)


def _spray(name, chance, size, leaves, leaf, material, needles=False):
    """A twig with leaves around it."""
    parts = []
    for k in range(leaves):
        u = (k+chance.random())/leaves
        if needles:
            a, out = chance.uniform(0, 2*pi), np.array([.55, 0, 0])
            way = np.array([.5, cos(a), .55*sin(a)-.1])
        else:
            a, out = chance.uniform(0, 2*pi), chance.normal(size=3)*.34*size
            way = np.array([.45, cos(a), .7*sin(a)-.25])
        way /= np.linalg.norm(way)
        base = np.array([u*size, 0, 0])+(0 if needles else out)
        long = leaf*chance.uniform(.7, 1.2)
        side = np.cross(way, chance.normal(size=3))
        side *= (.06 if needles else .36)*long/np.linalg.norm(side)
        fold = np.cross(way, side)*.22
        points = np.stack([base, base+way*long*.45+side+fold, base+way*long, base+way*long*.45-side+fold])
        parts.append((points, [(0, 1, 2), (0, 2, 3)], np.array([.3, .8, 1, .8]), np.full(4, chance.random()), 0))
    return _piece(name, *_join(parts)[:4], [material])


def _pieces(name, objects):
    """Keep the pieces out of the picture, in a collection of their own."""
    box = bpy.data.collections.new(name+" pieces")
    for k, ob in enumerate(objects):
        ob.name, ob["soft"] = f"{name} piece {k:02d}", True         # Feet and hands go through it.
        box.objects.link(ob)
    return box


def _wind(wind):
    way = V((1, 0, 0)) if not wind else V((wind[0], wind[1], 0))
    strength = 0. if not wind else way.length
    return (way.normalized() if way.length > 1e-6 else V((1, 0, 0))), strength


def scatter(scene, name, spots, turns, sizes, which, pieces, wind=None, wave=.35, swing=.42):
    """Repeat small pieces at many spots. The wind runs over them in waves."""
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(spots))
    mesh.vertices.foreach_set("co", np.asarray(spots, np.float32).ravel())
    sizes = np.asarray(sizes, np.float32)
    sizes = np.repeat(sizes[:, None], 3, 1) if sizes.ndim == 1 else sizes
    for key, kind, field, values in (("Turn", "FLOAT_VECTOR", "vector", turns), ("Size", "FLOAT_VECTOR", "vector", sizes), ("Which", "INT", "value", which)):
        mesh.attributes.new(key, kind, "POINT").data.foreach_set(field, np.asarray(values, np.int32 if kind == "INT" else np.float32).ravel())
    for m in dict.fromkeys(m for piece in pieces for m in piece.data.materials):
        mesh.materials.append(m)                        # So that land.air() and looks.apply() find them.
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    ob["soft"] = True
    tree = bpy.data.node_groups.new(name, "GeometryNodeTree")
    tree.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    new, link = tree.nodes.new, tree.links.new

    def read(key, kind):
        node = new("GeometryNodeInputNamedAttribute")
        node.data_type = kind
        node.inputs["Name"].default_value = key
        return node.outputs["Attribute"]

    def math(kind, a, b=None, vector=False, c=None):
        node = new("ShaderNodeVectorMath" if vector else "ShaderNodeMath")
        node.operation = kind
        for socket, value in zip(node.inputs, (a, b, c)):
            if isinstance(value, bpy.types.NodeSocket):
                link(value, socket)
            elif value is not None:
                socket.default_value = value
        return node.outputs[0]
    start, end, every, source = new("NodeGroupInput"), new("NodeGroupOutput"), new("GeometryNodeInstanceOnPoints"), new("GeometryNodeCollectionInfo")
    source.inputs["Collection"].default_value = _pieces(name, pieces)
    source.inputs["Separate Children"].default_value = source.inputs["Reset Children"].default_value = True
    every.inputs["Pick Instance"].default_value = True
    link(start.outputs[0], every.inputs["Points"])
    link(source.outputs[0], every.inputs["Instance"])
    link(read("Which", "INT"), every.inputs["Instance Index"])
    link(read("Turn", "FLOAT_VECTOR"), every.inputs["Rotation"])
    link(read("Size", "FLOAT_VECTOR"), every.inputs["Scale"])
    done = every.outputs[0]
    way, strength = _wind(wind)
    if strength:
        clock, place, gust, shiver, bend = new("GeometryNodeInputSceneTime"), new("GeometryNodeInputPosition"), new("ShaderNodeTexNoise"), new("ShaderNodeTexNoise"), new("GeometryNodeRotateInstances")
        seconds = clock.outputs["Seconds"]
        for node, scale, speed, change in ((gust, wave, 1.2+2.2*strength, .25), (shiver, 5*wave, .8, 1.6)):
            node.noise_dimensions = "4D"
            node.inputs["Scale"].default_value, node.inputs["Detail"].default_value = scale, 1.
            moved = new("ShaderNodeCombineXYZ")
            for i in (0, 1):
                link(math("MULTIPLY", seconds, -way[i]*speed), moved.inputs[i])
            link(math("ADD", place.outputs[0], moved.outputs[0], True), node.inputs["Vector"])
            link(math("MULTIPLY", seconds, change), node.inputs["W"])
        # A gust pushes everything one way. In between, the stalks spring back.
        push = math("ADD", math("MULTIPLY", math("SUBTRACT", gust.outputs[0], .30), 2.2), math("MULTIPLY", math("SUBTRACT", shiver.outputs[0], .5), .55))
        push = math("MULTIPLY", push, swing*min(1.6, strength))
        turned = new("ShaderNodeCombineXYZ")
        link(math("MULTIPLY", push, -way.y), turned.inputs[0])
        link(math("MULTIPLY", push, way.x), turned.inputs[1])
        link(done, bend.inputs["Instances"])
        link(turned.outputs[0], bend.inputs["Rotation"])
        link(place.outputs[0], bend.inputs["Pivot Point"])      # Around its own root.
        bend.inputs["Local Space"].default_value = False
        done = bend.outputs[0]
    link(done, end.inputs[0])
    ob.modifiers.new("Plants", "NODES").node_group = tree
    return ob


def _spread(ground, area, dense, near, chance, avoid, fall, steep, most, bare):
    """Spots on a ground, close together near the camera and further apart in the distance. Returns spots, how much wider each one is, and the slope."""
    x0, y0, x1, y1 = area
    near = np.array([p[:2] for p in near], float)
    spots, wides = [], []
    # Squares of land, each with its own density.
    side = max(.5, min(x1-x0, y1-y0, 4.)/4)
    nx, ny = max(1, round((x1-x0)/side)), max(1, round((y1-y0)/side))
    gx, gy = np.meshgrid(x0+(np.arange(nx)+.5)*(x1-x0)/nx, y0+(np.arange(ny)+.5)*(y1-y0)/ny)
    cells = np.stack([gx.ravel(), gy.ravel()], 1)
    away = np.min(np.linalg.norm(cells[:, None]-near[None], axis=2), 1)
    thin = 1/(1+(away/fall)**2)
    count = dense*thin*(x1-x0)*(y1-y0)/(nx*ny)
    if count.sum() > most:
        count *= most/count.sum()
    whole = chance.poisson(count)
    spots = np.repeat(cells, whole, 0)+chance.uniform(-.5, .5, (whole.sum(), 2))*[(x1-x0)/nx, (y1-y0)/ny]
    wides = np.repeat(np.minimum(4., thin**-.45), whole)
    keep = np.ones(len(spots), bool)
    for spot in avoid:
        if len(spot) == 3:
            keep &= np.hypot(spots[:, 0]-spot[0], spots[:, 1]-spot[1]) > spot[2]*chance.uniform(.85, 1.2, len(spots))
        else:
            a, b, c, d = spot
            keep &= ~((spots[:, 0] > a) & (spots[:, 0] < c) & (spots[:, 1] > b) & (spots[:, 1] < d))
    if bare:
        field = land.noise(np.stack([spots[:, 0]*.55, spots[:, 1]*.55, np.full(len(spots), 7.3)], 1))
        keep &= chance.random(len(spots)) < np.clip(1.5-1.5*bare+(3.4*field-.2)*min(1., 3*bare), 0, 1)
    spots, wides = spots[keep], wides[keep]
    if isinstance(ground, bpy.types.Object):
        tree, world = land._tree(ground), ground.matrix_world
        back, turn = world.inverted(), world.to_3x3()
        rows, ups, there = np.zeros((len(spots), 3)), np.zeros((len(spots), 3)), np.zeros(len(spots), bool)
        down = (back.to_3x3() @ V((0, 0, -1))).normalized()
        for i, (x, y) in enumerate(spots):
            hit, normal, _, _ = tree.ray_cast(back @ V((x, y, 1e4)), down)
            if hit is not None:
                up = (turn @ normal).normalized()
                up = up if up.z > 0 else -up
                rows[i], ups[i], there[i] = world @ hit, up, up.z > cos(steep*pi/180)
        return rows[there], wides[there], ups[there]
    return np.column_stack([spots, np.full(len(spots), float(ground))]), wides, np.tile((0., 0., 1.), (len(spots), 1))


def _near(scene, near, area):
    if near is not None:
        return [near] if np.isscalar(near[0]) else list(near)
    if scene.camera:
        frames, was, out = (scene.frame_start, (scene.frame_start+scene.frame_end)//2, scene.frame_end), scene.frame_current, []
        for f in frames:
            scene.frame_set(f)
            out.append(tuple(scene.camera.matrix_world.translation))
        scene.frame_set(was)
        return out
    return [((area[0]+area[2])/2, (area[1]+area[3])/2)]


def _area(area, ground):
    if area is None:
        if not isinstance(ground, bpy.types.Object):
            raise ValueError("Give area=(x from, y from, x to, y to)")
        corners = np.array([ground.matrix_world @ V(c) for c in ground.bound_box])
        return (*corners[:, :2].min(0), *corners[:, :2].max(0))
    if len(area) == 3:                                  # (x, y, radius)
        return area[0]-area[2], area[1]-area[2], area[0]+area[2], area[1]+area[2]
    return tuple(area)


def grass(scene, ground, area=None, tall=.22, dense=1., color=(.10, .20, .03), tips=None, flowers=0., petals=((.85, .80, .70), (.80, .55, .08), (.35, .20, .65)),
          wind=BREEZE, avoid=(), near=None, bare=.1, patches=.5, steep=42., wide=1., seed=1, name="Grass"):
    """A meadow on a ground object, or at a height. Make the ground and the camera first, because grass is thickest near the camera.

    area    (x from, y from, x to, y to) or (x, y, radius). Without it, all of the ground
    tall    meters. .05 is a lawn or moss, .22 a meadow and .7 high grass
    flowers how many per square meter, in the colors of petals
    wind    (x, y). Its length is the strength, from 0 to 1. None for no wind
    avoid   (x, y, radius) places or (x from, y from, x to, y to) strips without grass, such as a path or where small feet must be seen
    near    where the camera is, when it is made later
    bare    how much earth shows between the grass, from 0 to 1
    patches how much the color changes over the land, from 0 to 1"""
    chance, whole = np.random.default_rng(seed), _area(area, ground)
    near = _near(scene, near, whole)
    radius = .055+.16*tall
    amount = 120*dense*(.10/radius)**1.5
    spots, wides, ups = _spread(ground, whole, amount, near, chance, avoid, 4.5, steep, 90000, bare)
    if not len(spots):
        raise ValueError("There is no room for grass. Check area, avoid and how steep the ground is")
    green = leaf_green(name, color, tips, patches)
    blades = int(np.clip(30+60*tall, 26, 60))
    pieces = [_clump(name, chance, tall, wide*(.0035+.010*tall**.7), blades, radius, green) for _ in range(6)]
    field = land.noise(np.stack([spots[:, 0]*.8, spots[:, 1]*.8, np.full(len(spots), 2.1+seed)], 1))
    high = np.clip(1+.55*field, .55, 1.5)*chance.uniform(.8, 1.2, len(spots))
    turns = _turns(ups, chance, .6)
    out = [scatter(scene, name, spots-[0, 0, .01], turns, np.stack([wides, wides, high], 1), chance.integers(6, size=len(spots)), pieces, wind)]
    if flowers:
        spots, _, ups = _spread(ground, whole, flowers, near, chance, avoid, 14., steep, 12000, min(1., bare+.4))
        heart, kinds = leaf_green(name+" heart", (.50, .30, .03), patches=0, petals=(1,)), []
        for color in petals:
            shine = leaf_green(name+" petals", tuple(.75*c for c in color), color, 0, .6, .4, (1,))
            kinds += [_flower(name, chance, tall*chance.uniform(1.0, 1.35), .016+.028*tall**.5, green, shine, heart) for _ in range(2)]
        # Flowers of one kind stand together.
        kind = (land.noise(np.stack([spots[:, 0]*.5, spots[:, 1]*.5, np.full(len(spots), 11.+seed)], 1))*1.6+.5+chance.normal(size=len(spots))*.18)*len(petals)
        which = 2*np.clip(kind, 0, len(petals)-1).astype(int)+chance.integers(2, size=len(spots))
        out.append(scatter(scene, name+" flowers", spots, _turns(ups, chance, .3), chance.uniform(.8, 1.25, len(spots)), which, kinds, wind))
    return out


def _turns(ups, chance, lean):
    """Angles that turn each piece at random and lean it with the slope."""
    out = np.zeros((len(ups), 3))
    spin = chance.uniform(0, 2*pi, len(ups))
    tilt = np.array(ups)[:, :2]*lean+chance.normal(size=(len(ups), 2))*.05
    # First around its own axis, then over by a small angle in the world.
    for i, ((x, y), a) in enumerate(zip(tilt, spin)):
        out[i] = (V((0, 0, 1)).rotation_difference(V((x, y, 1))).to_matrix() @ _spin(a)).to_euler()
    return out


def _spin(a):
    from mathutils import Matrix
    return Matrix.Rotation(a, 3, "Z")


def crown(scene, spots, ways, size=.5, leaf=.075, color=(.055, .12, .02), leaves=46, wind=BREEZE, needles=False, seed=1, name="Leaves", material=None, amount=None):
    """Leaves on twigs at the given spots. Ways are the directions the twigs grow in."""
    chance = np.random.default_rng(seed)
    material = material or leaf_green(name, color, patches=.25, through=.4)
    pieces = [_spray(name, chance, size, leaves, leaf, material, needles) for _ in range(5)]
    turns = np.array([V(w).to_track_quat("X", "Z").to_euler() for w in ways])
    turns[:, 0] += chance.uniform(-.6, .6, len(turns))
    return scatter(scene, name, spots, turns, chance.uniform(.7, 1.25, len(spots)) if amount is None else amount, chance.integers(5, size=len(spots)), pieces, wind, wave=.25, swing=.10)


def _ball(chance, count, squash=.8):
    """Spots all over the outside of a lumpy ball, with a few inside, and the ways that lead out."""
    ways = chance.normal(size=(count, 3))
    ways /= np.linalg.norm(ways, axis=1, keepdims=True)
    lumps = 1+.55*land.noise(ways*1.6+chance.uniform(0, 50))+.25*land.noise(ways*4+chance.uniform(0, 50))
    return ways*(lumps*(1-.45*chance.random(count)**2.2))[:, None]*[1, 1, squash], ways


def bush(scene, at=(0, 0, 0), size=1., leaf=.05, color=(.05, .11, .02), dense=1., wind=BREEZE, seed=1, name="Bush"):
    """A round bush. Size is its height in meters."""
    chance = np.random.default_rng(seed)
    spots, ways = _ball(chance, int(420*dense), .75)
    spots = spots*.5*size+[0, 0, .42*size]
    keep = spots[:, 2] > .02*size
    return crown(scene, spots[keep]+np.array(at), ways[keep]+[0, 0, .3], .22*size, leaf, color, 40, wind, seed=seed, name=name)


def _round_tree(chance, height, kind):
    """The parts of a tree for the distance: the trunk as (line, radius), the spots and ways of its twigs, and a dark core as rings of points.
    Nobody sees through the core, which makes a crown look full and draws faster."""
    if kind == "fir":
        spots, ways = [], []
        rows = int(16+chance.integers(6))
        for k in range(rows):
            h = .12+.86*(k/rows)**.92
            r, a0 = height*.24*(1-h)**.8*chance.uniform(.8, 1.15), chance.uniform(0, 2*pi)
            for a in a0+np.arange(0, 2*pi, .62+.5*h):
                for u in np.arange(.15, 1.01, max(.09, .4/max(r, .4))):
                    spots.append((cos(a)*r*u, sin(a)*r*u, height*h-.28*r*u**1.5))
                    ways.append((cos(a), sin(a), -.35))
        spots.append((0, 0, height*.97))
        ways.append((0, 0, 1))
        rings, around = np.array([(.10, .02), (.13, .150), (.45, .100), (.75, .045), (.97, .002)])*height, np.arange(10)*pi/5
        core = np.array([(r*cos(a), r*sin(a), z) for z, r in rings for a in around])
        return [((0, 0, -.2), (0, 0, height*.95), .020*height, .002*height)], np.array(spots), np.array(ways), [core.reshape(5, 10, 3)]
    trunk = [((0, 0, -.2), (0, 0, height*.55), .032*height, .018*height)]
    spots, ways, cores = [], [], []
    ring = np.array([(cos(a)*cos(e), sin(a)*cos(e), sin(e)) for e in np.linspace(-1.5, 1.5, 6) for a in np.arange(12)*pi/6])
    for k in range(int(5+chance.integers(4))):
        a, h, r = 2.4*k+chance.uniform(-.5, .5), chance.uniform(.45, .84), height*chance.uniform(.14, .22)
        middle = np.array([cos(a)*height*.17*(1.4-h), sin(a)*height*.17*(1.4-h), height*h])
        p, w = _ball(chance, 105, .78)
        cores.append((ring*r*[.80, .80, .62]*(1+.12*land.noise(ring*2+k)[:, None])+middle).reshape(6, 12, 3))
        spots.append(p*r+middle)
        ways.append(w+[0, 0, .15])
        trunk.append(((0, 0, height*(.30+.2*chance.random())), tuple(middle), .014*height, .004*height))
    return trunk, np.concatenate(spots), np.concatenate(ways), cores


def forest(scene, count=60, area=None, ground=0., height=(7, 12), kind="round", color=None, clear=(), wind=(.4, .15), seed=1, name="Forest"):
    """Trees for the middle and the far distance, much quicker than land.tree() and without roots or bark. Put land.tree() in front of them.

    area    (x from, y from, x to, y to), or ("ring", x, y, from radius, to radius) for a forest all around
    kind    round, fir or mixed
    clear   (x, y, radius) places without trees"""
    if kind not in ("round", "fir", "mixed"):
        raise ValueError("Choose round, fir or mixed")
    chance = np.random.default_rng(seed)
    kinds = [kind if kind != "mixed" else ("round", "fir")[k % 2] for k in range(6)]
    shapes = [_round_tree(chance, 1., k) if k == "round" else _round_tree(chance, 9., k) for k in kinds]
    shapes = [(t, s, w, c) if k == "round" else ([(tuple(np.array(a)/9), tuple(np.array(b)/9), r/9, q/9) for a, b, r, q in t], s/9, w, [p/9 for p in c])
              for k, (t, s, w, c) in zip(kinds, shapes)]
    spots, tries = [], 0
    while len(spots) < count and tries < 60*count:
        tries += 1
        if area is None or area[0] == "ring":
            x, y, near, far = area[1:] if area else (0, 0, 25, 60)
            r, a = (near**2+(far**2-near**2)*chance.random())**.5, chance.uniform(0, 2*pi)
            p = np.array([x+r*cos(a), y+r*sin(a)])
        else:
            p = chance.uniform(area[:2], area[2:])
        gap = .22*sum(height)/2*(1 if tries < 30*count else .4)
        if any(np.hypot(*(p-q[:2])) < gap for q in spots) or any(np.hypot(p[0]-c[0], p[1]-c[1]) < c[2] for c in clear):
            continue
        z = land.height(ground, *p)
        if z is not None:
            spots.append((*p, z))
    if not spots:
        raise ValueError("There is no room for trees. Check area, clear and the ground")
    bark = land.stone(name+" bark", (.09, .06, .04), bump=0., roughness=.9)
    trunks, dark, twigs = [], [], {"round": [], "fir": []}
    for p in spots:
        k = int(chance.integers(6))
        long, a, wide = chance.uniform(*height), chance.uniform(0, 2*pi), chance.uniform(.85, 1.2)
        turn = np.array([[cos(a), -sin(a), 0], [sin(a), cos(a), 0], [0, 0, 1]]) @ np.diag([wide, wide, 1.])
        trunk, places, ways, cores = shapes[k]
        dark += [(q*long @ turn.T+p, np.zeros(q.shape[:2])) for q in cores]
        for a, b, r, q in trunk:
            line = np.linspace(np.array(a), np.array(b), 5)*long @ turn.T+p
            trunks.append(land._tube(line, np.linspace(r, q, 5)*long, 8))
        twigs[kinds[k]].append((places*long @ turn.T+p, ways @ turn.T, np.full(len(places), long)))
    out = [land._joined(scene, name, trunks, bark)]
    tones = {"round": color or (.045, .10, .018), "fir": color or (.018, .055, .022)}
    shade = tuple(.30*c for c in tones[kinds[0]])
    out.append(land._joined(scene, name+" shade", dark, land.stone(name+" shade", shade, bump=0., roughness=1.)))
    for k, rows in twigs.items():
        if rows:
            places, ways, longs = (np.concatenate(x) for x in zip(*rows))
            middle = sum(height)/2
            out.append(crown(scene, places, ways, (.115 if k == "round" else .085)*middle, (.024 if k == "round" else .028)*middle, tones[k], 40 if k == "round" else 60, wind, k == "fir", seed+7,
                             f"{name} {'leaves' if k == 'round' else 'needles'}", amount=longs/middle*chance.uniform(.8, 1.2, len(longs))))
    return out
