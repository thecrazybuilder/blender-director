"""Natural places in Blender: broken rock, cliffs, caves, ground, mountains, trees with roots, air and distance, falling stones.

Everything is real geometry with its shading saved on the points, so it renders fast in both engines and holds up in close shots.
Sizes are in meters. The same seed always gives the same shape.
"""
from math import ceil, cos, hypot, pi, radians, sin

import bmesh
import bpy
import numpy as np
from mathutils import Quaternion, Vector as V
from mathutils.bvhtree import BVHTree

MOST = 1_500_000                                        # Points of one object


# Noise

_ORDER = np.random.default_rng(11).permutation(256)
_ORDER = np.concatenate([_ORDER]*3)
_WAYS = np.random.default_rng(12).normal(size=(256, 3))
_WAYS /= np.linalg.norm(_WAYS, axis=1, keepdims=True)
_CHANCE = np.random.default_rng(13).random((4096, 8))


def _hash(i, size=256):
    i = i & 255
    h = _ORDER[_ORDER[_ORDER[i[..., 0]]+i[..., 1]]+i[..., 2]]
    return h if size == 256 else (h*16+_ORDER[h+i[..., 0]] % 16) % size


def noise(p):
    """Smooth random hills between about -1 and 1 for points of shape (..., 3)."""
    p = np.asarray(p, float)
    i = np.floor(p).astype(np.int64)
    f = p-i
    u = f*f*f*(f*(f*6-15)+10)
    out = 0.
    for corner in np.ndindex(2, 2, 2):
        weight = np.prod(np.where(corner, u, 1-u), -1)
        out = out+weight*(_WAYS[_hash(i+corner)]*(f-corner)).sum(-1)
    return out*1.6


def rough(p, octaves=5, gain=.5, ridges=False):
    """Noise with ever finer detail. With ridges it forms crests like eroded mountains."""
    p, out, size, total = np.asarray(p, float), 0., 1., 0.
    for k in range(octaves):
        n = noise(p+17.31*k)
        out, total = out+size*(1-2*np.abs(n) if ridges else n), total+size
        p, size = p*2.03, size*gain
    return out/total


def broken(p, seed=0, detail=0.):
    """Angular blocks, 1 unit wide. Returns how far each block sticks out (-1 to 1), how deep the cracks are (0 to 1) and a shade per block.
    Detail is the distance between the points, which decides how sharp a step can be."""
    p = np.asarray(p, float)+seed*7.13
    p = p+.18*np.stack([noise(p*1.3+k*31.7) for k in range(3)], -1)
    base = np.floor(p).astype(np.int64)
    far, high, shade = (np.empty((27, *p.shape[:-1]), np.float32) for _ in range(3))
    for k, near in enumerate(np.ndindex(3, 3, 3)):
        cell = base+near-1
        h = _hash(cell, 4096)
        to, chance = p-cell-_CHANCE[h, :3], _CHANCE[h]
        far[k] = np.sqrt((to*to).sum(-1))
        high[k] = (chance[..., 6]*2-1)*.55+(to*(chance[..., 3:6]*2-1)).sum(-1)*.9
        shade[k] = chance[..., 7]
    second = np.partition(far, 1, 0)[:2]
    far -= second[0]
    share = 1-_ease(far/max(.13, min(4*detail, .6)))    # Blocks meet halfway, so the step between them is a steep slope.
    total = share.sum(0)
    return (share*high).sum(0)/total, 1-_ease((second[1]-second[0])/max(.09, min(2.5*detail, .4))), (share*shade).sum(0)/total


def _ease(t):
    t = np.clip(t, 0, 1)
    return t*t*(3-2*t)


# Meshes and materials

def _mesh(scene, name, points, faces, material, shade=None, smooth=True):
    """An object with its shading on the points: red is how open a spot is, green varies from block to block."""
    points = np.asarray(points, float).reshape(-1, 3)
    faces = np.asarray(faces)
    mesh = bpy.data.meshes.new(name)
    n = faces.shape[1]
    mesh.vertices.add(len(points))
    mesh.vertices.foreach_set("co", points.astype(np.float32).ravel())
    mesh.loops.add(faces.size)
    mesh.loops.foreach_set("vertex_index", faces.astype(np.int32).ravel())
    mesh.polygons.add(len(faces))
    mesh.polygons.foreach_set("loop_start", np.arange(0, faces.size, n, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.full(len(faces), smooth))
    mesh.update(calc_edges=True)
    mesh.validate()
    colors = np.ones((len(points), 4), np.float32)
    colors[:, 1] = .5
    for k, values in enumerate(shade or ()):
        colors[:, k] = np.asarray(values).ravel()
    mesh.color_attributes.new("Shade", "FLOAT_COLOR", "POINT").data.foreach_set("color", colors.ravel())
    mesh.materials.append(material)
    ob = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(ob)
    return ob


def _counts(name, detail, *sizes):
    """How many points each side of a surface needs."""
    out = [max(8, ceil(size/detail)) for size in sizes]
    if np.prod(out, dtype=float) > MOST:
        raise ValueError(f"{name} would have {np.prod(out, dtype=float):,.0f} points. Make it smaller or give a larger detail, the distance between points in meters")
    return out


def _grid(rows, columns, closed=False):
    i, j = np.meshgrid(np.arange(rows-1), np.arange(columns if closed else columns-1), indexing="ij")
    k = (j+1) % columns
    return np.stack([i*columns+j, i*columns+k, (i+1)*columns+k, (i+1)*columns+j], -1).reshape(-1, 4)


def _facing(points):
    """Normals of a grid of points."""
    out = np.cross(np.gradient(points, axis=1), np.gradient(points, axis=0))
    return out/np.maximum(np.linalg.norm(out, axis=-1, keepdims=True), 1e-9)


def _nodes(data):
    if not data.node_tree:
        data.use_nodes = True
    return data


def stone(name="Stone", color=(.20, .17, .14), dark=.25, top=None, grain=1., bump=.5, roughness=.88, scan=None, size=None, tint=(1, 1, 1)):
    """A material for everything here. Color is linear, dark is how black cracks are, and top is a second color for what faces up,
    such as dust, moss, sand or snow. A larger grain means finer detail. Scan is the id of a saved Poly Haven surface to use instead of a
    color, with tint to shift it and size for the width of one repeat in meters. It is the most realistic choice for close shots."""
    mat = _nodes(bpy.data.materials.new(name))
    tree = mat.node_tree
    new, link = tree.nodes.new, tree.links.new
    shader = tree.nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value, shader.inputs["Specular IOR Level"].default_value = roughness, .3
    place, shade, parts, fine = (new("ShaderNode"+kind) for kind in ("TexCoord", "Attribute", "SeparateColor", "TexNoise"))
    shade.attribute_name = "Shade"
    link(shade.outputs["Color"], parts.inputs[0])
    fine.inputs["Scale"].default_value, fine.inputs["Detail"].default_value, fine.inputs["Roughness"].default_value = 2.5*grain, 8, .66
    link(place.outputs["Object"], fine.inputs["Vector"])

    def mix(kind, a, b, factor=None):
        node = new("ShaderNodeMix")
        node.data_type, node.blend_type = "RGBA", kind
        node.inputs[0].default_value = 1
        for socket, value in ((0, factor), (6, a), (7, b)):
            if hasattr(value, "links"):
                link(value, node.inputs[socket])
            elif value is not None:
                node.inputs[socket].default_value = value
        return node.outputs[2]

    def span(source, low, high, start=0., end=1.):
        node = new("ShaderNodeMapRange")
        for k, value in enumerate((low, high, start, end), 1):
            node.inputs[k].default_value = value
        link(source, node.inputs[0])
        return node.outputs[0]
    raised = fine.outputs[0]
    if scan:
        import polyhaven
        folder, details = polyhaven._place(scan, "texture")
        wide, spread = size or (details["size_m"] or [2])[0], new("ShaderNodeVectorMath")
        spread.operation, spread.inputs[3].default_value = "SCALE", 1/wide
        link(place.outputs["Object"], spread.inputs[0])
        files = {file.partition(".")[0]: folder/file for file in details["files"]}
        looks = {}
        for role in ("color", "roughness", "height"):
            if role in files:                           # Seen from the side each face points to, so no seams or stretching.
                picture = new("ShaderNodeTexImage")
                picture.image = bpy.data.images.load(str(files[role]), check_existing=True)
                picture.projection, picture.projection_blend = "BOX", .3
                if role != "color":
                    picture.image.colorspace_settings.name = "Non-Color"
                link(spread.outputs[0], picture.inputs[0])
                looks[role] = picture.outputs[0]
        base = mix("MULTIPLY", looks["color"], (*tint, 1))
        base = mix("MULTIPLY", base, span(parts.outputs[1], 0, 1, .85, 1.15))
        raised = looks.get("height") or looks["color"]
        if "roughness" in looks:
            link(looks["roughness"], shader.inputs["Roughness"])
    else:
        base = mix("MULTIPLY", (*color, 1), span(raised, .3, .7, .45, 1.55))
        base = mix("MULTIPLY", base, span(parts.outputs[1], 0, 1, .7, 1.3))
    if top:
        normal, up = new("ShaderNodeNewGeometry"), new("ShaderNodeSeparateXYZ")
        link(normal.outputs["Normal"], up.inputs[0])
        lies, both = span(up.outputs[2], .45, .85), new("ShaderNodeMath")
        both.operation = "MULTIPLY"
        link(lies, both.inputs[0])
        link(span(fine.outputs[0], .38, .55), both.inputs[1])
        base = mix("MIX", base, (*top, 1), both.outputs[0])
    link(mix("MULTIPLY", base, span(parts.outputs[0], 0, 1, dark, 1)), shader.inputs["Base Color"])
    relief = new("ShaderNodeBump")
    relief.inputs["Strength"].default_value, relief.inputs["Distance"].default_value = bump, .04/grain
    link(raised, relief.inputs["Height"])
    link(relief.outputs[0], shader.inputs["Normal"])
    return mat


def _material(scene, given, name, **settings):
    if given:
        return given
    key = "Land "+name                                  # One for all rocks of a scene.
    for ob in scene.objects:
        for slot in ob.material_slots:
            if slot.material and slot.material.name.startswith(key):
                return slot.material
    return stone(key, **settings)


# Rock

def _boulder(size, seed, worn, level):
    ball = bmesh.new()
    bmesh.ops.create_icosphere(ball, subdivisions=level, radius=1)
    out = np.array([v.co for v in ball.verts])
    faces = np.array([[v.index for v in f.verts] for f in ball.faces])
    ball.free()
    chance = np.random.default_rng(seed)
    sides = chance.normal(size=(9 if worn < .5 else 14, 3))
    sides /= np.linalg.norm(sides, axis=1, keepdims=True)
    reach = chance.uniform(.52, .82, len(sides))
    # The nearest of some random planes cuts the stone. Worn edges round off.
    cuts = reach/np.maximum(out @ sides.T, .02)
    sharp = 26*(1-worn)+3
    far = (np.minimum(cuts, 6)**-sharp).sum(1)**(-1/sharp)
    far = np.minimum(far, 1.15)
    lumps = rough(out*1.2+seed*3.7, 3)*.10
    chips, cracks, tint = broken(out*far[:, None]*2.4, seed)
    points = out*(far*(1+lumps+.055*(1-worn)*chips-.05*(1-worn)*cracks)+.035*rough(out*5+seed, 4, .6))[:, None]
    points = (points-(points.max(0)+points.min(0))/2)*np.array(size)/np.ptp(points, 0)
    return points, faces, (1-.8*cracks*(1-.6*worn), .3+.4*tint)


def rock(scene, at=(0, 0, 0), size=(1.2, 1., .8), seed=1, worn=0., turn=0., sunk=.12, material=None, level=5, name="Rock"):
    """One stone standing on a point. Worn 0 is freshly broken with sharp edges, 1 is a round river stone. Sunk is the part below the ground.
    Level is the detail: 6 for a hero stone close to the camera, 5 as a rule, 4 for small ones."""
    size = (size,)*3 if np.isscalar(size) else size
    points, faces, shade = _boulder(size, seed, worn, level)
    ob = _mesh(scene, name, points, faces, _material(scene, material, "rock"), shade)
    ob.location, ob.rotation_euler = V(at)+V((0, 0, size[2]*(.5-sunk))), (0, 0, radians(turn))
    return ob


def rocks(scene, count, area, size=(.1, .6), ground=0., seed=1, worn=0., avoid=(), material=None, flat=.7, under=1e4, name="Stone"):
    """Many stones on the ground, most of them small. Area is (x0, y0, x1, y1). Ground is a height or an object to lie on.
    Avoid holds (x, y, radius) to keep clear, for example where people walk. In a cave, under is a height below the roof.
    Returns the objects."""
    chance = np.random.default_rng(seed)
    material = _material(scene, material, "rock")
    shapes = []
    for k in range(min(7, count)):
        points, faces, shade = _boulder((1, chance.uniform(.7, 1), chance.uniform(.8, 1.1)*flat), seed*50+k, worn, 4)
        first = _mesh(scene, name, points, faces, material, shade)
        shapes.append(first.data)
        bpy.data.objects.remove(first)
    out, tries = [], 0
    while len(out) < count and tries < 30*count:
        tries += 1
        x, y = chance.uniform(area[0], area[2]), chance.uniform(area[1], area[3])
        wide = size[0]*(size[1]/size[0])**(chance.random()**2.2)
        if any(hypot(x-a, y-b) < r+wide/2 for a, b, r in avoid):
            continue
        z = height(ground, x, y, under)
        if z is None:
            continue
        ob = bpy.data.objects.new(name, shapes[int(chance.integers(len(shapes)))])
        ob.scale = (wide,)*3
        ob.location = x, y, z+wide*flat*chance.uniform(.15, .38)
        ob.rotation_euler = chance.uniform(-.35, .35), chance.uniform(-.35, .35), chance.uniform(0, 2*pi)
        scene.collection.objects.link(ob)
        out.append(ob)
    return out


def _roughen(points, seed, block, strength, detail, keep=None, layers=0.):
    """Push a grid of points in and out as broken rock with blocks of several sizes."""
    facing = _facing(points)
    big, crack, tint = broken(points/block, seed, detail/block)
    mid, crack2, tint2 = broken(points/block*3.1, seed+5, detail/block*3.1)
    fine, crack3, _ = broken(points/block*9.3, seed+9, detail/block*9.3)
    small = rough(points/block*11, 3, .55)
    out = block*strength*(.24*big-.07*crack+.10*mid-.03*crack2+.028*fine-.006*crack3+.012*small+.16*rough(points/block*.45+seed, 2))
    if layers:                                          # Beds of harder and softer stone.
        z = (points[..., 2]+.35*block*rough(points/block*.5+seed, 2))/(block*.55)
        bed = np.floor(z).astype(int)
        step = _ease((z-bed)/.18)
        hard = np.random.default_rng(seed+77).random(4096)
        out = out+block*strength*layers*(.42*((1-step)*hard[(bed-1) % 4096]+step*hard[bed % 4096]-.5)-.10*(1-np.abs(2*step-1)))
    if keep is not None:
        out = out*keep
    open_ = np.clip(1-.7*crack-.4*crack2-.2*crack3, 0, 1)*np.clip(.86+.5*big, .55, 1)
    return points+facing*out[..., None], (open_, .5*tint+.3*tint2+.1)


def _along(line, count):
    """Points at even distances on a smooth curve through some points."""
    line = np.asarray(line, float)
    if len(line) < 2:
        raise ValueError("Give two or more points")
    q = np.vstack([2*line[0]-line[1], line, 2*line[-1]-line[-2]])
    t = np.linspace(0, len(line)-1, 40*len(line))
    i = np.clip(t.astype(int), 0, len(line)-2)
    u = (t-i)[:, None]
    a, b, c, d = q[i], q[i+1], q[i+2], q[i+3]
    p = .5*(2*b+(c-a)*u+(2*a-5*b+4*c-d)*u**2+(3*b-a-3*c+d)*u**3)
    gone = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(p[:, :3], axis=0), axis=1))])
    even = np.linspace(0, gone[-1], count)
    return np.stack([np.interp(even, gone, p[:, k]) for k in range(p.shape[1])], 1), gone[-1]


def cliff(scene, edge, drop=8., depth=6., overhang=.15, block=1.4, strength=1., seed=1, layers=.35, level_top=.25, material=None, detail=None, name="Cliff"):
    """A rock face below an edge, with the ground above it. Edge is a line of (x, y) or (x, y, z) points along the brink, from left to right
    for someone who looks at the face. Use it for a ledge, a canyon side or a quarry wall. Overhang is how far the face runs back
    under the edge, as a part of its height. Block is the usual size of the broken pieces, and layers from 0 to 1 is how much the stone
    lies in beds. The top keeps level_top of the roughness."""
    edge = np.array([(*p, 0)[:3] for p in edge], float)
    _, length = _along(edge, 10)
    detail = detail or max(.02, (length+drop+depth)/900)
    along, down = _counts(name, detail, length, drop+depth)
    brink, _ = _along(edge, along)
    ahead = np.gradient(brink, axis=0)
    out = np.stack([ahead[:, 1], -ahead[:, 0], np.zeros(len(ahead))], 1)       # Toward the viewer.
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    rounding = min(.35*block, .2*drop, .3*depth)
    s = np.linspace(-depth, drop, down)
    down = np.where(s > 0, -s, 0.)
    forth = np.where(s < 0, s, -overhang*np.clip(s, 0, None)*_ease(s/drop*2))
    # Round the brink off.
    near = np.clip(1-np.abs(s)/rounding, 0, 1)**2*rounding*.3
    points = brink[None]+out[None]*(forth-near)[:, None, None]+np.array([0, 0, 1.])*(down-near)[:, None, None]
    keep = level_top+(1-level_top)*_ease((s+rounding)/(2*rounding))
    points, shade = _roughen(points, seed, block, strength, detail, keep[:, None], layers)
    return _mesh(scene, name, points, _grid(*points.shape[:2])[:, ::-1], _material(scene, material, "rock"), shade)


def cave(scene, path, radius=3., floor=.35, block=1.6, strength=1., seed=1, start=0., end=360., material=None, detail=None, name="Cave"):
    """Rock walls around a path of (x, y, z) or (x, y, z, radius) points, seen from inside. Floor flattens the ground, 0 to 1.
    Start and end cut a piece out of the ring in degrees, counted from the ground over +side to the roof: 200 to 160 leaves a gap in the roof
    for light. The ends stay open. Close one with a cliff or rocks, or let daylight in."""
    rows = np.array([(*p, radius)[:4] for p in path], float)
    _, length = _along(rows, 10)
    round_ = 2*pi*rows[:, 3].mean()
    detail = detail or max(.03, (length+round_)/800)
    span = (end-start) % 360 or 360
    along, ring = _counts(name, detail, length, round_*span/360)
    line, _ = _along(rows, along)
    middle, wide = line[:, :3], line[:, 3]
    ahead = np.gradient(middle, axis=0)
    ahead /= np.linalg.norm(ahead, axis=1, keepdims=True)
    side = np.cross(ahead, [0, 0, 1.])
    side /= np.maximum(np.linalg.norm(side, axis=1, keepdims=True), 1e-6)
    up = np.cross(side, ahead)
    around = np.radians(start+np.linspace(0, span, ring))
    low = -np.cos(around)
    low = np.where(low < 0, low*(1-.55*floor*_ease(-low*1.6)), low)
    points = middle[:, None]+wide[:, None, None]*(np.sin(around)[None, :, None]*side[:, None]+low[None, :, None]*up[:, None])
    points = points+wide[:, None, None]*.35*np.stack([noise(points/radius*.7+seed+k*9.1) for k in range(3)], -1)
    keep = 1-.65*floor*_ease((np.cos(around)-.45)*3)
    points, shade = _roughen(points[:, ::-1], seed, block, strength, detail, keep[::-1][None])
    return _mesh(scene, name, points, _grid(*points.shape[:2])[:, ::-1], _material(scene, material, "rock"), shade)


# Ground

def ground(scene, size=(40, 40), center=(0, 0, 0), hills=.4, wide=9., stones=.15, block=.9, seed=1, flat=(), material=None, detail=None, shape=None, name="Ground"):
    """Uneven land. Hills is the height of rises that are about wide meters across. Stones from 0 to 1 breaks the surface into rock.
    Flat holds (x, y, radius) places to keep level, such as where people stand. Shape(x, y) adds your own height, for a slope or a river bed."""
    size = (size, size) if np.isscalar(size) else size
    detail = detail or max(.02, (size[0]+size[1])/1100)
    x, y = (np.linspace(-.5, .5, n)*long+middle for n, long, middle in zip(_counts(name, detail, *size), size, center))
    x, y = np.meshgrid(x, y)
    points = np.stack([x, y, np.zeros_like(x)], -1)
    z = hills*(rough(points/wide+seed*5.3, 4, .45)*.9)
    crack, tint = np.zeros_like(x), .5+.4*rough(points*.8+seed, 3)
    if stones:
        sticks, crack, tint = broken(points/block, seed, detail/block)
        few = _ease(.5+1.6*rough(points/wide*1.7+seed*2.9, 2)+(stones-.5))
        z = z+block*few*(.16*sticks-.07*crack)+.02*block*rough(points/block*6, 3)
        crack = crack*few
    for a, b, r in flat:
        away = _ease((np.hypot(x-a, y-b)-r)/max(.5*r, .3))
        z = z*away
    if shape:
        z = z+np.vectorize(shape, otypes=[float])(x, y)
    points[..., 2] = center[2]+z
    return _mesh(scene, name, points, _grid(*points.shape[:2]), _material(scene, material, "ground", color=(.17, .13, .09)), (1-.75*crack, np.clip(tint, 0, 1)))


def height(thing, x, y, top=1e4):
    """The height of the ground at a place. Thing is a number, or an object from here or anywhere else. None where there is nothing."""
    if not isinstance(thing, bpy.types.Object):
        return float(thing)
    tree = _tree(thing)
    back = thing.matrix_world.inverted()
    start, end = back @ V((x, y, top)), back @ V((x, y, -top))
    hit = tree.ray_cast(start, end-start)
    return None if hit[0] is None else (thing.matrix_world @ hit[0]).z


_TREES = {}


def _tree(ob):
    key, spots = ob.data.session_uid, ob.data.vertices
    state = len(spots), *(round(x, 6) for k in range(7) for x in spots[k*(len(spots)-1)//6].co)      # Notices a mesh that was changed.
    if key not in _TREES or _TREES[key][0] != state:
        bpy.context.view_layer.update()
        points = np.empty(len(ob.data.vertices)*3, np.float32)
        ob.data.vertices.foreach_get("co", points)
        _TREES[key] = state, BVHTree.FromPolygons(points.reshape(-1, 3).tolist(), [tuple(f.vertices) for f in ob.data.polygons])
    return _TREES[key][1]


def mountains(scene, center=(0, 200, -10), width=400., height=70., depth=120., sharp=.6, wide=90., seed=1, material=None, detail=None, name="Mountains"):
    """A mountain range far away. Center is the foot of its middle, width runs along X. Sharp 0 is hills and 1 is needles of rock.
    Put two or three behind each other with other seeds and let air() fade them."""
    detail = detail or (width+depth)/1100
    across, back = _counts(name, detail, width, depth)
    x, y = np.meshgrid(np.linspace(-.5, .5, across)*width, np.linspace(-.5, .5, back)*depth)
    p = np.stack([x, y, np.full_like(x, seed*13.7)], -1)/wide
    p = p+.35*np.stack([rough(p*1.4+k*21.3, 3) for k in range(3)], -1)
    crest = np.clip(.5+.5*rough(p, 7, .52, True), 0, 1)
    peaks = np.clip(.62+.8*noise(p*.8+4.4), .08, 1.2)
    tall = crest**(1.2+2.4*sharp)*peaks
    end = _ease((.5-np.abs(y)/depth)*3.2)*_ease((.5-np.abs(x)/width)*10)
    z = height*tall*end*1.35
    points = np.stack([center[0]+x, center[1]+y, center[2]+z], -1)
    gully = np.clip(.45+.9*crest, .4, 1)
    return _mesh(scene, name, points, _grid(*points.shape[:2]), _material(scene, material, "mountain", color=(.16, .13, .11), grain=.04, bump=1.), (gully, .5+.4*noise(p*3)))


# Trees

def _tube(line, thick, around=12, bark=0., seed=0, lobes=None):
    """Points and faces of a tube with a radius at each point of a line."""
    line, thick = np.asarray(line, float), np.asarray(thick, float)
    ahead = np.gradient(line, axis=0)
    ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
    side = np.cross(ahead[0], (0, 0, 1.) if abs(ahead[0][2]) < .9 else (1., 0, 0))
    turn, rings = np.linspace(0, 2*pi, around, endpoint=False), []
    for a in ahead:
        side = side-a*(side @ a)
        side /= np.linalg.norm(side)
        rings.append(np.outer(np.cos(turn), side)+np.outer(np.sin(turn), np.cross(a, side)))
    rings = np.array(rings)
    thick = np.repeat(thick[:, None], around, 1)
    if lobes is not None:
        thick = thick*lobes(np.arctan2(rings[..., 1], rings[..., 0]), line[:, 2][:, None])
    crack = np.zeros_like(thick)
    if bark:                                            # Long grooves along the wood.
        gone = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))])[:, None]
        mean = max(thick.mean(), 1e-6)
        at = np.stack([rings[..., 0]*3.2, rings[..., 1]*3.2+rings[..., 2]*3.2, np.broadcast_to(gone/mean*.45, thick.shape)], -1)
        grooves = np.abs(noise(at+seed*3.3))
        crack = 1-_ease(grooves/.22)
        thick = thick*(1+bark*(.5*rough(at*.6+seed, 3)-.55*crack+.2*rough(at*2.5, 2)))
    return line[:, None]+rings*thick[..., None], crack


def tree(scene, at=(0, 0, 0), height=9., thick=.35, roots=7, spread=2.2, branches=9, leaves=0, leaf=(.05, .11, .02), lean=.06, ground=None, seed=1,
         material=None, wind=(.4, .15), name="Tree"):
    """A tree with bark, roots that crawl over the ground, and branches. Leaves is how many to grow, about 4000 for a full crown and 0 for a
    dead tree. They move in the wind. Thick is the radius of the trunk, spread how far the roots reach. Pass the ground object so that the roots
    follow it."""
    chance = np.random.default_rng(seed)
    parts, tips = [], []
    foot = V(at)
    floor = lambda x, y: foot.z if ground is None else (globals()["height"](ground, x, y) or foot.z)
    steps = max(24, int(height*min(30, 14/thick**.7)))
    t = np.linspace(0, 1, steps)
    bend = np.stack([noise(np.stack([t*1.7, t*0+seed+k*5.1, t*0], -1)) for k in range(2)], 1)
    line = np.stack([foot.x+height*lean*(bend[:, 0]-bend[0, 0]+t*chance.uniform(-1, 1)), foot.y+height*lean*(bend[:, 1]-bend[0, 1]+t*chance.uniform(-1, 1)), foot.z-.3*thick+t*height], 1)
    ways = np.sort((np.arange(roots)+chance.uniform(-.35, .35, roots))*2*pi/max(roots, 1))
    weight = chance.uniform(.6, 1.25, max(roots, 1))

    def lobes(angle, z):
        flare = np.exp(-np.clip(z-foot.z, 0, None)/(1.9*thick))
        out = 1+.55*flare
        for a, w in zip(ways, weight):
            out = out+.95*w*flare*np.exp(-(np.angle(np.exp(1j*(angle-a)))/.34)**2)
        return out
    radius = thick*(1-.72*t**.9) if branches else thick*(1-.3*t)
    parts.append(_tube(line, radius, int(np.clip(230*thick, 40, 260)), .16, seed, lobes if roots else None))
    for a, w in zip(ways, weight):
        long, n = spread*w*chance.uniform(.75, 1.15), 90
        u = np.linspace(0, 1, n)
        turn = a+.55*(noise(np.stack([u*2.2, u*0+a*3, u*0+seed], -1)))*u*1.6
        x = foot.x+np.cumsum(np.cos(turn))*long/n+np.cos(a)*thick*.55
        y = foot.y+np.cumsum(np.sin(turn))*long/n+np.sin(a)*thick*.55
        r = thick*.42*w*(1-u)**.8+.012
        z = np.array([floor(*q) for q in zip(x, y)])
        z = z+r*(.35-.9*u**2)+thick*1.15*np.exp(-u*long/(1.05*thick))+.10*thick*noise(np.stack([u*6, u*0+a, u*0], -1))*(1-u)
        parts.append(_tube(np.stack([x, y, z], 1), r, 28, .2, seed+a))
        for _ in range(2):                              # Thinner ones leave to the side.
            k = int(chance.uniform(.15, .6)*n)
            v = np.linspace(0, 1, 26)
            out = turn[k]+chance.choice((-1, 1))*chance.uniform(.4, .9)*(1-.5*v)
            far = long*chance.uniform(.3, .55)
            px, py = x[k]+np.cumsum(np.cos(out))*far/26, y[k]+np.cumsum(np.sin(out))*far/26
            pr = r[k]*.55*(1-v)**.8+.008
            pz = np.array([floor(*q) for q in zip(px, py)])+pr*(.3-.8*v)+(z[k]-floor(x[k], y[k]))*np.exp(-v*5)
            parts.append(_tube(np.stack([px, py, pz], 1), pr, 12, .2, seed+k))

    def grow(start, way, long, r, depth):
        n = max(7, int(16*long/(1+long))+6)
        u, p, d, rows = np.linspace(0, 1, n), np.array(start, float), np.array(way, float), []
        for k in range(n):
            rows.append(p.copy())
            d = d+(np.array([0, 0, .05])+chance.normal(size=3)*.17)
            d /= np.linalg.norm(d)
            p = p+d*long/n
        rows = np.array(rows)
        parts.append(_tube(rows, r*(1-.78*u), 14 if depth == 0 else 7, .14 if depth == 0 else 0, seed+long))
        if depth < 2:
            twigs = int(chance.integers(4, 7))
            for k in range(twigs):
                j = int(n*(.25+.72*(k+chance.random())/twigs))
                off = np.cross(d, chance.normal(size=3))
                grow(rows[min(j, n-1)], .75*d+off/np.linalg.norm(off)*.75, long*chance.uniform(.38, .6), r*(1-.78*j/n)*.62, depth+1)
        else:
            tips.extend(rows[n//3:])
    for k in range(branches):
        h = .38+.6*(k+chance.random())/branches
        i, a = int(h*(steps-1)), 2.4*k+chance.uniform(-.4, .4)
        grow(line[i], (cos(a), sin(a), chance.uniform(.25, .7)), height*.42*(1.15-.75*h), radius[i]*.55, 0)
    ob = _joined(scene, name, parts, _material(scene, material, "bark", color=(.13, .085, .055), grain=3.), at)
    if leaves and tips:
        import plants
        tips, count = np.array(tips), max(8, leaves//7)
        twigs, spots = .055*height, tips[chance.integers(len(tips), size=count)]
        ways = spots-np.array([foot.x, foot.y, foot.z+.55*height])
        ways = ways/np.linalg.norm(ways, axis=1, keepdims=True)+chance.normal(size=(count, 3))*.45+[0, 0, .15]
        crown = plants.crown(scene, spots+chance.normal(size=(count, 3))*.02*height, ways, twigs, .045+.0045*height, leaf, wind=wind, seed=seed, name=name+" leaves")
        crown.parent, crown.matrix_parent_inverse = ob, ob.matrix_basis.inverted()
    return ob


def root(scene, points, thick=.12, end=.2, branches=3, ground=None, bark=.2, seed=1, material=None, name="Root"):
    """A root, vine, branch or old rope that runs through some points and gets thinner, to end times its thickness. Smaller ones leave it on
    the way. With a ground object, it lies on the surface and sinks into it at the end, so give x and y only. Without one it hangs free."""
    chance, parts = np.random.default_rng(seed), []

    def run(points, thick, end, count):
        line, long = _along(np.array([(*q, 0)[:3] for q in points], float), max(count, 8))
        u = np.linspace(0, 1, len(line))
        r = thick*(1-(1-end)*u**.8)*(1+.22*noise(np.stack([u*long/max(thick, .01)*.12, u*0+seed+thick*90, u*0], -1)))
        r *= np.sqrt(np.clip((1-u)*long/max(end*thick, .004)/1.5, .02, 1))
        line[:, :2] += .9*thick*np.stack([noise(np.stack([u*long/max(thick, .01)*.09, u*0+k*7.1+seed, u*0], -1)) for k in range(2)], 1)*np.sin(pi*u)[:, None]**.4
        if ground is not None:
            floor = np.array([height(ground, *q) or 0. for q in line[:, :2]])
            line[:, 2] = floor+r*(.45-1.6*np.clip((u-.72)/.28, 0, 1)**2)+.5*r*noise(np.stack([u*long*1.3, u*0+seed, u*0], -1))
        return line, r, long
    line, r, long = run(points, thick, end, int(70+len(points)*10))
    parts.append(_tube(line, r, int(np.clip(260*thick, 14, 64)), bark, seed))
    for k in range(branches):
        i = int(len(line)*(.12+.7*(k+chance.random())/max(branches, 1)))
        way = line[min(i+3, len(line)-1)]-line[i]
        way /= max(np.linalg.norm(way), 1e-9)
        out = np.cross(way, (0, 0, 1.) if abs(way[2]) < .9 else (1., 0, 0))*chance.choice((-1, 1))
        far = long*chance.uniform(.18, .42)
        bend = [line[i]+far*(t*way*.8+t**1.3*out*chance.uniform(.45, .9))+np.array([0, 0, -.25*far*t*t if ground is None else 0]) for t in np.linspace(0, 1, 4)]
        side, thin, _ = run(bend, r[i]*chance.uniform(.35, .6), .15, 34)
        side += (line[i]-side[0])*np.exp(-np.linspace(0, 6, len(side)))[:, None]
        parts.append(_tube(side, thin, 12, bark, seed+k+1))
    return _joined(scene, name, parts, _material(scene, material, "bark", color=(.13, .085, .055), grain=3.))


def dripstone(scene, at=(0, 0, 0), size=2., thick=.35, hang=False, others=4, seed=1, material=None, ground=None, name="Dripstone"):
    """Stone that water built up drop by drop: standing on a cave floor, or with hang=True from the roof. Lumpy, with collars and a rounded tip,
    and with smaller ones around its foot. Thick is the radius near the foot. Use several with sizes that differ a lot, never a row."""
    chance, parts = np.random.default_rng(seed), []
    way = -1 if hang else 1

    def grow(x, y, z, size, thick, k):
        n = int(np.clip(size/min(thick, size)*26, 40, 160))
        u = np.linspace(0, 1, n)
        sway = np.stack([noise(np.stack([u*1.6, u*0+k*3.7+c*9+seed, u*0], -1)) for c in range(2)], 1)
        line = np.stack([x+.06*size*(sway[:, 0]-sway[0, 0]), y+.06*size*(sway[:, 1]-sway[0, 1]), z+way*(u*size*1.03-.03*size)], 1)
        collars = noise(np.stack([u*size/thick*.9, u*0+k*5.3+seed, u*0], -1))
        r = thick*(.62*(1-u)**(1.7 if hang else .9)+.24*(1-u)**.3+.75*np.exp(-u*size/thick*1.1))*(1+.30*(np.abs(collars)**.6*np.sign(collars)+.35)*(1-np.exp(-u*9)))
        r *= np.sqrt(np.clip((1-u)/.035, .02, 1))       # The tip is round.
        lumps = lambda angle, h: 1+.42*rough(np.stack([np.cos(angle)*1.3+k*7+seed, np.sin(angle)*1.3, np.broadcast_to(h/thick*.8, angle.shape)], -1), 6, .6, True)-.21
        parts.append(_tube(line, r, int(np.clip(90*thick**.5, 24, 90)), 0., 0, lumps))
    x, y, z = at
    grow(x, y, z, size, thick, 0)
    for k in range(others):
        turn, share = chance.uniform(0, 2*pi), chance.uniform(.12, .5)**1.1
        far = thick*chance.uniform(.9, 2.1)
        px, py = x+cos(turn)*far, y+sin(turn)*far
        base = (height(ground, px, py, z+.5) if ground is not None and not hang else None)
        grow(px, py, z if base is None else base, size*share, thick*(.25+.6*share)*chance.uniform(.8, 1.2), k+1)
    return _joined(scene, name, parts, _material(scene, material, "rock"))


def crystals(scene, at=(0, 0, 0), size=.5, count=9, color=(.35, .80, 1.), glow=1.5, light=True, way=(0, 0, 1), spread=.55, seed=1, name="Crystals"):
    """A cluster of six-sided crystals: one or two large, more small ones, all leaning away from the middle of the group. Size is the length
    of the longest. Glow 0 is plain mineral. With light=True the glow also lights what is near. Way is where they point, such as down."""
    chance, points, faces, tones = np.random.default_rng(seed), [], [], []
    turned = np.array(V(way).to_track_quat("Z", "Y").to_matrix())
    for k in range(count):
        long = size*(1 if k == 0 else chance.uniform(.55, .8) if k < 3 else chance.uniform(.12, .5))
        wide = long*chance.uniform(.10, .17)*(1 if k < 3 else 1.3)
        lean = chance.normal(size=2)*spread*(.25 if k == 0 else 1)
        foot = np.array([*lean*size*.30+chance.normal(size=2)*size*.05, -.08*size])
        axis = np.array([*lean*.75, 1.])
        axis /= np.linalg.norm(axis)
        side = np.cross(axis, (0, 1., 0))
        side /= np.linalg.norm(side)
        angle = np.linspace(0, 2*pi, 6, endpoint=False)+chance.uniform(-.22, .22, 6)+chance.uniform(0, 1)
        ring = wide*(np.outer(np.cos(angle), side)+np.outer(np.sin(angle), np.cross(axis, side)))
        shoulder = long*(1-wide/long*chance.uniform(1.0, 1.7, 6))[:, None]
        tip = foot+axis*long+ring[0]*chance.uniform(-.35, .35)
        start = sum(map(len, points))
        points.append(np.vstack([foot+ring*.72, foot+ring+axis*shoulder, tip]))
        for i in range(6):
            j = (i+1) % 6
            faces += [(start+i, start+j, start+6+j), (start+i, start+6+j, start+6+i), (start+6+i, start+6+j, start+12)]
        tones += [chance.random()]*13
    points = np.concatenate(points) @ turned.T
    mat = _nodes(bpy.data.materials.new(name))
    tree, shader = mat.node_tree, mat.node_tree.nodes["Principled BSDF"]
    new, put = (lambda kind: tree.nodes.new("ShaderNode"+kind)), tree.links.new
    shader.inputs["Base Color"].default_value = (*[.04+.5*c for c in color], 1)
    shader.inputs["Emission Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value, shader.inputs["Coat Weight"].default_value, shader.inputs["Coat Roughness"].default_value = .22, 1., .06
    shader.inputs["Transmission Weight"].default_value = .0 if glow else .75
    edge, place, veins, spread_, times = new("LayerWeight"), new("TexCoord"), new("TexNoise"), new("MapRange"), new("Math")
    edge.inputs[0].default_value = .45
    veins.inputs["Scale"].default_value, veins.inputs["Detail"].default_value, veins.inputs["Distortion"].default_value = 7/size, 5, 1.2
    for i, value in enumerate((.38, .66, .10, 1.3), 1):
        spread_.inputs[i].default_value = value
    core = new("MapRange")
    core.inputs[3].default_value, core.inputs[4].default_value = glow*1.3, glow*.15   # Bright inside, dark along the edges.
    times.operation = "MULTIPLY"
    put(edge.outputs["Facing"], core.inputs[0])
    put(place.outputs["Object"], veins.inputs["Vector"])
    put(veins.outputs[0], spread_.inputs[0])
    put(core.outputs[0], times.inputs[0])
    put(spread_.outputs[0], times.inputs[1])
    put(times.outputs[0], shader.inputs["Emission Strength"])
    ob = _mesh(scene, name, points, faces, mat, (np.ones(len(points)), np.array(tones)), False)
    ob.location = at
    if glow and light:
        lamp = bpy.data.objects.new(name+" light", bpy.data.lights.new(name+" light", "POINT"))
        lamp.data.energy, lamp.data.color, lamp.data.shadow_soft_size = 18*glow*size**2, color, .35*size
        lamp.location, lamp.parent, lamp.visible_camera = V(way).normalized()*size*1.1, ob, False
        scene.collection.objects.link(lamp)
    return ob


def _joined(scene, name, parts, material, at=None):
    """One object from several tubes. Its origin is where the first begins."""
    points, faces, cracks, start, at = [], [], [], 0, parts[0][0][0].mean(0) if at is None else np.array(at, float)
    for p, crack in parts:
        n, m = p.shape[:2]
        points.append(p.reshape(-1, 3))
        faces.append(_grid(n, m, True)[:, ::-1]+start)
        cracks.append(crack.ravel())
        start += n*m
    points, cracks = np.concatenate(points), np.concatenate(cracks)
    ob = _mesh(scene, name, points-at, np.concatenate(faces), material, (1-.8*cracks, .5+.4*noise(points*1.3)))
    ob.location = at
    return ob


# Air

# Colors at eye level and overhead, of the sun, its height and power, how much the sky lights the set, and the clouds.
SKIES = {
    "day": dict(horizon=(.80, .95, 1.10), zenith=(.06, .18, .58), sun_color=(1., .93, .82), height=48, sun_power=5.5, light=.9, clouds=.4),
    "golden": dict(horizon=(1.30, .72, .30), zenith=(.09, .22, .52), sun_color=(1., .64, .32), height=12, sun_power=5.5, light=.75, clouds=.45),
    "sunset": dict(horizon=(1.60, .58, .20), zenith=(.08, .10, .26), sun_color=(1., .48, .20), height=5, sun_power=4., light=.6, clouds=.45),
    "dawn": dict(horizon=(1.10, .66, .56), zenith=(.12, .20, .42), sun_color=(1., .66, .46), height=6, sun_power=3., light=.7, clouds=.35),
    "overcast": dict(horizon=(.66, .70, .74), zenith=(.36, .40, .46), sun_color=(.90, .95, 1.), height=60, sun_power=1., light=1., clouds=.9),
    "storm": dict(horizon=(.30, .34, .35), zenith=(.05, .06, .08), sun_color=(.75, .85, .95), height=50, sun_power=.7, light=1., clouds=1.),
    "dusk": dict(horizon=(.46, .26, .27), zenith=(.02, .04, .13), sun_color=(1., .45, .35), height=-4, sun_power=0., light=.9, clouds=.35),
    "night": dict(horizon=(.030, .050, .090), zenith=(.004, .009, .024), sun_color=(.55, .70, 1.), height=35, sun_power=.30, light=1., clouds=.3),
}


def _glows(tree):
    """True if a material gives off light of its own."""
    for n in tree.nodes:
        power, color = n.inputs.get("Emission Strength" if n.type == "BSDF_PRINCIPLED" else "Strength"), n.inputs.get("Emission Color") or n.inputs.get("Color")
        if n.type == "GROUP" and n.node_tree and _glows(n.node_tree):
            return True
        if n.type in ("BSDF_PRINCIPLED", "EMISSION") and (power.links or power.default_value > 0) and (color.links or max(color.default_value[:3]) > 0):
            return True
    return False


def air(scene, horizon="day", zenith=None, near=6., far=250., most=.96, sun=None, sun_color=None, sun_power=None, light=None,
        valley=None, low=None, clouds=None, wisps=.5, seed=1):
    """The sky, the sun and the distance in one. Everything fades into the color of the sky behind it, which separates a person from the
    background, layers mountains and makes a place look large. looks.subject_light then takes its colors and its edge light from this sun.
    Call it last, after all materials exist.

    horizon           a time of day: day, golden, sunset, dawn, overcast, storm, dusk or night. It sets all colors, and what you pass
                      besides replaces a part of it. Or your own linear color of the sky at eye level, with zenith for the one overhead.
    near, far         the fade begins and is nearly complete at these distances from the camera, in meters
    most              how much the farthest things fade, 0 to 1
    sun               azimuth in degrees where the sun or moon stands, or (azimuth, elevation). 0 is behind a camera that looks along +Y,
                      180 is in front of it. It adds the lamp and a glow around it, so sky and haze are brighter toward the sun.
    light             how strongly the sky lights the set. Below .3 is dusk or a dark room.
    low               (level, height) in meters lets the haze lie low: thick at the level, a third of it for every height above. Mountains
                      then lose their feet and keep their peaks, and people wade through morning mist.
    valley            (top, bottom) heights in meters between which mist closes, so a drop or a chasm fades away below
    clouds            0 is a clear sky, .4 has streaks, .8 is mostly closed. Seed changes them.
    wisps             how uneven the low mist and the edge of the valley are"""
    if isinstance(horizon, str) and horizon not in SKIES:
        raise ValueError(f"Choose a time of day from {', '.join(SKIES)}, or give a color with three numbers")
    usual = SKIES[horizon] if isinstance(horizon, str) else dict(horizon=horizon, zenith=(.13, .24, .46), sun_color=(1., .82, .62), sun_power=4., light=1., clouds=0.)
    given = dict(zenith=zenith, sun_color=sun_color, sun_power=sun_power, light=light, clouds=clouds)
    horizon, zenith, sun_color, sun_power, light, clouds = (usual[k] if given.get(k) is None else given[k] for k in
                                                            ("horizon", "zenith", "sun_color", "sun_power", "light", "clouds"))
    if sun is None and "height" in usual:
        sun = 140
    if isinstance(sun, (int, float)):
        sun = sun, usual.get("height", 25)
    if len(horizon) != 3 or len(zenith) != 3 or not 0 <= near < far or not 0 <= most <= 1 or not 0 <= clouds <= 1 or low and low[1] <= 0:
        raise ValueError("Use two colors with three numbers, near below far, most and clouds from 0 to 1 and low=(level, height above 0)")
    world = _nodes(bpy.data.worlds.new("Air"))
    scene.world, tree = world, world.node_tree
    tree.nodes.clear()
    direction = None
    if sun:
        a, e = radians(sun[0]), radians(sun[1])
        direction = V((sin(a)*cos(e), -cos(a)*cos(e), sin(e)))
        lamp = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", "SUN"))
        lamp.data.energy, lamp.data.color, lamp.data.angle = sun_power*(e > -.02), sun_color, radians(1.5 if clouds < .7 else 30)
        lamp.rotation_euler = direction.to_track_quat("Z", "Y").to_euler()
        scene.collection.objects.link(lamp)
        world["sun"], world["sun_color"] = tuple(direction), tuple(sun_color)
    world["horizon"], world["zenith"] = tuple(horizon), tuple(zenith)

    def tools(tree):
        def new(kind, **values):
            node = tree.nodes.new("ShaderNode"+kind)
            for k, v in values.items():
                setattr(node, k, v)
            return node

        def put(value, socket):
            if hasattr(value, "links"):
                tree.links.new(value, socket)
            else:
                socket.default_value = (*value, 1) if isinstance(value, tuple) and socket.type == "RGBA" else value

        def math(kind, *values):
            node = new("Math", operation=kind)
            for k, value in enumerate(values):
                put(value, node.inputs[k])
            return node.outputs[0]

        def span(value, a, b, c=0., d=1.):
            node = new("MapRange", interpolation_type="SMOOTHSTEP")
            for k, v in enumerate((value, a, b, c, d)):
                put(v, node.inputs[k])
            return node.outputs[0]

        def blend(factor, a, b, kind="MIX"):
            node = new("Mix", data_type="RGBA", blend_type=kind)
            for k, v in ((0, factor), (6, a), (7, b)):
                put(v, node.inputs[k])
            return node.outputs[2]
        return new, put, math, span, blend

    def color(tree, way, sky=False):
        """The color of the air in a direction."""
        new, put, math, span, blend = tools(tree)
        parts = new("SeparateXYZ")
        put(way, parts.inputs[0])
        up = parts.outputs[2]
        low_tone, bright = tuple(horizon), max(horizon)
        if direction:
            # Across from the sun the sky is darker and cooler.
            flat_sun = V((direction.x, direction.y, 0)).normalized()
            across = new("VectorMath", operation="DOT_PRODUCT")
            across.inputs[1].default_value = flat_sun
            put(way, across.inputs[0])
            low_tone = blend(span(across.outputs["Value"], -.5, 1.), tuple(.42*h+.55*z for h, z in zip(horizon, zenith)), low_tone)
        rise = math("SUBTRACT", 1., math("EXPONENT", math("MULTIPLY", math("MAXIMUM", up, 0.), -4.5)))
        tone = blend(rise, low_tone, tuple(zenith))
        if direction:
            dot = new("VectorMath", operation="DOT_PRODUCT")
            dot.inputs[1].default_value = direction
            put(way, dot.inputs[0])
            near_sun = math("MAXIMUM", dot.outputs["Value"], 0.)
            glow, tight = math("POWER", near_sun, 8.), math("POWER", near_sun, 90.)
        if sky and clouds:                              # A flat layer overhead, so clouds shrink toward the horizon.
            flat = new("CombineXYZ")
            deep = math("MAXIMUM", math("ADD", up, .10), .02)
            for k in range(2):
                put(math("DIVIDE", parts.outputs[k], deep), flat.inputs[k])
            flat.inputs[2].default_value = 3.7*seed
            shape = new("TexNoise")
            for name, value in (("Scale", .55), ("Detail", 7), ("Roughness", .58), ("Distortion", .35)):
                shape.inputs[name].default_value = value
            put(flat.outputs[0], shape.inputs["Vector"])
            thick = span(shape.outputs[0], .62-.34*clouds, .80-.30*clouds)
            seen = math("MULTIPLY", math("MULTIPLY", thick, span(up, .0, .16)), .85)
            veil = clouds > .7                          # A closed sky is one soft gray, brighter where it is thin.
            shade = tuple((.45*h+.35*z) if veil else (.22*h+.75*z) for h, z in zip(horizon, zenith))
            lit = tuple(1.05*h if veil else .75*h+.45*bright*c for h, c in zip(horizon, sun_color))
            tone = blend(seen, tone, blend(span(shape.outputs[0], .60-.30*clouds, .90-.24*clouds), lit, shade))
        if direction:
            open_sky = bright*(1.-.85*max(0., clouds-.6)/.4)
            tone = blend(glow, tone, tuple(c*.7*open_sky for c in sun_color), "ADD")
            tone = blend(tight, tone, tuple(c*1.3*open_sky for c in sun_color), "ADD")
            if sky:
                tone = blend(math("POWER", near_sun, 4000.), tone, tuple(c*9*open_sky for c in sun_color), "ADD")
        return tone
    out, back, geometry, seen = (tree.nodes.new("ShaderNode"+kind) for kind in ("OutputWorld", "Background", "TexCoord", "LightPath"))
    dim = tree.nodes.new("ShaderNodeMapRange")
    dim.inputs[3].default_value, dim.inputs[4].default_value = light, 1.
    tree.links.new(seen.outputs["Is Camera Ray"], dim.inputs[0])
    tree.links.new(dim.outputs[0], back.inputs[1])
    tree.links.new(color(tree, geometry.outputs["Generated"], True), back.inputs[0])
    tree.links.new(back.outputs[0], out.inputs[0])
    for mat in {slot.material for ob in scene.objects for slot in ob.material_slots if slot.material and slot.material.node_tree}:
        tree = mat.node_tree
        new, put, math, span, _ = tools(tree)
        if not _glows(tree):                            # Only the camera sees the air. Without this, Cycles takes every face for a lamp.
            mat.cycles.emission_sampling = "NONE"
        for output in [n for n in tree.nodes if n.type == "OUTPUT_MATERIAL" and n.inputs[0].links and not n.get("air")]:
            before = output.inputs[0].links[0].from_socket
            camera, seen, place, mix, glow = (new(kind) for kind in ("CameraData", "LightPath", "NewGeometry", "MixShader", "Emission"))
            eye, far_off = seen.outputs["Is Camera Ray"], camera.outputs["View Distance"]
            here, toward = new("SeparateXYZ"), new("SeparateXYZ")
            put(place.outputs["Position"], here.inputs[0])
            put(place.outputs["Incoming"], toward.inputs[0])
            z, patch = here.outputs[2], .5
            if wisps and (low or valley):
                cloud = new("TexNoise")
                cloud.inputs["Scale"].default_value, cloud.inputs["Detail"].default_value = 6/max(far, 40.), 4
                put(place.outputs["Position"], cloud.inputs["Vector"])
                patch = cloud.outputs[0]
            # Two thirds of the fade happen by a third of the way, as in real air.
            away = math("MULTIPLY", math("MAXIMUM", math("SUBTRACT", far_off, near), 0.), 3/max(far-near, .1))
            if low:                                     # The mean of the haze between the camera and the point.
                level, size = low
                top = math("ADD", z, math("MULTIPLY", toward.outputs[2], far_off))
                thick = lambda h: math("EXPONENT", math("MULTIPLY", math("SUBTRACT", h, level), -1.1/size))
                thick_at = lambda h: math("MINIMUM", thick(h), 2.)
                middle = thick_at(math("MULTIPLY", math("ADD", z, top), .5))
                mean = math("DIVIDE", math("ADD", math("ADD", thick_at(z), thick_at(top)), math("MULTIPLY", middle, 4.)), 6.)
                uneven = math("ADD", math("MULTIPLY", math("SUBTRACT", patch, .5), 2.4*wisps), 1.) if wisps else 1.
                away = math("MULTIPLY", math("MULTIPLY", away, mean), math("MAXIMUM", uneven, .1))
            clear = math("EXPONENT", math("MULTIPLY", away, -1.))
            fade = math("MULTIPLY", math("SUBTRACT", 1., clear), most)
            if valley:
                edge = math("ADD", z, math("MULTIPLY", math("SUBTRACT", patch, .5), 1.6*wisps*abs(valley[0]-valley[1])))
                deep = span(edge, *valley, 0., most)
                fade = math("SUBTRACT", 1., math("MULTIPLY", math("SUBTRACT", 1., fade), math("SUBTRACT", 1., deep)))
            turned = new("VectorMath", operation="SCALE")
            turned.inputs[3].default_value = -1.
            put(place.outputs["Incoming"], turned.inputs[0])
            put(color(tree, turned.outputs[0]), glow.inputs[0])
            put(math("MULTIPLY", fade, eye), mix.inputs[0])
            put(before, mix.inputs[1])
            put(glow.outputs[0], mix.inputs[2])
            put(mix.outputs[0], output.inputs[0])
            output["air"] = True
    return world


# Falling stones

def fall(scene, pieces, first, ground=0., within=.6, push=(0, 0, 0), bounce=.28, spin=3., gravity=9.81, dust=0., seed=1):
    """Let objects drop from where they are, tumble, bounce and come to rest on the ground, baked to keys. Each starts within some seconds
    after the first frame. Push is a starting speed in m/s, or a function of the object that returns one, for something that bursts apart.
    Dust from 0 to 1 lets each raise some and throw chips where it lands. Returns the frames on which each piece hits first, for sound and
    camera shake."""
    chance, fps, hits, spots = np.random.default_rng(seed), scene.render.fps/scene.render.fps_base, [], []
    bpy.context.view_layer.update()
    for ob in pieces:
        place, speed = ob.matrix_world.translation.copy(), V(push(ob) if callable(push) else push)
        turned, scale = ob.matrix_world.to_quaternion(), ob.matrix_world.to_scale()
        corners = np.array([v.co for v in ob.data.vertices])*np.array(scale)
        ways = np.random.default_rng(3).normal(size=(300, 3))
        corners = corners[np.unique((corners @ ways.T).argmax(0))]       # The spots that can touch the ground.
        low = lambda q: -float((corners @ np.array(q.to_matrix())[2]).min())
        middle, wide = corners.mean(0), np.ptp(corners, 0)
        speed += V(chance.normal(size=3))*.12*(1+speed.length)
        axis, rate = V(chance.normal(size=3)).normalized(), spin*chance.uniform(.4, 1.6)
        floor, begin, hit, still = None, first+round(chance.uniform(0, within)*fps), None, None
        ob.parent, ob.rotation_mode, ob.scale = None, "QUATERNION", scale
        for f in range(scene.frame_start, scene.frame_end+1):
            if still:
                since, from_, to = still
                done = min(1, (f-since)/(fps*(.25+.25*min(float(wide.max()), 2))))
                turned = from_.slerp(to, done*done*(1.6-.6*done))
                place.z = floor+low(turned)-.03*wide.min()
            for _ in range(4 if f > begin and not still else 0):
                step = 1/fps/4
                speed.z -= gravity*step
                place += speed*step
                turned = Quaternion(axis, rate*step) @ turned
                floor = height(ground, place.x, place.y, place.z+.5*max(wide))
                under = low(turned)
                if floor is not None and place.z-under < floor and speed.z < 0:
                    if not hit:
                        hit = f
                        spots.append((f, (place.x, place.y, floor), float(max(wide)), ob))
                    place.z = floor+under
                    drop = -speed.z
                    speed = V((speed.x*.62, speed.y*.62, drop*bounce*chance.uniform(.5, 1.2)))
                    rate = min(rate*.55+.4*V((speed.x, speed.y)).length/max(under, .02), 12)
                    axis = (axis+V((-speed.y, speed.x, 0))+V(chance.normal(size=3))*.3).normalized()
                    if drop < .7:
                        still = f, turned.copy(), (turned @ _rest(corners-middle, turned)).rotation_difference(V((0, 0, 1))) @ turned
                        break
            ob.location, ob.rotation_quaternion = place, turned
            ob.keyframe_insert("location", frame=f)
            ob.keyframe_insert("rotation_quaternion", frame=f)
        for curve in _curves(ob):
            for key in curve.keyframe_points:
                key.interpolation = "LINEAR"
        hits.append(hit)
    if dust:
        import effects
        for f, spot, wide, ob in sorted(spots, key=lambda row: -row[2])[:24]:
            effects.hit(scene, spot, f, max(.15, dust*3*wide), ground, material=ob.active_material, seed=seed+f)
    return hits


def drift(scene, count, low, high, size=(.004, .012), speed=(.15, 0, -.05), wander=.25, color=(.8, .75, .65), glow=0., shape="speck", seed=1):
    """Things floating in the air of a box from corner low to corner high: dust, snow, ash, embers or leaves. Speed is in m/s and wander is
    how much each strays. Glow above 0 makes them shine. Shape is speck, flake or leaf. Put some close to the camera for depth.
    Returns the objects."""
    chance, fps = np.random.default_rng(seed), scene.render.fps/scene.render.fps_base
    material = _nodes(bpy.data.materials.new("Drift"))
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = shader.inputs["Emission Color"].default_value = (*color, 1)
    shader.inputs["Emission Strength"].default_value = glow
    material.cycles.emission_sampling = "NONE"          # Specks shine but do not count as lamps, which saves time.
    if shape == "speck":
        points, faces, _ = _boulder((1, .8, .7), seed, .3, 1)
    elif shape in ("flake", "leaf"):
        points = np.array([(-.5, 0, 0), (0, -.28, .07), (.5, 0, .02), (0, .28, .07)]) if shape == "leaf" else np.array([(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0)])
        faces = [(0, 1, 2, 3)]
    else:
        raise ValueError("Choose speck, flake or leaf")
    first = _mesh(scene, "Drift", points, faces, material)
    mesh, low, wide = first.data, np.array(low, float), np.array(high, float)-np.array(low, float)
    bpy.data.objects.remove(first)
    frames = np.arange(scene.frame_start, scene.frame_end+1)
    t = (frames-frames[0])/fps
    out = []
    for _ in range(count):
        ob = bpy.data.objects.new("Drift", mesh)
        scene.collection.objects.link(ob)
        ob.scale = (size[0]*(size[1]/size[0])**(chance.random()**2),)*3
        way = np.stack([sum(np.sin(2*pi*(r*t+chance.random()))/r for r in chance.uniform(.12, .6, 3)) for _ in range(3)], 1)
        spots = chance.random(3)*wide+t[:, None]*np.array(speed)*chance.uniform(.6, 1.4)+wander*.12*way
        spots = low+spots % np.maximum(wide, 1e-6)
        turns = chance.uniform(0, 2*pi, 3)+t[:, None]*chance.normal(size=3)*(2.5 if shape != "speck" else 1.5)
        ob.animation_data_create()
        ob.location, ob.rotation_euler = spots[0], turns[0]
        ob.keyframe_insert("location", frame=int(frames[0]))
        ob.keyframe_insert("rotation_euler", frame=int(frames[0]))
        for curve in _curves(ob):
            values = (spots if curve.data_path == "location" else turns)[:, curve.array_index]
            curve.keyframe_points.add(len(frames)-1)
            curve.keyframe_points.foreach_set("co", np.stack([frames, values], 1).astype(np.float32).ravel())
            curve.keyframe_points.foreach_set("interpolation", np.ones(len(frames), np.int32))
            curve.update()
        out.append(ob)
    return out


def _rest(corners, turned):
    """The way that points up, in the object's own axes, once it has rolled onto a side it can lie on: its middle is lowest there."""
    up = np.array(turned.to_matrix())[2]
    size = np.linalg.norm(corners, axis=1).max()
    for k in range(400):
        lowest = corners[(corners @ up).argmin()]
        slope = lowest-up*(lowest @ up)
        up = up+slope/size*.12*.985**k
        up /= np.linalg.norm(up)
    return V(up)


def _curves(ob):
    data = ob.animation_data
    for layer in data.action.layers:
        for strip in layer.strips:
            bag = strip.channelbag(data.action_slot)
            if bag:
                yield from bag.fcurves
