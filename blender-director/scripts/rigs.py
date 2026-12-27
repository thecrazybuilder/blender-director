"""Give any character a skeleton that bends smoothly: people, animals, creatures, robots, plants.

    plan = rigs.animal(length=.9, height=.6)       # or rigs.person(...), or an empty rigs.Plan()
    plan.chain('ear.L', 'head', [(.05, -.5, .7), (.07, -.5, .8)])
    fox = rigs.Rig('Fox', scene, plan, [body, eyes])
    fox.pose(1, turn={'head': (0, 0, 25)}, reach={'front.L': (.1, -.4, .15)})

Characters face -Y with their left on +X. Z is up and the ground is z = 0. Units are meters and degrees.
"""
from math import acos, asin, atan2, ceil, cos, degrees, exp, floor, hypot, pi, radians, sin, tan
from pathlib import Path
from zlib import crc32

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

import climb
import kept
import settle
import touch

V = Vector
Z = V((0, 0, 1))


def _soft(x, width):
    """The part of a number above 0, with a round corner."""
    return 0. if x <= -width else x if x >= width else (x+width)**2/(4*width)


def ease(t):
    t = min(1., max(0., t))
    return t*t*(3-2*t)


def rotation(turn):
    """Degrees around the character's own axes. X nods, Y tilts sideways, Z turns."""
    x, y, z = (radians(a) for a in turn)
    return Matrix.Rotation(z, 3, "Z") @ Matrix.Rotation(y, 3, "Y") @ Matrix.Rotation(x, 3, "X")


def solve_ik(start, goal, pole, a, b):
    """Two rigid segments. Pole is a bend direction. Returns joint, reachable goal."""
    start = V(start)
    delta = V(goal)-start
    axis = delta.normalized() if delta.length > .000001 else -Z
    d = min(a+b-.0001, max(abs(a-b)+.0001, delta.length))
    h = (d*d+a*a-b*b)/(2*d)
    side = V(pole)-axis*V(pole).dot(axis)
    if side.length < .0001:
        side = axis.orthogonal()
    return start+axis*h+side.normalized()*max(a*a-h*h, 0.)**.5, start+axis*d


def _knee_points(hip, knee, ankle, front):
    """The direction a leg bends. A bent leg shows it. While it is straight, the front of the thigh tells."""
    line, thigh = (ankle-hip).normalized(), (knee-hip).normalized()
    aside, front = (v-line*v.dot(line) for v in (thigh, front))
    part = ease((aside.length-.08)/.2)
    return aside.normalized()*part+front.normalized()*(1-part)


# Skeleton plans

class Plan(dict):
    """Bones as {name: (parent, start, end)} plus the limbs that can reach for a point."""

    def __init__(self):
        super().__init__()
        self.limbs = {}
        self.chains = {}
        self.fingers = {}  # {arm: {chain: how its joints curl}}
        self.stance = {}  # {bone: rotation} from the modeled pose to the standing pose, when they differ.
        self.girth = {}  # {limb: radius at its wrist or ankle}, from anatomy.limb().
        self.ribs = []  # (bone, start, end) for more of the body that a bone holds in place, such as the flanks.

    def bone(self, name, parent, start, end):
        if name in self:
            raise ValueError(f"{name} is already in the plan")
        if parent is not None and parent not in self:
            raise ValueError(f"Add {parent} before {name}")
        if (V(end)-V(start)).length < 1e-5:
            raise ValueError(f"{name} needs two different points")
        self[name] = parent, V(start), V(end)
        return self

    def chain(self, name, parent, points):
        """A row of bones for a tail, ear, trunk, tentacle, wing or neck. Bend it with pose(curve={name: ...})."""
        if len(points) < 2:
            raise ValueError(f"{name} needs at least two points")
        links = []
        for i, (a, b) in enumerate(zip(points, points[1:]), 1):
            base, dot, side = name.partition(".")
            link = f"{base}{i}{dot}{side}"
            self.bone(link, links[-1] if links else parent, a, b)
            links.append(link)
        self.chains[name] = links
        return self

    def leg(self, name, parent, hip, knee, ankle, toe, bend=None, tip=None, heel=None):
        """A leg that keeps its foot where you put it. Draw the knee slightly bent, or pass a bend direction.
        For a foot that rolls from heel to toe, end it at the ball and add the tip of the toes and the back of the heel."""
        self._limb(name, parent, (hip, knee, ankle, toe), ("thigh", "shin", "foot"), bend, True)
        if tip is not None:
            self.bone(f"{name} toes", f"{name} foot", toe, tip)
            self.limbs[name]["toes"] = f"{name} toes"
        if heel is not None:
            self.limbs[name]["heel"] = V((*V(heel).xy, 0))
        return self

    def sole(self, name):
        """Split a foot that was drawn as one flat bone, so it rolls from heel to toe. A paw that stands on its toes stays as it is."""
        spec = self.limbs[name]
        foot = spec["bones"][2]
        parent, ankle, tip = self[foot]
        ahead = V((*(tip-ankle).xy, 0))
        if "toes" in spec or f"{name} toes" in self or ahead.length < 1.5*ankle.z:
            return self
        ball = V((*(ankle+.62*ahead).xy, max(tip.z, .28*ankle.z)))
        self[foot] = parent, ankle, ball
        self.bone(f"{name} toes", foot, ball, V((*tip.xy, .85*ball.z)))
        spec["toes"] = f"{name} toes"
        spec.setdefault("heel", V((*(ankle-.25*ahead).xy, 0)))
        return self

    def arm(self, name, parent, shoulder, elbow, wrist, fingertips, bend=None, human=False):
        """An arm whose wrist goes where you put it. The elbow of a human arm drops or swings out like a person's."""
        self._limb(name, parent, (shoulder, elbow, wrist, fingertips), ("upper", "lower", "hand"), bend, False)
        if human:
            side = -1 if V(shoulder).x >= 0 else 1
            along = (V(fingertips)-V(wrist)).normalized()
            inward = V((side, 0, 0))
            self.limbs[name]["palm"] = (inward-along*inward.dot(along)).normalized()
        return self

    def _limb(self, name, parent, points, parts, bend, planted):
        points = [V(p) for p in points]
        names = [f"{name} {part}" for part in parts]
        for bone, a, b in zip(names, points, points[1:]):
            self.bone(bone, parent, a, b)
            parent = bone
        a, b, c = points[:3]
        out = b-a-(c-a)*((b-a).dot(c-a)/(c-a).length_squared)
        if bend is None and out.length < .02*(c-a).length:
            raise ValueError(f"{name} is straight. Move its middle joint a little, or pass bend=(x, y, z)")
        self.limbs[name] = dict(bones=names, bend=V(bend or out).normalized(), planted=planted)
        return self

    def move(self, name, start=None, end=None):
        """Fit a bone to the model. Bones that started at its end follow."""
        parent, a, b = self[name]
        new = V(start or a), V(end or b)
        for key, (above, c, d) in list(self.items()):
            if above == name and (c-b).length < 1e-5:
                self[key] = above, new[1].copy(), d
        self[name] = parent, *new
        return self


SIDES = ((1, ".L"), (-1, ".R"))


def person(height=1.7, shoulders=.36, hips=.20):
    """A two-legged character. Shoulders and hips are the widths between the joints."""
    h = height
    plan = Plan()
    plan.bone("pelvis", None, (0, 0, .53*h), (0, 0, .59*h)).bone("spine", "pelvis", (0, 0, .59*h), (0, 0, .70*h))
    plan.bone("chest", "spine", (0, 0, .70*h), (0, 0, .82*h)).bone("neck", "chest", (0, 0, .82*h), (0, 0, .87*h))
    plan.bone("head", "neck", (0, 0, .87*h), (0, 0, h))
    for s, side in SIDES:
        x, w = s*hips/2, s*shoulders/2
        plan.leg("leg"+side, "pelvis", (x, 0, .52*h), (x, -.012*h, .285*h), (x, 0, .05*h), (x, -.075*h, .014*h),
                 tip=(x, -.12*h, .012*h), heel=(x, .03*h, 0))
        plan.bone("shoulder"+side, "chest", (.15*w, 0, .80*h), (w, 0, .81*h))
        plan.arm("arm"+side, "shoulder"+side, (w, 0, .81*h), (w+s*.10*h, .01*h, .66*h), (w+s*.19*h, 0, .53*h),
                 (w+s*.23*h, 0, .45*h), human=True)
    return plan


def animal(length=.9, height=.6, width=.22, tail=.4, head=.24):
    """A four-legged animal. Length is chest to rump, height is ground to back, width is between the feet."""
    n, h = length, height
    plan = Plan()
    plan.bone("pelvis", None, (0, .45*n, .88*h), (0, .20*n, .90*h)).bone("spine", "pelvis", (0, .20*n, .90*h), (0, -.12*n, .88*h))
    plan.bone("chest", "spine", (0, -.12*n, .88*h), (0, -.42*n, .92*h))
    plan.bone("neck", "chest", (0, -.42*n, .92*h), (0, -.55*n, 1.16*h))
    plan.bone("head", "neck", (0, -.55*n, 1.16*h), (0, -.55*n-head, 1.12*h))
    if tail:
        base = V((0, .47*n, .90*h))
        plan.chain("tail", "pelvis", [base+V((0, tail*t, -.25*tail*t*t)) for t in (0, .27, .53, .77, 1)])
    for s, side in SIDES:
        x = s*width/2
        plan.leg("front"+side, "chest", (x, -.36*n, .72*h), (x, -.31*n, .40*h), (x, -.36*n, .10*h), (x, -.36*n-.12*h, .03*h))
        plan.leg("hind"+side, "pelvis", (x, .38*n, .78*h), (x, .29*n, .46*h), (x, .47*n, .20*h), (x, .41*n, .03*h))
    return plan


# Skin


def _mesh_points(mesh, attribute, items, n, kind=float):
    out = np.empty(len(items)*n, kind)
    items.foreach_get(attribute, out)
    return out.reshape(-1, n) if n > 1 else out


def _normals(points, tris):
    """Outward directions at the points of a surface."""
    a, b, c = (points[tris[:, i]] for i in range(3))
    face, out = np.cross(b-a, c-a), np.zeros_like(points)
    for i in range(3):
        for k in range(3):
            out[:, k] += np.bincount(tris[:, i], face[:, k], len(points))
    return out/np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


def fused(verts, faces, size):
    """Turn overlapping closed shapes into one even skin. Returns points, faces and edges."""
    return kept.result("fused", (np.array(verts, float), faces, size), lambda: _fused(verts, faces, size), __file__)


def _fused(verts, faces, size):
    mesh = bpy.data.meshes.new("Fuse")
    mesh.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new("Fuse", mesh)
    bpy.context.scene.collection.objects.link(ob)
    mod = ob.modifiers.new("Fuse", "REMESH")
    mod.mode, mod.voxel_size = "VOXEL", size
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    made = even.to_mesh()
    points = _mesh_points(made, "co", made.vertices, 3)
    edges = _mesh_points(made, "vertices", made.edges, 2, int)
    out = [tuple(f.vertices) for f in made.polygons]
    even.to_mesh_clear()
    bpy.data.objects.remove(ob)
    bpy.data.meshes.remove(mesh)
    return points, out, edges


def relax(values, edges, rounds, amount=.5):
    """Average each vertex with its neighbors."""
    n = len(values)
    flat = values.reshape(n, -1).copy()
    a, b = edges.T
    count = np.maximum(np.bincount(a, minlength=n)+np.bincount(b, minlength=n), 1)
    amount = np.broadcast_to(amount, n)
    for _ in range(rounds):
        for j in range(flat.shape[1]):
            near = np.bincount(a, flat[b, j], n)+np.bincount(b, flat[a, j], n)
            flat[:, j] += amount*(near/count-flat[:, j])
    return flat.reshape(values.shape)


def _world_mesh(ob):
    """Points and faces of an object as it renders now."""
    even = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = even.to_mesh()
    points = _mesh_points(mesh, "co", mesh.vertices, 3)
    m = np.array(ob.matrix_world)
    faces = [tuple(f.vertices) for f in mesh.polygons]
    if ob.matrix_world.determinant() < 0:
        faces = [f[::-1] for f in faces]
    slots = _mesh_points(mesh, "material_index", mesh.polygons, 1, int)
    materials = [s.material for s in ob.material_slots]
    even.to_mesh_clear()
    return points @ m[:3, :3].T+m[:3, 3], faces, [materials[i] if i < len(materials) else None for i in slots]


def fuse(scene, name, parts, detail=.012, smooth=6):
    """Merge overlapping shapes, such as a torso, neck and legs made of spheres and tubes, into one smooth body.
    Each area keeps the material of the part it came from. Shapes must be closed. Removes the parts.
    A part with a custom property "detail", such as a hand from anatomy.py, gets a finer skin than the rest."""
    verts, faces, materials, own = [], [], [], {}
    for ob in parts:
        points, f, mats = _world_mesh(ob)
        turned = [face[(k := face.index(min(face))):]+face[:k] for face in f]       # Blender may list the same faces in another order each time.
        order = sorted(range(len(f)), key=turned.__getitem__)
        f, mats = [turned[i] for i in order], [mats[i] for i in order]
        size = min(detail, ob.get("detail", detail))
        group = own.setdefault(ob.name if size < .8*detail else "", (size, [], []))
        group[2].extend(tuple(len(group[1])+i for i in face) for face in f)
        group[1].extend(points.tolist())
        faces += [tuple(len(verts)+i for i in face) for face in f]
        verts += points.tolist()
        materials += mats
    if not faces:
        raise ValueError("The parts have no faces")
    span = np.ptp(np.array(verts), axis=0)
    if np.prod(span/detail+4) > 2e8:
        raise ValueError(f"detail={detail} is too fine for a body of this size. Try {max(span)/200:.3g}")
    tree, skins = BVHTree.FromPolygons(verts, faces), []
    for size, points, f in sorted(own.values(), key=lambda g: -g[0]):
        points, made, edges = fused(points, f, size)
        if not made:
            raise ValueError("Nothing was left after merging. Use closed shapes or a smaller detail.")
        # Smoothing fills the creases between parts. What it takes from thin parts such as fingers is given back.
        sharp, points = points, relax(points, edges, int(min(45, smooth*(detail/size)**2)), .5)     # Small steps need more of them.
        out = _normals(points, triangles(made))
        lost = relax(np.maximum(0, ((sharp-points)*out).sum(1)), edges, int(3*(detail/size)**1.5), .5)
        skins.append((size, points+.95*out*lost[:, None], made))
    joined = kept.result("join", skins, lambda: _join(skins), __file__) if len(skins) > 1 else (skins[0][1], skins[0][2], edges)
    if not joined:                                      # Rare shapes cannot be united. Then everything gets the coarser skin.
        for ob in parts:
            ob["detail"] = detail
        return fuse(scene, name, parts, detail, smooth)
    points, made, edges = joined
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points.tolist(), [], made)
    kinds = list(dict.fromkeys(materials))
    for mat in kinds:
        mesh.materials.append(mat)
    owner = np.array([kinds.index(materials[tree.find_nearest(p)[2]]) for p in points.tolist()])
    share = relax(np.eye(len(kinds))[owner], edges, 12)  # Clean borders between colors.
    if len(kinds) > 1:
        _borders(mesh, share)
    mesh.polygons.foreach_set("use_smooth", [True]*len(mesh.polygons))
    body = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(body)
    for ob in parts:
        bpy.data.objects.remove(ob)
    return body


def _join(skins):
    """Unite closed skins of different fineness, and smooth the line where they meet. Returns None if a piece got lost."""
    made, points, faces = [], np.zeros((0, 3)), []
    for _, points, faces in skins:
        mesh = bpy.data.meshes.new("Join")
        mesh.from_pydata(points.tolist(), [], faces)
        made.append(bpy.data.objects.new("Join", mesh))
        bpy.context.scene.collection.objects.link(made[-1])
    first, *others = made
    every = np.concatenate([p for _, p, _ in skins])
    for solver in ("MANIFOLD", "EXACT"):
        first.modifiers.clear()
        for ob in others:
            mod = first.modifiers.new("Join", "BOOLEAN")
            mod.operation, mod.solver, mod.object = "UNION", solver, ob
        bpy.context.view_layer.update()
        points, faces, _ = _world_mesh(first)
        sides = np.sort([(a, b) for f in faces for a, b in zip(f, (*f[1:], f[0]))] or [(0, 0)], 1)
        edges, uses = np.unique(sides, axis=0, return_counts=True)
        whole = len(points) and max(np.abs(points.min(0)-every.min(0)).max(), np.abs(points.max(0)-every.max(0)).max()) < 1e-4
        if whole and (uses == 2).all():
            break
    else:
        points = None
    for ob in made:
        mesh = ob.data
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(mesh)
    if points is None:
        return None
    trees, rough = [BVHTree.FromPolygons(p.tolist(), f) for _, p, f in skins], max(size for size, *_ in skins)
    near = np.array([sum(tree.find_nearest(p, 1.8*rough)[0] is not None for tree in trees) > 1 for p in points.tolist()], float)
    near = relax(near, edges, 6, .5)
    return relax(points, edges, 24, .5*np.clip(1.5*near, 0, 1)), faces, edges


def _borders(mesh, share):
    """Give every face the color with the largest share, and cut faces along the line where two colors meet, so the line is smooth."""
    owner = share.argmax(1)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.ensure_lookup_table()
    new, old = {}, {v: int(owner[v.index]) for v in bm.verts}     # A set of vertices would come in another order each time.
    for e in [e for e in bm.edges if old[e.verts[0]] != old[e.verts[1]]]:
        a, b = e.verts
        i, j = old[a], old[b]
        here, there = share[a.index, i]-share[a.index, j], share[b.index, j]-share[b.index, i]
        new[bmesh.utils.edge_split(e, a, float(np.clip(here/max(here+there, 1e-9), .08, .92)))[1]] = True
    for f in dict.fromkeys(f for v in new for f in v.link_faces):
        on = [v for v in f.verts if v in new]
        for a, b in zip(on, on[1:]):
            face = next((x for x in a.link_faces if x in b.link_faces), None)
            if face and not any(b in e.verts for e in a.link_edges):
                bmesh.utils.face_split(face, a, b)
    for f in bm.faces:
        kinds = [old[v] for v in f.verts if v in old]
        f.material_index = max(set(kinds), key=kinds.count) if kinds else 0
    bm.to_mesh(mesh)
    bm.free()


def _segment(points, a, b):
    """Distance from each point to its own segment."""
    d = b-a
    t = np.clip(((points-a)*d).sum(-1)/np.maximum((d*d).sum(-1), 1e-12), 0, 1)
    return np.linalg.norm(points-a-t[..., None]*d, axis=-1)


def triangles(faces):
    return np.array([(f[0], f[i], f[i+1]) for f in faces for i in range(1, len(f)-1)])


def inside(points, tris, low, size, shape):
    """Which cells of a grid are on or inside a surface."""
    a, b, c = (points[tris[:, i]] for i in range(3))
    long = np.sqrt(np.maximum.reduce([((p-q)**2).sum(1) for p, q in ((a, b), (b, c), (c, a))]))
    parts = np.ceil(long/(.6*size)).astype(int).clip(1)
    shell = np.zeros(shape, bool)
    for n in np.unique(parts):
        pick = parts == n
        i, j = (g.ravel() for g in np.meshgrid(np.arange(n+1), np.arange(n+1)))
        u, v = (x[i+j <= n, None]/n for x in (i, j))
        for x, y, z in zip(*(np.array_split(p[pick], max(1, pick.sum()*len(u)//2000000)) for p in (a, b, c))):
            spots = x[:, None]*(1-u-v)+y[:, None]*u+z[:, None]*v
            shell[tuple(((spots.reshape(-1, 3)-low)/size).astype(int).T)] = True
    outside = np.zeros(shape, bool)
    outside[0, 0, 0] = True
    walls = []
    for axis in range(3):                               # The last wall before each cell, seen from both ends of every row.
        for way in (1, -1):
            s = np.moveaxis(shell, axis, 0)[::way]
            count = np.arange(1, len(s)+1, dtype=np.int16)[:, None, None]
            walls.append((axis, way, count, np.maximum.accumulate(s*count, axis=0)))
    before = 0
    while (now := np.count_nonzero(outside)) != before:  # Flood the space around the body, a whole row at a time. What stays dry is inside.
        before = now
        for axis, way, count, wall in walls:
            o = np.moveaxis(outside, axis, 0)[::way]
            o |= np.maximum.accumulate(o*count, axis=0) > wall
    return ~outside


class Field:
    """Bone weights solved through the inside of a body.

    Heat spreads from the bones through a grid of cells, so an arm resting beside the body does not
    pull it, and overlapping parts move together. Open, overlapping and separate shapes all work."""

    def __init__(self, points, faces, heads, tails, cells=26000, apart=None, thin=None):
        """thin: the bones of tails and ears, which can be slimmer than a cell, and the first bone of each: {bone: first}"""
        self.apart = apart
        self.h, self.low, self.index, self.centers, self.label, self.weights = kept.result(
            "field", (points, faces, heads, tails, cells, apart, thin), lambda: self._solve(points, faces, heads, tails, cells, apart, thin), __file__)

    def _solve(self, points, faces, heads, tails, cells, apart, thin):
        tris = triangles(faces)
        low, high = points.min(0), points.max(0)
        size = max(high-low)/40
        for _ in range(4):  # Settle on a cell size that gives about the wanted number.
            self.h, self.low = size, low-2.5*size
            shape = tuple(np.ceil((high-low)/size+5).astype(int))
            solid = inside(points, tris, self.low, size, shape)
            count = solid.sum()
            if .6*cells < count < 1.5*cells:
                break
            size *= max(.35, min(2.5, (count/cells)**(1/2.6)))
            size = max(size, (np.prod(high-low+4*size)/3e7)**(1/3))
        tree = KDTree(len(points)) if thin else None
        for i, p in enumerate(points.tolist() if tree else ()):
            tree.insert(p, i)
        if tree:
            tree.balance()
        for b in thin or ():                               # A row of cells along the bone, so that its skin never belongs to the body beside it.
            last = None
            for t in np.linspace(0, 1, max(3, ceil(np.linalg.norm(tails[b]-heads[b])/self.h*3))):
                spot = heads[b]*(1-t)+tails[b]*t
                if tree.find(spot)[2] > 1.2*self.h:
                    last = None                         # Deep inside something thick, or no skin around this bone.
                    continue
                cell = tuple(((spot-self.low)/self.h).astype(int))
                if last and last != cell:               # Cells share a face, so that heat gets through.
                    step = list(last)
                    for axis in range(3):
                        step[axis] = cell[axis]
                        solid[tuple(step)] = True
                solid[cell] = True
                last = cell
        self.index = np.full(shape, -1)
        cell = np.argwhere(solid)
        self.index[solid] = np.arange(len(cell))
        self.centers = self.low+(cell+.5)*self.h
        steps = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
        near = np.stack([self.index[tuple((cell+s).T)] for s in steps], 1)
        roots, ways = np.zeros((2, len(heads), 3))
        for b, first in (thin or {}).items():
            roots[b], ways[b] = heads[first], tails[first]-heads[first]
        weights = self._heat(near, heads, tails, apart, roots, ways)
        return self.h, self.low, self.index, self.centers, self.label, weights

    def _heat(self, near, heads, tails, apart, roots, ways):
        n, bones = len(near), len(heads)

        def gap(points, b):
            """The way from cells to bones. The body behind the root of a tail or an ear is no part of it."""
            behind = np.einsum("...i,...i", points-roots[b], ways[b]) < 0
            return _segment(points, heads[b], tails[b])*np.where(behind, 3, 1)
        label, far = np.full(n, -1), np.full(n, np.inf)
        length = np.linalg.norm(tails-heads, axis=1)
        for b in range(bones):  # Seed the cells along each bone.
            t = np.linspace(.02, .98, max(3, ceil(length[b]/self.h*2)))[:, None]
            line = heads[b]*(1-t)+tails[b]*t
            spots = ((line-self.low)/self.h).astype(int)
            inside = ((spots >= 0) & (spots < self.index.shape)).all(1)
            seeds = self.index[tuple(spots[inside].T)]
            seeds = np.unique(seeds[seeds >= 0])
            if not len(seeds):
                seeds = np.array([np.argmin(_segment(self.centers, heads[b], tails[b]))])
            d = gap(self.centers[seeds], b)
            closer = d < far[seeds]
            label[seeds[closer]], far[seeds[closer]] = b, d[closer]
        active = np.flatnonzero(label >= 0)
        while len(active):  # Hand labels to neighbors inside the body while that brings a closer bone.
            to, given = near[active].ravel(), np.repeat(label[active], 6)
            keep = to >= 0
            to, given = to[keep], given[keep]
            d = gap(self.centers[to], given)
            better = d < far[to]-1e-9
            to, given, d = to[better], given[better], d[better]
            order = np.argsort(-d)
            label[to[order]], far[to[order]] = given[order], d[order]
            active = np.unique(to)
        lost = np.flatnonzero(label < 0)  # Pieces that do not touch any bone follow the nearest one.
        if len(lost):
            all_far = np.stack([gap(self.centers[lost], b) for b in range(bones)])
            label[lost], far[lost] = all_far.argmin(0), all_far.min(0)
        if apart is not None:  # No heat passes between parts that only touch, such as two thighs or a hand on a hip.
            near = np.where((near >= 0) & ~apart[label[:, None], label[near]], near, -1)
        self.label = label
        fixed = np.zeros((n, bones), np.float32)
        fixed[np.arange(n), label] = 1
        pull = (1.6*self.h**2/np.maximum(far, .7*self.h)**2)[:, None].astype(np.float32)
        real = near >= 0
        total = real.sum(1)[:, None]+pull
        w = np.vstack((fixed, np.zeros((1, bones), np.float32)))  # Row -1 stands in for missing neighbors.
        for _ in range(90):
            fresh = fixed*pull
            for k in range(6):
                fresh += w[near[:, k]]
            fresh /= total
            change = np.abs(fresh-w[:n]).max()
            w[:n] = fresh
            if change < .002:
                break
        return w[:n]

    def _side(self, points, normals):
        """The bone just under the skin, which tells two touching parts apart."""
        best, found = np.full(len(points), -1), np.zeros(len(points), bool)
        for deep in (.9, .5, 1.4, .1):
            cell = ((points-normals*deep*self.h-self.low)/self.h).astype(int)
            i = self.index[tuple(np.clip(cell, 0, np.array(self.index.shape)-1).T)]
            new = ~found & (i >= 0)
            best[new], found = self.label[i[new]], found | new
        return best

    def at(self, points, normals=None):
        """Weights for points on or near the body."""
        side = self._side(points, normals) if normals is not None and self.apart is not None else None
        spot = (points-self.low)/self.h-.5
        base = np.floor(spot).astype(int)
        part = spot-base
        top = np.array(self.index.shape)-1
        out, total = np.zeros((len(points), self.weights.shape[1])), np.zeros(len(points))
        for corner in np.ndindex(2, 2, 2):
            i = self.index[tuple(np.clip(base+corner, 0, top).T)]
            share = np.where(np.array(corner), part, 1-part).prod(1)*(i >= 0)
            if side is not None:
                share[(side >= 0) & self.apart[side, self.label[i]]] = 0
            out += share[:, None]*self.weights[i]
            total += share
        for i in np.flatnonzero(total < 1e-6):
            out[i], total[i] = self.weights[((self.centers-points[i])**2).sum(1).argmin()], 1
        return out/total[:, None]


def _pieces(n, edges):
    """Number each connected piece of a mesh."""
    label = np.arange(n)
    if len(edges):
        a, b = edges.T
        while True:
            low = np.minimum(label[a], label[b])
            old = label.copy()
            np.minimum.at(label, a, low)
            np.minimum.at(label, b, low)
            label = label[label]
            if (label == old).all():
                break
    return np.unique(label, return_inverse=True)[1]


def _cover(points, center):
    """How much of the way around a center a set of points reaches, from 0 to 1."""
    turn = np.arctan2(points[:, 1]-center[1], points[:, 0]-center[0])
    return len(np.unique((turn/(2*pi)*24).astype(int) % 24))/24


def rings(points, tris, piece, lines, levels):
    """Slice a surface at some heights and tell which lines its outline runs around there. Lines are points from
    top to bottom. Returns a column for each line, and which points lie near a slice."""
    return kept.result("rings", (points, tris, piece, list(map(np.asarray, lines)), np.asarray(levels)), lambda: _rings(points, tris, piece, lines, levels), __file__)


def _rings(points, tris, piece, lines, levels):
    out, found = np.zeros((len(points), len(lines)), bool), np.zeros(len(points), bool)
    sides = np.sort(np.concatenate((tris[:, :2], tris[:, 1:], tris[:, ::2])), 1)
    keys, side = np.unique(sides[:, 0].astype(np.int64)*len(points)+sides[:, 1], return_inverse=True)
    a, b = np.divmod(keys, len(points))
    side = side.ravel().reshape(3, -1).T                # The three sides of each triangle.
    nearest = np.abs(points[:, 2][:, None]-np.array(levels)).argmin(1)
    for k, level in enumerate(levels):
        za, zb = points[a, 2]-level, points[b, 2]-level
        cut = (za < 0) != (zb < 0)
        if not cut.any():
            continue
        nodes = np.flatnonzero(cut)
        spots = points[a[nodes]]+(points[b[nodes]]-points[a[nodes]])*(za[nodes]/(za[nodes]-zb[nodes]))[:, None]
        number = np.full(len(keys), -1)
        number[nodes] = np.arange(len(nodes))
        hit = cut[side]
        joins = number[side[hit.sum(1) == 2][hit[hit.sum(1) == 2]].reshape(-1, 2)]
        curve = _pieces(len(nodes), joins)
        centers = [np.array([np.interp(level, line[::-1, 2], line[::-1, i]) for i in (0, 1)]) for line in lines]
        steps = np.linspace(0, 1, 7)[:, None, None]
        dense = spots[joins[:, 0]]*(1-steps)+spots[joins[:, 1]]*steps
        around, real = np.zeros((curve.max()+1, len(lines)), bool), np.zeros(curve.max()+1, bool)
        for c in range(len(around)):
            at = dense[:, curve[joins[:, 0]] == c].reshape(-1, 3)
            if len(at):
                around[c], real[c] = [_cover(at, center) > .75 for center in centers], True
        near = np.flatnonzero(nearest == k)
        for part in np.array_split(near, len(near)*len(nodes)//4000000+1):
            far = ((points[part, None]-spots[None])**2).sum(2)+1e6*(piece[part, None] != piece[a[nodes]][None])
            own = curve[far.argmin(1)]
            found[part] = real[own] & (far.min(1) < 1e6)
            out[part] = around[own] & found[part, None]
    return out, found


def drapes(points, tris, piece, legs, levels):
    """Which points belong to cloth that hangs around the legs. A trouser leg wraps one leg, a skirt wraps
    both and a coat tail wraps none. Legs are lines of points from hip to foot."""
    around, found = rings(points, tris, piece, legs, levels)
    return (found & (around.sum(1) != 1)).astype(float)


def _root(label, k):
    while label[k] != k:
        k = label[k]
    return k


def _touching(at, parts, limit):
    """Join small parts that touch, as long as the result stays small."""
    label = list(range(len(parts)))
    boxes = [(at[own].min(0), at[own].max(0)) for own in parts]
    if len(parts) > 1:
        points, owner = np.concatenate([at[own] for own in parts]), np.repeat(label, [len(own) for own in parts])
        cell = .06*limit
        for shift in np.ndindex(2, 2, 2):
            cells = np.unique(np.column_stack((np.floor(points/cell+np.array(shift)/2).astype(int), owner)), axis=0)
            same = (cells[1:, :3] == cells[:-1, :3]).all(1)
            for a, b in cells[:, 3][np.flatnonzero(same)[:, None]+[0, 1]].tolist():
                a, b = _root(label, a), _root(label, b)
                low, high = np.minimum(boxes[a][0], boxes[b][0]), np.maximum(boxes[a][1], boxes[b][1])
                if a != b and max(high-low) < limit:
                    label[b], boxes[a] = a, (low, high)
    groups = {}
    for k, own in enumerate(parts):
        groups.setdefault(_root(label, k), []).append(own)
    return [np.concatenate(own) for own in groups.values()]


# Posing

class Keyed:
    """Turns world positions and rotations into bone keys. Shared by Human and Rig."""

    def _rest(self, rig, joints, moving):
        self.rig, self.joints, self.moving = rig, joints, set(moving)
        self.rest = {n: rig.data.bones[n].matrix_local.copy() for n in joints}
        self.local_inv = {n: m.inverted() @ (self.rest[joints[n][0]] if joints[n][0] else Matrix.Identity(4))
                          for n, m in self.rest.items()}
        self.aim = {n: m.to_3x3() for n, m in self.rest.items()}
        self.previous, self.posed = {}, {}

    def where(self, part="eyes", frame=None):
        """The world point of a part on a frame that has been posed, or in the last pose: "eyes" for the middle of the face, a limb such as
        "arm.L" for its hand or foot, or any bone for its joint. Aim cameras, lights and gazes of others at it."""
        if frame not in self.posed:
            raise ValueError(f"Pose frame {frame} first" if self.posed else "Pose the figure first")
        tr, start = self.posed[frame], None
        if part == "eyes" and part not in self.joints:
            pair = [self.joints[n][1] for n in ("eye.L", "eye.R") if n in self.joints]
            part, start = "head", sum(pair, Vector())/2 if pair else (self.joints["head"][1]+self.joints["head"][2])/2 if "head" in self.joints else None
        limb = getattr(self, "limbs", {}).get(part)
        part = limb["bones"][2] if limb else part
        if part not in tr:
            raise ValueError(f"There is no {part}. Choose eyes or one of {', '.join([*getattr(self, 'limbs', {}), *tr])}")
        point, turned = tr[part]
        return point+turned @ (start-self.joints[part][1]) if start else point.copy()

    def _apply(self, frame, tr, only=None):
        self.posed[frame] = self.posed[None] = tr
        world = {}
        for key, (point, turned) in tr.items():
            parent = self.joints[key][0]
            world[key] = Matrix.Translation(point) @ (turned @ self.aim[key]).to_4x4()
            if only is not None and key not in only:
                continue
            local = world[parent].inverted() @ world[key] if parent else world[key]
            m = self.local_inv[key] @ local
            b = self.rig.pose.bones[key]
            q = m.to_quaternion()
            if key in self.previous and q.dot(self.previous[key]) < 0:
                q.negate()
            self.previous[key] = q
            b.rotation_mode = "QUATERNION"
            b.rotation_quaternion = q
            if key in self.moving:
                b.location = m.to_translation()
            if key == "eyes":
                b.scale = m.to_scale()
            if frame is not None:
                b.keyframe_insert("rotation_quaternion", frame=frame, group=key)
                if key in self.moving:
                    b.keyframe_insert("location", frame=frame, group=key)
                if key == "eyes":
                    b.keyframe_insert("scale", frame=frame, group=key)

    def _curves(self, ad=None):
        """All animation curves of the skeleton, or of other animation data."""
        ad = ad or self.rig.animation_data
        for layer in ad.action.layers if ad and ad.action else ():
            for strip in layer.strips:
                bag = strip.channelbag(ad.action_slot)
                yield from bag.fcurves if bag else ()

    def finish(self):
        """Use linear interpolation for densely baked motion."""
        for fc in self._curves():
            for pt in fc.keyframe_points:
                pt.interpolation = "LINEAR"
            fc.update()
        self.scene.frame_set(self.scene.frame_start)
        return self


# Where a person's elbow goes for a hand that is somewhere: hand and elbow seen from the shoulder, in arm lengths. x is out, -y is forward.
ELBOWS = np.array([((.10, 0, -.95), (0, 1, -1)), ((0, -.80, 0), (.5, .25, -1)), ((.80, 0, 0), (.5, .25, -1)), ((0, -.10, .95), (1, .25, -1)),
                   ((.50, 0, -.60), (.2, .8, -1)), ((0, -.60, -.60), (.3, .6, -1)), ((0, -.60, .60), (.8, .25, -1)), ((.50, 0, .60), (.8, .25, -1)),
                   ((-.20, -.40, -.35), (.7, .5, -.6)), ((-.25, -.30, -.10), (.7, -.1, -.7)), ((-.45, -.55, 0), (.3, -.2, -1)),
                   ((-.55, -.12, .07), (-.3, -.8, -.55)), ((-.60, -.25, -.25), (-.2, -.75, -.6)),
                   ((-.22, -.27, .23), (.4, -.6, -.7)), ((-.23, -.30, .36), (.5, -.6, -.6)), ((-.20, -.14, .22), (.3, -.8, -.5)),
                   ((-.17, -.17, .37), (.55, -.8, -.2)), ((-.12, -.02, .36), (.65, -.75, 0)), ((-.22, -.16, .58), (.9, -.4, .1)),
                   ((-.20, .10, .27), (1, -.3, .4)), ((-.05, .12, -.70), (.6, .8, -.2)), ((-.22, .16, -.62), (.6, .8, -.2))])


def _elbow(hand, side):
    """The way an elbow points, blended from the closest rows of ELBOWS so that it never jumps."""
    far = ((ELBOWS[:, 0]-(hand.x*side, hand.y, hand.z))**2).sum(1)
    w = -far/(2*np.where(ELBOWS[:, 0, 2] > .06, .11, .2)**2)   # Close to the face a little makes a difference.
    w = np.exp(w-w.max())
    x, y, z = (ELBOWS[:, 1]/np.linalg.norm(ELBOWS[:, 1], axis=1, keepdims=True)*w[:, None]).sum(0)
    return V((x*side, y, z)).normalized()


class Rig(Keyed):
    """A skeleton bound to finished meshes. Model first, in the pose the plan describes, then bind.

    Small separate pieces such as eyes, teeth and buttons stay rigid. Name other rigid parts in hard as
    {object: bone}. All parts keep their materials and stay separate, editable objects."""
    lively = 1.                                         # How much alive() moves the body.

    def __init__(self, name, scene, plan, parts=(), hard=None):
        if scene != bpy.context.scene:
            raise ValueError("Make the supplied scene active first.")
        roots = [n for n, (parent, *_) in plan.items() if parent is None]
        if len(roots) != 1:
            raise ValueError(f"The plan needs exactly one bone without a parent. Found: {', '.join(roots) or 'none'}")
        legs = [n for n, spec in plan.limbs.items() if spec["planted"]]
        for leg in legs if len(legs) == 2 else ():
            plan.sole(leg)
        self.scene, self.plan, self.root, self.misses, self.pushed, self.ways, self.carried = scene, plan, roots[0], [], {}, {}, []
        self.held_things, self.handled = {}, []
        self.held, self.recorded = {}, set()
        self.limbs = {n: dict(spec) for n, spec in plan.limbs.items()}
        self.curl = {}
        arm = bpy.data.armatures.new(name+" • skeleton")
        rig = bpy.data.objects.new(name+" • rig", arm)
        scene.collection.objects.link(rig)
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for n, (parent, a, b) in plan.items():
            bone = arm.edit_bones.new(n)
            bone.head, bone.tail = a, b
            if parent:
                bone.parent = arm.edit_bones[parent]
            bone.align_roll(-V((0, 1, 0)) if abs((b-a).normalized().y) < .9 else Z)
        bpy.ops.object.mode_set(mode="OBJECT")
        arm.display_type = "STICK"
        self._rest(rig, dict(plan), [self.root])
        # Which way each limb bends, for the pose test.
        for limb in plan.limbs.values():
            upper, lower, end = limb["bones"]
            a, b, c = self.joints[upper][1], self.joints[lower][1], self.joints[end][1]
            rig.pose.bones[lower]["bend_axis"] = list((c-a).cross(limb["bend"]).normalized())
        self.modeled = dict(self.aim), {n: (spec["bend"], spec.get("palm")) for n, spec in self.limbs.items()}
        if plan.stance or plan.fingers:
            self._stand()
        feet = [self.joints[s["bones"][2]][1].z for s in plan.limbs.values() if s["planted"]]
        if feet:
            rig["Sole height"] = feet[0]  # Lets the motion check measure foot slip.
        self.parts = []
        if parts:
            self.bind(parts, hard)
            self._lower_arms()

    def _lower_arms(self):
        """Characters are modeled with their arms held out, but nobody stands like that. Let human arms hang beside the body."""
        import autorig
        plan, held = self.plan, []
        for arm, spec in plan.limbs.items():
            a, _, c = (plan[n][1] for n in spec["bones"])
            if "palm" in spec and not plan.stance and degrees((c-a).angle(-Z)) > 18:
                held.append((arm, spec, a, degrees((c-a).angle(-Z))))
        if not held:
            return
        self._shell()
        for arm, spec, a, wide in held if self.shell else ():
            points, _, along, _ = self.shell["arms"][arm]
            b, c = (plan[n][1] for n in spec["bones"][1:])
            skin, own, s = self.shell["body"][0], (along > 1.2) & (along < 1.8), 1 if a.x >= 0 else -1
            skin = skin[(skin[:, 0]*s > 0) & (skin[:, 2] < a.z-.35*(c-a).length)]
            thick = float(np.median(_segment(points[own], np.array(b), np.array(c)))) if own.sum() > 8 else .035*self.shell["size"]
            if len(skin) and autorig.hang(plan, arm, skin, thick/self.shell["size"], self.shell["size"], int(min(wide, 60))):
                autorig.face_thigh(plan, arm)
            else:                                       # No room. It stays as it was modeled.
                for bone in spec["bones"]:
                    plan.stance.pop(bone, None)
        del self.shell
        if plan.stance:
            self._stand()

    def _gather(self, arm):
        """Hands are modeled with the fingers spread. At rest they lie side by side and the thumb lies closer: degrees around the palm for each."""
        chains, palm = {c: self.plan.chains[c] for c in self.plan.fingers[arm]}, self.modeled[1][arm][1]
        if len(chains) < 4 or palm is None:
            return {}
        wrist, palm = self.plan[self.limbs[arm]["bones"][2]][1], palm.normalized()
        flat = lambda v: (v-palm*v.dot(palm)).normalized()
        ways = {c: flat(self.plan[links[-1]][2]-self.plan[links[0]][1]) for c, links in chains.items()}
        thumb = min(chains, key=lambda c: (self.plan[chains[c][0]][1]-wrist).length)
        ahead = flat(sum((way for c, way in ways.items() if c != thumb), V()))
        off = {c: degrees(atan2(ahead.cross(way).dot(palm), ahead.dot(way))) for c, way in ways.items()}
        return {chains[c][0]: -(.40 if c == thumb else .72)*angle for c, angle in off.items() if abs(angle) < 80}

    def _stand(self):
        """Pose from the standing pose from here on, so angles mean the same for every model."""
        turned, joints, curl = {}, {}, {}
        aims, ways = self.modeled
        near = {arm: self._gather(arm) for arm in self.plan.fingers}
        for arm, digits in self.plan.fingers.items():
            for chain, digit in digits.items():
                for bone, (_, add, _) in zip(self.plan.chains[chain], digit["bends"]):
                    curl[bone] = Matrix.Rotation(radians(add), 3, digit["axis"])
                    if bone in near[arm]:
                        curl[bone] = Matrix.Rotation(radians(near[arm][bone]), 3, ways[arm][1]) @ curl[bone]
        for name, (parent, a, b) in self.plan.items():
            above = turned.get(parent, Matrix.Identity(3))
            turned[name] = self.plan.stance.get(name) or above @ curl.get(name, Matrix.Identity(3))
            start = joints[parent][1]+above @ (a-self.plan[parent][1]) if parent else a
            joints[name] = parent, start, start+turned[name] @ (b-a)
            self.aim[name] = turned[name] @ aims[name]
        self.joints = joints
        for limb, spec in self.limbs.items():
            spec["bend"] = turned[spec["bones"][0]] @ ways[limb][0]
            if "palm" in spec:
                spec["palm"] = turned[spec["bones"][2]] @ ways[limb][1]
        self.curl = {arm: {bone: (turned[self.plan[self.plan.chains[chain][0]][0]] @ digit["axis"], has+add, full)
                           for chain, digit in digits.items() for bone, (has, add, full) in zip(self.plan.chains[chain], digit["bends"])}
                     for arm, digits in self.plan.fingers.items()}
        self.fan = {arm: {bone: (self.limbs[arm]["palm"], -angle) for bone, angle in roots.items()} for arm, roots in near.items()}

    def add(self, name, parent, start, end):
        """Add a bone to the finished skeleton, in the pose of the plan."""
        a, b, above = V(start), V(end), self.aim[parent] @ self.rest[parent].to_3x3().inverted()
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")
        self.rig.select_set(True)
        bpy.context.view_layer.objects.active = self.rig
        bpy.ops.object.mode_set(mode="EDIT")
        bone = self.rig.data.edit_bones.new(name)
        bone.head, bone.tail, bone.parent = a, b, self.rig.data.edit_bones[parent]
        bpy.ops.object.mode_set(mode="OBJECT")
        self.plan.bone(name, parent, a, b)
        at = self.joints[parent][1]+above @ (a-self.plan[parent][1])
        self.joints[name] = parent, at, at+above @ (b-a)
        self.rest[name] = self.rig.data.bones[name].matrix_local.copy()
        self.local_inv[name], self.aim[name] = self.rest[name].inverted() @ self.rest[parent], above @ self.rest[name].to_3x3()

    def attach(self, ob, bone="head", place=None):
        """Fix any object to a bone, such as glasses, a lamp or an empty. It keeps the place that it has beside the model as you built it."""
        if bone not in self.joints:
            raise ValueError(f"No bone called {bone}. Bones: {', '.join(self.joints)}")
        bpy.context.view_layer.update()
        place, b = (ob.matrix_world.copy() if place is None else place), self.rig.data.bones[bone]
        ob.parent, ob.parent_type, ob.parent_bone = self.rig, "BONE", bone
        ob.matrix_parent_inverse = (self.rig.matrix_world @ b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
        ob.matrix_basis = place
        return ob

    def bind(self, parts, hard=None):
        """Attach meshes with smooth weights."""
        hard = {(k if isinstance(k, str) else k.name): v for k, v in (hard or {}).items()}
        for bone in hard.values():
            if bone not in self.joints:
                raise ValueError(f"No bone called {bone}. Bones: {', '.join(self.joints)}")
        bpy.context.view_layer.update()
        soft, points, faces = [], [], []
        for ob in parts:
            if ob.type != "MESH":
                raise ValueError(f"{ob.name} is a {ob.type.lower()}. Convert it to a mesh first.")
            if any(m.type == "ARMATURE" for m in ob.modifiers):
                raise ValueError(f"{ob.name} already has a skeleton")
            if ob.data.users > 1:
                ob.data = ob.data.copy()
            mesh = ob.data
            m = np.array(ob.matrix_world)
            at = _mesh_points(mesh, "co", mesh.vertices, 3) @ m[:3, :3].T+m[:3, 3]
            if ob.name not in hard and len(mesh.polygons):
                soft.append((ob, at))
                start = sum(map(len, points))
                faces += [tuple(start+i for i in f.vertices) for f in mesh.polygons]
                points.append(at)
            elif ob.name not in hard:
                raise ValueError(f"{ob.name} has no faces")
        names = list(self.joints)
        if soft:
            heads, tails = (np.array([self.plan[n][i] for n in names]) for i in (1, 2))
            whole = np.concatenate(points)
            loops = {names.index(n): names.index(links[0]) for chain, links in self.plan.chains.items()
                     if not any(chain in own for own in self.plan.fingers.values()) for n in links}
            ribs = [(names.index(n), *ends) for n, *ends in self.plan.ribs or self._flanks(whole, faces)]
            field = Field(whole, faces, *(np.array([*ends, *(rib[i] for rib in ribs)]) for i, ends in ((1, heads), (2, tails))),
                          apart=self._apart([*names, *(names[rib[0]] for rib in ribs)]),
                          thin=loops)
            for extra, (bone, *_) in enumerate(ribs, len(names)):
                field.weights[:, bone] += field.weights[:, extra]
            field.weights = field.weights[:, :len(names)]
            small = .11*max(np.ptp(whole, axis=0))
            hands = self._hands(whole, faces, field, names, heads, tails)
            moving = [i for i, n in enumerate(names) if any(n in bones for bones in self.curl.values())
                      or any(n == spec.get("toes") for spec in self.limbs.values())]

            arms = {spec["bones"][0] for spec in self.limbs.values() if "palm" in spec}
            for n in names:                             # Parents come first, so this reaches every finger.
                if self.plan[n][0] in arms:
                    arms.add(n)
            arms = [i for i, n in enumerate(names) if n in arms]
            head = names.index("head") if arms and "head" in names else None
            hair, covers = [], []

            def weigh(points, face=True, normals=None):
                """Fingers lie so close together that hands get a finer grid of their own."""
                w = field.at(points, normals)
                for family, fine in hands:
                    total = w[:, family].sum(1)
                    own = total > .02
                    if own.any():
                        share = fine.at(points[own])
                        wrist, tip = heads[family[0]], tails[family[0]]     # Fingers do not pull a cuff or a bracer.
                        along = (points[own]-wrist) @ (tip-wrist)/((tip-wrist) @ (tip-wrist))
                        share[:, 1:] *= np.clip((along-.05)/.2, 0, 1)[:, None]
                        share[:, 0] += 1-share.sum(1)
                        w[np.ix_(own, family)] = total[own, None]*share
                if head is not None and face:  # A face is stiff. Only the neck bends.
                    has = w[:, head].copy()
                    full = np.clip((has-.15)/.4, 0, 1)
                    full = full*full*(3-2*full)
                    w *= ((1-full)/np.maximum(1-has, 1e-6))[:, None]
                    w[:, head] = full
                return w
        skins = []
        for ob, at in soft:
            # Imported models repeat points along texture seams. Treat each spot as one point so seams stay closed.
            tris = triangles([tuple(f.vertices) for f in ob.data.polygons])
            spots, same = np.unique(np.round(at/(1e-5*max(np.ptp(whole, axis=0)))).astype(int), axis=0, return_inverse=True)
            same, first = same.ravel(), np.unique(same, return_index=True)[1]
            split = len(spots) < len(at)
            edges = _mesh_points(ob.data, "vertices", ob.data.edges, 2, int)
            edges = np.unique(np.sort(same[edges], 1), axis=0) if split and len(edges) else edges
            skins.append((ob, at, tris, same, first, split, edges, _pieces(len(spots) if split else len(at), edges)))
        sides = self._sides([(at[first], same[tris], piece) if split else (at, tris, piece) for _, at, tris, same, first, split, _, piece in skins])
        for ob, at, tris, same, first, split, edges, piece in skins:
            w = weigh(at, normals=_normals(at, tris))
            if split:
                full, at, w, tris = at, at[first], w[first], same[tris]
            if sides:
                w = sides(w, at, tris, piece)
            if len(edges):
                w = self._soften(relax(w, edges, 2, .5), at, edges, names)
            w = self._drape(w, at, self._hanging(at, tris, edges, piece, w[:, [*arms, *loops]].sum(1)), names)
            loose = np.zeros(len(at))
            if piece.max() or len(soft) > 1:
                order, stiff = np.argsort(piece, kind="stable"), []
                for own in np.split(order, np.flatnonzero(np.diff(piece[order]))+1):
                    if max(np.ptp(at[own], axis=0)) < (.22*small if w[own][:, moving].sum(1).max() > .3 else small):
                        stiff.append(own)
                    elif head is not None and w[own][:, head].max() > .8 and w[own][:, arms].sum(1).max() < .8:
                        # Long hair hangs from the head. An arm beside it does not pull it.
                        free = weigh(at[own], face=False)
                        free[:, arms] = 0
                        free[:, head] += 1e-4
                        free /= np.maximum(free.sum(1, keepdims=True), 1e-6)
                        hangs = 1-free[:, [head, names.index("neck")] if "neck" in names else [head]].sum(1)
                        if hangs.mean() > .15:
                            w[own], loose[own] = free, 1-free[:, head]
                        else:
                            w[np.ix_(own, arms)] = 0
                            w[own] /= np.maximum(w[own].sum(1, keepdims=True), 1e-6)
                for own in _touching(at, stiff, small):  # A flower and its leaves stay together.
                    middle = at[own].mean(0)[None]
                    w[own] = (sides(weigh(middle), middle) if sides else weigh(middle))[0]
            if arms and w[:, arms].sum(1).max() > .5:
                covers.append(ob)
            elif loose.max() > .1:
                hair.append((ob, relax(loose[:, None], edges, 2, .5)[same if split else slice(None), 0]))
            if split:
                at, w = full, w[same]
            self.weigh(ob, w)
        for ob in parts:
            if ob.name in hard:
                group = ob.vertex_groups.get(hard[ob.name]) or ob.vertex_groups.new(name=hard[ob.name])
                group.add(range(len(ob.data.vertices)), 1., "REPLACE")
                self._attach(ob)
        if soft:
            for ob, loose in hair:
                self._clear(ob, loose, covers, .03*small)
        return self

    def _flanks(self, points, faces):
        """Lines inside the sides of the body, up to the armpits. They keep the flanks of a wide body in place when an arm goes up."""
        out, tree = [], None
        for spec in self.limbs.values():
            if "palm" not in spec:
                continue
            a, _, c = (self.plan[n][1] for n in spec["bones"])
            trunk = [n for n in self._above(spec["bones"][0]) if n not in spec["bones"]][1:][::-1]
            line = [self.plan[n][1] for n in trunk]+[self.plan[trunk[-1]][2]] if trunk else []
            if len(line) < 3 or any(q.z <= p.z for p, q in zip(line, line[1:])):
                continue
            tree = tree or BVHTree.FromPolygons(points.tolist(), faces)
            s, heights = 1 if a.x >= 0 else -1, [p.z for p in line]
            side, last = [], 0.
            for z in np.linspace(heights[0], a.z-.12*(c-a).length, 9):
                middle = V((*(np.interp(z, heights, [p[i] for p in line]) for i in (0, 1)), z))
                hit = tree.ray_cast(middle, V((s, 0, 0)))[0]
                wide = abs(hit.x-middle.x) if hit else 0.
                if not wide or last and wide > 1.3*last and wide > abs(a.x-middle.x):
                    break                               # Here the arm begins.
                side.append(middle+V((.75*s*wide, 0, 0)))
                last = wide
            for p, q in zip(side, side[1:]):
                out.append((next(n for n in reversed(trunk) if self.plan[n][1].z <= (p.z+q.z)/2 or n == trunk[0]), p, q))
        return out+self._paunch(points, faces)

    def _paunch(self, points, faces):
        """Lines inside a big belly that hangs over the legs. Without them the thighs would take it along at every step."""
        legs = [spec["bones"] for spec in self.limbs.values() if spec["planted"] and "palm" not in spec]
        if len(legs) != 2 or "head" not in self.plan:
            return []
        hips, long = [self.plan[b[0]][1] for b in legs], min(self.leg_length(n) for n, spec in self.limbs.items() if spec["planted"])
        middle, apart = (hips[0]+hips[1])/2, abs(hips[0].x-hips[1].x)
        trunk = [n for n in self._above(legs[0][0]) if n != legs[0][0]][:1]
        trunk += [n for n in ("spine", "chest") if n in self.plan]
        tree, out = BVHTree.FromPolygons(points.tolist(), faces), []
        ahead = tree.ray_cast(V((0, middle.y, middle.z)), V((0, -1, 0)))[3] or 0.
        if ahead < .45*long:                            # A slim body.
            return []
        floor = tree.ray_cast(V((0, middle.y-.5*ahead, middle.z)), V((0, 0, -1)))[3] or 0.
        low, top = middle.z-max(0., floor-.35*ahead), self.plan[trunk[-1]][1].z
        for x in (-.6*apart, 0, .6*apart):
            line = []
            for z in np.linspace(low, top, 6):
                far = tree.ray_cast(V((x, middle.y, z)), V((0, -1, 0)))[3]
                if far:
                    line.append(V((x, middle.y-max(.3*far, far-.30*ahead), z)))
            for p, q in zip(line, line[1:]):
                out.append((next(n for n in reversed(trunk) if self.plan[n][1].z <= (p.z+q.z)/2 or n == trunk[0]), p, q))
        return out

    def weigh(self, ob, w):
        """Attach a mesh with known weights, one column for each bone of the plan."""
        names = list(self.joints)
        keep = np.argsort(-w, 1, kind="stable")[:, :5]  # Four bones per vertex, which every engine supports.
        top = np.take_along_axis(w, keep, 1)
        if top.shape[1] == 5:  # Fade the rest out instead of cutting them off, which would leave a crease.
            keep, top = keep[:, :4], top[:, :4]-np.maximum(top[:, 4:], .01)
        top[top < 0] = 0
        top[:, 0] += 1e-6
        top /= top.sum(1, keepdims=True)
        groups = {}
        for column in range(top.shape[1]):
            for bone in np.unique(keep[:, column]):
                group = groups.get(bone) or groups.setdefault(bone, ob.vertex_groups.get(names[bone]) or ob.vertex_groups.new(name=names[bone]))
                for i in np.flatnonzero((keep[:, column] == bone) & (top[:, column] > 0)).tolist():
                    group.add((i,), float(top[i, column]), "REPLACE")
        self._attach(ob)

    def _soften(self, w, at, edges, names, most=1.6):
        """Even out weights where the skin would tear when a joint bends: in tight armpits, at thin ears and between thighs."""
        below = np.array([[top in above for top in names] for above in map(self._above, names)], np.float32)
        joints = np.array([self.plan[n][1] for n in names])
        return kept.result("soften", (w, at, edges, below, joints, most), lambda: self._soft(w.copy(), at, edges, below, joints, most), __file__)

    @staticmethod
    def _soft(w, at, edges, below, joints, most):
        a, b = edges.T
        long = np.linalg.norm(at[a]-at[b], axis=1)
        lever = .85/np.maximum(long, .1*np.median(long))
        for _ in range(24):
            whole, steep = w.astype(np.float32) @ below, np.zeros(len(edges))      # How much each joint and all behind it move a point.
            for k in np.flatnonzero(whole.max(0) > whole.min(0)+.01):
                jump = np.abs(whole[a, k]-whole[b, k])*lever
                some = np.flatnonzero(jump*np.ptp(at, axis=0).sum() > most)
                steep[some] = np.maximum(steep[some], jump[some]*np.linalg.norm(at[a[some]]-joints[k], axis=1))
            if steep.max() <= most:
                break
            near = np.zeros(len(w), bool)
            near[edges[steep > most].ravel()] = True
            core = near.copy()
            for _ in range(3):
                near[edges[near[edges].any(1)].ravel()] = True
            own = np.flatnonzero(near)
            number = np.full(len(w), -1)
            number[own] = np.arange(len(own))
            inner = number[edges[near[edges].all(1)]]
            loose = relax(core[own, None].astype(float), inner, 3, .6)[:, 0]
            rim = np.zeros(len(own), bool)              # What borders on the rest stays as it is.
            rim[number[edges[near[edges].sum(1) == 1]].max(1)] = True
            used = np.flatnonzero(w[own].max(0) > 0)
            w[np.ix_(own, used)] = relax(w[np.ix_(own, used)], inner, 6, .6*np.minimum(1, 4*loose)*~rim)
        return w

    def _sides(self, soft):
        """Tell arms from the side of the body they hang against. What runs around an arm belongs to it, and what runs
        around the spine does not follow it. Returns a function that corrects the weights of a mesh, or None."""
        arms = [spec["bones"] for spec in self.limbs.values() if "palm" in spec]
        trunk = [n for n in ("neck", "chest", "spine", self.root) if n in self.plan]
        if len(arms) != 2 or len(trunk) < 3:
            return None
        lines = [np.array([self.plan[n][1] for n in bones]+[self.plan[bones[2]][2]]) for bones in arms]
        spine = np.array([self.plan[n][1] for n in trunk])
        top, low = min(line[0][2] for line in lines), max(max(line[-1][2] for line in lines), spine[-1][2])
        size = np.linalg.norm(lines[0][0]-lines[0][2])
        if top-low < .4*size or any((np.diff(line[:, 2]) >= 0).any() for line in (*lines, spine)):
            return None                                 # The arms are held out.
        names, levels = list(self.joints), np.linspace(low, top, 22)[:-1]
        family = [[i for i, n in enumerate(names) if bones[0] in self._above(n)] for bones in arms]
        rest = [i for i in range(len(names)) if i not in family[0]+family[1]]

        def owners(at, tris, piece):
            around, found = rings(at, tris, piece, [*lines, spine], levels)
            found &= at[:, 2] > low
            return [found & around[:, k] & (around.sum(1) == 1) for k in range(3)]
        # The armhole runs up the gap between body and arm to the armpit, where the outlines meet, and on to the shoulder.
        gaps = [[], []]
        for at, tris, piece in soft:
            *sleeves, body = owners(at, tris, piece)
            nearest = np.abs(at[:, 2][:, None]-levels).argmin(1)
            for k, own in enumerate(sleeves):
                wide = np.abs(at[:, 0]-spine[0][0])
                side = body & ((at[:, 0] > spine[0][0]) == (lines[k][0][0] > spine[0][0]))
                if own.any() and side.any() and len(np.unique(nearest[own & np.isin(nearest, nearest[side])])) > len(gaps[k]):
                    gaps[k] = [(levels[i], (wide[side & (nearest == i)].max()+wide[own & (nearest == i)].min())/2)
                               for i in range(len(levels)) if (side & (nearest == i)).any() and (own & (nearest == i)).any()]
        if min(map(len, gaps)) < 2 or min(gap[-1][0] for gap in gaps) < low+.1*size:
            return None

        def correct(w, at, tris=None, piece=None):
            out = w.copy()

            def move(own, keep, bones, amount):
                """Give points to some bones. What the others lose goes to the nearest of these."""
                if own.any():
                    far = np.stack([_segment(at[own], np.array(self.plan[n][1]), np.array(self.plan[n][2])) for n in bones], 1)
                    near = 1/np.maximum(far, 1e-6)**4
                    new = np.zeros((own.sum(), len(names)))
                    new[:, keep] = out[np.ix_(own, keep)]
                    new[:, [names.index(n) for n in bones]] += (1-new.sum(1))[:, None]*near/near.sum(1, keepdims=True)
                    out[own] = out[own]*(1-amount[own, None])+new*amount[own, None]
            *sleeves, body = [np.zeros(len(at), bool)]*3 if tris is None else owners(at, tris, piece)
            for line, gap, bones, own, mine in zip(lines, gaps, arms, sleeves, family):
                pit, joint = gap[-1][0], line[0]
                high, wide = np.array([*gap, (max(joint[2], pit+.02*size), max(gap[-1][1], abs(joint[0]-spine[0][0])+.09*size))]).T
                here = ((at[:, 0] > spine[0][0]) == (joint[0] > spine[0][0])) & ((at[:, 2] > line[1][2]) | body) & ~own
                fade = np.clip((pit-at[:, 2])/(.13*size), 0, 1)
                fade = fade*fade*(3-2*fade)
                soft = np.interp(at[:, 2], (pit-.13*size, pit, joint[2]), (.012*size, .035*size, .12*size))
                most = np.clip((np.abs(at[:, 0]-spine[0][0])-np.interp(at[:, 2], high, wide))/(2*soft)+.5, 0, 1)
                most = np.where(body & (at[:, 2] < pit), np.minimum(most, .5*(1-fade)), most)
                most = most*most*(3-2*most)
                share, blade = out[:, mine].sum(1), self.plan[bones[0]][0]
                over = share > most
                move(here & over, rest, trunk if blade in trunk else [*trunk, blade], np.where(over, 1-most/np.maximum(share, 1e-6), 0))
                move(own, mine, bones[:2], fade)
            return out
        return correct

    def _above(self, name):
        """A bone and everything it hangs from."""
        out = []
        while name:
            out.append(name)
            name = self.plan[name][0]
        return out

    def _legs(self):
        """The bones of two legs, their lines from hip to ankle and the middle of the hips and ankles."""
        legs = [spec["bones"] for spec in self.limbs.values() if spec["planted"]]
        lines = [np.array([self.plan[bones[0]][1], self.plan[bones[1]][1], self.plan[bones[2]][1]]) for bones in legs]
        return legs, lines, np.mean([line[0] for line in lines], 0), np.mean([line[2] for line in lines], 0)

    def _hanging(self, at, tris, edges, piece, arms=None):
        """How much each point belongs to a skirt or a coat tail, from 0 to 1. None if nothing hangs.
        Hands and tails can hang as low as a skirt, so give their share in the weights if it is known."""
        if sum(spec["planted"] for spec in self.limbs.values()) != 2 or not len(edges):
            return None
        _, lines, hip, foot = self._legs()
        long = hip[2]-foot[2]
        high = np.full(piece.max()+1, -np.inf)
        np.maximum.at(high, piece, at[:, 2])
        start = hip[2]-.16*long                         # Below the crotch.
        hangs = drapes(at, tris, piece, lines, np.linspace(start, foot[2], 12))*(high[piece] > hip[2]+.05*long)
        low = hangs*(at[:, 2] < hip[2]+.1*long)         # Without the body above, a hand is a piece of its own.
        part = _pieces(len(at), edges[low[edges].min(1) > 0])
        high = np.full(part.max()+1, -np.inf)
        np.maximum.at(high, part, at[:, 2])             # Cloth hangs down from the hips without a break. A strap on a boot does not.
        hangs *= high[part] > start-.06*long
        if arms is not None:
            hangs *= (np.bincount(part, arms)/np.bincount(part))[part] < .5
        if hangs.max() < .5:
            return None
        fade = np.clip((hip[2]-at[:, 2])/(.16*long), 0, 1)
        return relax(hangs[:, None], edges, 12, .5)[:, 0]*fade*fade*(3-2*fade)

    def _drape(self, w, at, hangs, names):
        """Hang skirts and coat tails from the hips. Their sides follow the legs and their middle does not."""
        if hangs is None:
            return w
        legs, lines, hip, foot = self._legs()
        out, root, long = w.copy(), names.index(self.plan[legs[0][0]][0]), hip[2]-foot[2]
        for line, bones in zip(lines, legs):
            s = 1 if line[0][0] >= hip[0] else -1
            own = (at[:, 0] >= hip[0]) == (s > 0)
            family = [names.index(n) for n in bones[:2]]
            wide = np.interp(at[:, 2], line[::-1, 2], np.abs(line[::-1, 0]-hip[0]))
            u = np.clip(np.abs(at[:, 0]-hip[0])/np.maximum(1.25*wide, 1e-6), 0, 1)
            share = .06+.79*u*u*(3-2*u)
            drop = np.clip((line[1][2]-at[:, 2])/(.12*long)+.5, 0, 1)
            new = np.zeros_like(w)
            new[:, family[0]], new[:, family[1]], new[:, root] = share*(1-drop), share*drop, 1-share
            out[own] = (w*(1-hangs[:, None])+new*hangs[:, None])[own]
        return out

    def _apart(self, names):
        """Which bones are too far from each other along the skeleton to share skin. Hair on a shoulder still does."""
        def line(n):
            out = [n]
            while self.plan[out[-1]][0]:
                out.append(self.plan[out[-1]][0])
            return out
        lines = {n: line(n) for n in set(names)}
        limb = {spec["bones"][0] for spec in self.limbs.values()}
        loose = {n for n in lines if not limb.intersection(lines[n])}

        def far(a, b):
            if a in loose and b in loose or {"head", "neck"}.intersection((a, b)):
                return False
            shared = next((n for n in lines[a] if n in lines[b]), None)
            up, down = (lines[n].index(shared) if shared else 9 for n in (a, b))
            return up+down > 2 or a != b and a in limb and b in limb
        table = {(a, b): far(a, b) for a in lines for b in lines}
        return np.array([[table[a, b] for b in names] for a in names])

    def _clear(self, ob, loose, covers, gap):
        """Slide long hair along the outside of clothes when an arm lifts them."""
        group = ob.vertex_groups.new(name="Loose hair")
        others = [(m, m.show_viewport) for m in ob.modifiers]
        shown, self.rig.data.pose_position = self.rig.data.pose_position, "REST"
        for m, _ in others:
            m.show_viewport = False
        for cover in covers:
            m = ob.modifiers.new("Outside "+cover.name, "SHRINKWRAP")
            m.target, m.wrap_method, m.wrap_mode, m.offset, m.vertex_group = cover, "TARGET_PROJECT", "OUTSIDE", gap, group.name
            ob.modifiers.move(len(ob.modifiers)-1, 1+[m.type for m in ob.modifiers].index("ARMATURE"))
        def slid():
            graph = bpy.context.evaluated_depsgraph_get()
            graph.update()
            done = ob.evaluated_get(graph)
            return _mesh_points(done.data, "co", done.data.vertices, 3)

        def share(weight):
            for i, x in enumerate(weight.tolist()):
                group.add((i,), x, "REPLACE")
        # Hair that is tucked under a collar from the start stays there.
        share(np.ones(len(loose)))
        weight = np.clip(1.6*loose, 0, 1)*(np.linalg.norm(slid()-_mesh_points(ob.data, "co", ob.data.vertices, 3), axis=1) < 1.5*gap)
        share(weight)
        # Try some poses. Pin points that would jump to a far side of the body or jitter while the arms swing.
        self.rig.data.pose_position = "POSE"
        wraps = [m for m in ob.modifiers if m.type == "SHRINKWRAP"]
        upper = [spec["bones"][0] for spec in self.limbs.values() if "palm" in spec]
        swing = [((nod, 0, 0), (0, 0, 0)) for nod in range(-20, 21, 4)]
        before = None
        for arms, head in (*swing, ((-60, 0, 0), (0, 0, 25)), ((-20, 0, 0), (12, 0, 0)), ((25, 0, 0), (-10, 0, -25)),
                           ((-100, 0, 0), (0, 10, 0)), ((0, 60, 0), (0, 0, 0)), ((0, -60, 0), (0, 0, 0))):
            self.pose(None, turn={**dict.fromkeys(upper, arms), "head": head})
            places = []
            for on in (True, False):
                for m in wraps:
                    m.show_viewport = on
                bpy.context.view_layer.update()
                places.append(slid())
            slide = places[0]-places[1]
            weight[np.linalg.norm(slide, axis=1) > 15*gap] = 0
            if (arms, head) in swing[1:]:
                weight[np.linalg.norm(slide-before, axis=1) > gap] = 0
            before = slide
        for m in wraps:
            m.show_viewport = True
        share(weight)
        self.pose(None)
        for m, was in others:
            m.show_viewport = was
        self.rig.data.pose_position = shown

    def _hands(self, points, faces, field, names, heads, tails):
        """Finer weights inside each hand that has fingers. Returns pairs of bone numbers and a field."""
        out = []
        if not self.curl:
            return out
        tris = triangles(faces)
        spots, same = np.unique(np.round(points/(1e-5*max(np.ptp(points, axis=0)))).astype(int), axis=0, return_inverse=True)
        tris = same.ravel()[tris]
        at = np.zeros((len(spots), 3))
        at[same.ravel()] = points
        w = field.at(at)
        for arm, digits in self.curl.items():
            family = [names.index(n) for n in (f"{arm} hand", *digits)]
            own = tris[(w[:, family].sum(1) > .02)[tris].all(1)]
            if not len(own):
                continue
            # Close the cut at the wrist so the inside of the hand stays inside.
            sides, uses = np.unique(np.sort(np.concatenate((own[:, :2], own[:, 1:], own[:, ::2])), 1), axis=0, return_counts=True)
            rim = sides[uses == 1]
            wrist, first = heads[family[0]], len(at)
            rim = rim[np.linalg.norm(at[rim[:, 0]]-wrist, axis=1) < .6*np.linalg.norm(tails[family[0]]-wrist)] if len(rim) else rim
            lid = np.column_stack((rim, np.full(len(rim), first)))
            cap = at[np.unique(rim)].mean(0) if len(rim) else wrist
            used, number = np.unique(np.concatenate((own, lid)), return_inverse=True)
            out.append((family, Field(np.vstack((at, cap))[used], number.reshape(-1, 3), heads[family], tails[family], 60000)))
        return out

    def _attach(self, ob):
        placed = ob.matrix_world.copy()
        ob.parent = self.rig
        ob.matrix_parent_inverse = self.rig.matrix_world.inverted()
        ob.matrix_world = placed
        mod = ob.modifiers.new("Skeleton", "ARMATURE")
        mod.object, mod.use_deform_preserve_volume = self.rig, True
        # Bend before subdivision and other finishing touches.
        ob.modifiers.move(len(ob.modifiers)-1, 0)
        self.parts.append(ob)

    def home(self, limb):
        """Where a limb rests: the ground point under a foot, or a wrist."""
        spec = self.limbs[limb]
        point = V(spec.get("home") or self.joints[spec["bones"][2]][1])
        if spec["planted"]:
            point.z = 0
        return point

    def pose(self, frame, at=(0, 0, 0), yaw=0., turn=None, reach=None, foot=None, curve=None, grip=None, palm=None, fingers=None, move=None, solid=True,
             ground=None, wrap=None, against=None, shrug=True, joints=None, floor=None):
        """Pose the whole character and key it. Use None as the frame to preview.

        at      where the character stands. A small z lifts or lowers the body while its feet stay down. A z beyond half a leg is
                the height of a box, a rock or a table to stand on.
        yaw     heading in degrees
        turn    {bone: (nod, tilt, turn)} in degrees, added to what the bone inherits
        reach   {limb: point} in the world. A foot takes the ground point under its ankle, an arm its wrist.
                Feet without a point stand under the body.
        foot    {limb: degrees} lifts the heel around the toes, or (nod, tilt, turn). Below 0 it lifts the toes.
                Also turns a hand.
        curve   {chain: (nod, tilt, turn)} spread along a tail, ear or tentacle
        grip    {arm: amount} closes the fingers. 0 is relaxed, 1 a fist and -1 a flat hand.
        palm    {arm: direction} turns the palm that way in the world. A vector shorter than 1 turns it part of the way.
        fingers {arm: direction} bends the wrist until the fingers point that way, as far as a wrist can. With palm, the hand lies flat.
        move    recorded movement from act(). Everything above except at, yaw and foot adds to it.
        solid   hands and arms stop at the body, the clothes and the head. Use False to let them pass.
        ground  height of a floor or table that hands and arms do not go through
        wrap    {arm: amount} closes the fingers around the body part they are on, until they touch it
        against [people] whose bodies hands and arms do not go through either. Pose those people first.
        shrug   the shoulder of a raised arm comes up by itself. Use False to leave it to turn.
        joints  {bone: matrix} turns seen from the bone before it, in place of everything else for that bone. From hands().
        floor   {leg: (height, normal)} of the ground below a foot. From on().
        """
        if move:
            grip = {**move["grip"], **(grip or {})}
        turn, reach, foot, curve, grip, palm, fingers, joints = (dict(d or {}) for d in (turn, reach, foot, curve, grip, palm, fingers, joints))
        human = [n for n, spec in self.limbs.items() if "palm" in spec]
        for given, known, kind in ((turn, self.joints, "bone"), (reach, self.limbs, "limb"),
                                   (foot, self.limbs, "limb"), (curve, self.plan.chains, "chain"), (grip, self.curl, "hand with fingers"),
                                   (palm, human, "human arm"), (fingers, human, "human arm"), (joints, self.joints, "bone")):
            for key in given:
                if key not in known:
                    raise ValueError(f"No {kind} called {key}. Use: {', '.join(known)}")
        for chain, angles in curve.items():
            links = self.plan.chains[chain]
            for link in links:
                turn[link] = tuple(a/len(links)+b for a, b in zip(angles, turn.get(link, (0, 0, 0))))
        at, face = V(at), Matrix.Rotation(radians(yaw), 3, "Z")
        below = V((at.x, at.y, self._level(at)))
        limb_of = {b: (n, i) for n, spec in self.limbs.items() for i, b in enumerate(spec["bones"])}
        closed = {}
        for arm, amount in grip.items():
            for bone, (axis, has, full) in self.curl[arm].items():
                closed[bone] = Matrix.Rotation(radians((full-has)*min(1, amount) if amount > 0 else has*max(-1, amount)), 3, axis)
            for bone, (axis, apart) in self.fan[arm].items() if amount < 0 else ():      # A flat hand spreads its fingers.
                closed[bone] = Matrix.Rotation(radians(apart*min(1, -amount)), 3, axis) @ closed[bone]
        busy = []
        for arm in self.held_things:                    # Fingers around a thing stay as they are.
            much, around = touch.held(self, arm, frame)
            if much > 0:
                busy.append(arm)
                for bone, turned in around.items():
                    closed[bone] = closed.get(bone, Matrix.Identity(3)).to_quaternion().slerp(turned.to_quaternion(), much).to_matrix()
        toes_of = {spec["toes"]: n for n, spec in self.limbs.items() if "toes" in spec}
        # Collarbones lift the shoulders of raised arms. A blended movement has it already.
        collars = {} if not shrug or move and move.get("lifted") else {self.joints[spec["bones"][0]][0]: n for n, spec in self.limbs.items() if "palm" in spec}
        collars = {n: arm for n, arm in collars.items() if self.joints[n][0] and n not in ("chest", "spine")}
        tr, solved = {}, {}
        for name, (parent, a, _) in self.joints.items():
            if parent is None:
                point, base = (move["root"], Matrix.Identity(3)) if move else (at+face @ a, face)
            else:
                above, base = tr[parent]
                point = above+base @ (a-self.joints[parent][1])
            if name in toes_of:
                tr[name] = point, solved[toes_of[name]][3] @ rotation(turn.get(name, (0, 0, 0)))
                continue
            if name in joints:
                tr[name] = point, base @ joints[name]
                continue
            if move:
                base = base @ move["local"].get(name, Matrix.Identity(3))
            limb, part = limb_of.get(name, (None, 0))
            spec = self.limbs.get(limb)
            solve = limb and (spec["planted"] or limb in reach)
            if solve and part == 0 and move and spec["planted"] and limb not in reach:
                ankle, turned, toes, bend = move["feet"][limb]
                start, first, joint, second, reached = self._two_bones(frame, limb, spec, point, base, ankle, bend)
                solved[limb] = (start, first), (joint, second), (reached, turned), toes
            elif solve and part == 0:
                solved[limb] = self._limb(frame, limb, spec, point, base, below, face, reach.get(limb), foot.get(limb), (floor or {}).get(limb))
            if solve:
                tr[name] = solved[limb][part]
            else:
                extra = foot.get(limb) if part == 2 else None
                if isinstance(extra, (int, float)):
                    extra = (extra, 0, 0)
                tr[name] = point, base @ rotation(turn.get(name, (0, 0, 0))) @ rotation(extra or (0, 0, 0))
                if name in closed:
                    tr[name] = point, tr[name][1] @ closed[name]
                if name in collars:
                    tr[name] = point, self._shrug(collars[name], name, tr[parent][1], *tr[name], reach, turn, move)
            if part == 2 and limb in fingers:
                touch.face(self, tr, limb, palm.get(limb), fingers[limb])
            elif part == 2 and limb in palm:
                self._face_palm(tr, spec, V(palm[limb]))
        if solid:
            self._keep_out(tr, frame, ground, wrap, against, busy)
        if frame is not None:                           # For settle.py.
            self.held[frame] = {n for n, spec in self.limbs.items() if n in reach or spec["bones"][0] in joints}
            (self.recorded.add if move and not move.get("made") else self.recorded.discard)(frame)
        self._apply(frame, tr)
        return tr

    def _shell(self):
        """Spots on the outside of the body and of each arm, with the bones that carry them. Worked out once."""
        arms = [n for n, spec in self.limbs.items() if "palm" in spec]
        self.shell = None
        if not arms or not self.parts:
            return
        names = list(self.joints)
        size = max(max(a.z, b.z) for _, a, b in self.plan.values())
        above = {n: self._above(n) for n in names}
        points, normals, faces, start = [], [], [], 0
        owners = []
        for ob in self.parts:
            if ob.get("soft"):                          # Hands go through hair.
                continue
            m = np.array(self.rig.matrix_world.inverted() @ ob.matrix_world)
            at = _mesh_points(ob.data, "co", ob.data.vertices, 3) @ m[:3, :3].T+m[:3, 3]
            tris = triangles([tuple(f.vertices) for f in ob.data.polygons])
            points.append(at)
            normals.append(_normals(at, tris))
            faces.append(tris+start)
            owners += [(ob, i) for i in range(len(at))]
            start += len(at)
        points, normals, faces = np.concatenate(points), np.concatenate(normals), np.concatenate(faces)
        head = self.plan["head"][1].z if "head" in self.plan else 1e9
        cell = np.where(points[:, 2] > head, .01, .02)*size
        for arm in arms:                                    # Hands and faces need more spots, and so does the skin that other people touch.
            cell[np.linalg.norm(points-np.array(self.plan[self.limbs[arm]["bones"][2]][1]), axis=1) < .13*size] = .01*size
        some = lambda cell: np.unique(np.round(points/cell[:, None]).astype(int), axis=0, return_index=True)[1]
        few, spots = set(some(cell).tolist()), some(np.full(len(points), .009*size))
        spots = np.union1d(spots, list(few)).astype(int)
        tree = BVHTree.FromPolygons(points.tolist(), faces.tolist())
        upper = {arm: self.limbs[arm]["bones"][0] for arm in arms}
        of = {arm: [i for i, n in enumerate(names) if upper[arm] in above[n]] for arm in arms}
        still = [i for i in range(len(names)) if not any(i in own for own in of.values())]
        keep, weights, groups = [], [], {}

        def share(i):
            ob, k = owners[i]
            known = groups.setdefault(ob.name, [names.index(g.name) if g.name in self.joints else None for g in ob.vertex_groups])
            row = np.zeros(len(names))
            for g in ob.data.vertices[k].groups:
                if known[g.group] is not None:
                    row[known[g.group]] += g.weight
            return row/max(row.sum(), 1e-9)
        for i in spots.tolist():
            at, out = V(points[i]), V(normals[i])
            if out.length < .5:
                continue
            # Leave out skin under clothes and the lining of a jacket. An arm that hangs in front covers nothing.
            _, way, face, _ = tree.ray_cast(at+out*.0015*size, out, .03*size)
            if way is not None and (way.dot(out) > 0 or share(faces[face][0])[still].sum() > .5):
                continue
            row = share(i)
            if row.any():
                keep.append(i)
                weights.append(row)
        points, normals, weights, few = points[keep], normals[keep], np.array(weights), np.array([i in few for i in keep])
        skin = points, normals, weights
        points, normals, weights = points[few], normals[few], weights[few]
        body = weights[:, still].sum(1) > .85
        skins, digits = {}, {}
        for arm, own in of.items():
            first, second, hand = self.limbs[arm]["bones"]
            a, b, c = (np.array(self.plan[n][1]) for n in (first, second, hand))
            mine = weights[:, own].sum(1) > .97
            one, two = ((points @ (q-p)-p @ (q-p))/((q-p) @ (q-p)) for p, q in ((a, b), (b, c)))
            on_hand = weights[:, [i for i in own if hand in above[names[i]]]].sum(1) > .5
            on_fore = ~on_hand & (weights[:, names.index(second)] > .5)
            mine &= on_hand | on_fore | (one > .45)     # Near the shoulder an arm always touches the body.
            skins[arm] = (points[mine], weights[mine], np.where(on_hand, 2., np.where(on_fore, 1+np.clip(two, 0, 1), np.clip(one, .45, 1)))[mine], normals[mine])
            digits[arm] = np.array([""]*mine.sum(), object)
            for chain in self.plan.fingers.get(arm, {}):
                digits[arm][weights[mine][:, [names.index(n) for n in self.plan.chains[chain]]].sum(1) > .5] = chain
        carried = [self.aim[n] @ self.rest[n].to_3x3().inverted() for n in names]
        self.shell = dict(names=names, size=size, body=(points[body], normals[body], weights[body]), skin=skin, arms=skins, digits=digits, carried=carried,
                          heads=np.array([self.plan[n][1] for n in names]), below={n: [m for m in names if n in above[m][1:]] for n in names})

    def _placed(self, tr, points, weights, normals=None):
        """Where spots on the skin are in a pose."""
        s = self.shell
        turned = np.array([tr[n][1] @ c for n, c in zip(s["names"], s["carried"])])
        moved = np.array([tr[n][0] for n in s["names"]])-np.einsum("bij,bj->bi", turned, s["heads"])
        mixed = (weights @ turned.reshape(len(turned), 9)).reshape(-1, 3, 3)
        at = np.einsum("nij,nj->ni", mixed, points)+weights @ moved
        return at if normals is None else (at, np.einsum("nij,nj->ni", mixed, normals))

    def _keep_out(self, tr, frame=None, ground=None, wrap=None, against=None, busy=()):
        """Push arms and hands that sink into the body, the clothes or the head back to the surface."""
        if not hasattr(self, "shell"):
            self._shell()
        if not self.shell:
            return
        raw, last = dict(tr), self.pushed.get(frame-1) or self.pushed.get(frame+1) if frame is not None else None
        more = dict(ground=ground, wrap=wrap, against=[(who, frame) for who in against or ()], busy=busy)
        # Leave the body on the same side as in the frame before, and return slowly to the given pose.
        begin = {arm: [.8*v for v in moved] for arm, moved in last[1].items()} if last else {}
        given = self._push_out(tr, begin, **more)
        if against and any(v.length > .02*self.shell["size"] for moved in begin.values() for v in moved):
            fresh = dict(raw)                               # Let go of a detour around another person that the arm no longer needs.
            other = self._push_out(fresh, {}, **more)
            far, near = (sum(v.length for moved in self._offsets(raw, now).values() for v in moved) for now in (tr, fresh))
            if near < .6*far:
                tr.update(fresh)
                given = other
        if frame is not None:
            self.pushed[frame] = raw, self._offsets(raw, tr), more, given

    def _offsets(self, raw, tr):
        """How far elbows and wrists were moved, seen from the chest."""
        out = {}
        for arm in self.shell["arms"]:
            first, second, hand = self.limbs[arm]["bones"]
            back = raw[self.joints[first][0]][1].transposed()
            out[arm] = [back @ (tr[n][0]-raw[n][0]) for n in (second, hand)]
        return out

    def _push_out(self, tr, begin, rounds=8, ground=None, wrap=None, against=(), fingers=None, busy=()):
        """Move the arms out of the body and lay the fingers on it. Returns how far each finger gave, or takes it from fingers."""
        s = self.shell
        size = s["size"]
        body, gave = None, {}
        for arm, (points, weights, along, _) in s["arms"].items():
            first, second, hand = self.limbs[arm]["bones"]
            if not len(points):
                continue
            if arm in begin and max(v.length for v in begin[arm]) > 1e-4:
                chest = tr[self.joints[first][0]][1]
                self._bring(tr, arm, tr[first][0], *(tr[n][0]+chest @ v for n, v in zip((second, hand), begin[arm])))
            loose, hold = {} if arm in busy else None, (wrap or {}).get(arm, 0)
            if fingers is not None and arm not in busy:
                loose = {}
                for chain in self.plan.fingers.get(arm, {}):
                    if abs(fingers.get((arm, chain), 0)) > 1e-3:
                        self._bend(tr, arm, chain, {n: tr[n][1].copy() for n in self.plan.chains[chain]}, fingers[arm, chain])
            for _ in range(rounds):
                if body is None:
                    body = self._bodies(tr, against)
                skin = self._placed(tr, points, weights)
                deep, way = self._into(skin, body, ground)
                if loose is None:                           # Fingers give before the hand does.
                    loose = {chain: {n: tr[n][1].copy() for n in self.plan.chains[chain]} for chain in self.plan.fingers.get(arm, {})}
                    touch = [chain for chain in loose if (deep[s["digits"][arm] == chain] > .0015*size).any()]
                    if touch or hold:
                        for chain in touch:
                            self._rest_finger(tr, arm, chain, loose[chain], body, ground, 0)
                        skin = self._placed(tr, points, weights)
                        deep, way = self._into(skin, body, ground)
                    else:
                        loose = {}
                if deep.max() < .0015*size:
                    break
                deep, part = np.maximum(deep, 0), along
                push = {}
                for name, own in (("hand", part == 2), ("fore", (part >= 1) & (part < 2)), ("upper", part < 1)):
                    if own.any() and deep[own].max() > 0:
                        strong = (deep[own]/deep[own].max())**4
                        push[name] = (way[own]*strong[:, None]).sum(0)/strong.sum()*deep[own].max(), (part[own]*strong).sum()/strong.sum()
                by, at = push.get("fore", (np.zeros(3), 1.5))
                t = at-1
                share = t*t+(1-t)*(1-t)
                wrist, elbow = by*t/share, by*(1-t)/share
                if hold:                                    # A hand that holds on stays, and the elbow makes room.
                    wrist, elbow = wrist*(1-.7*hold), elbow+(by/max(.4, 1-t)-elbow)*.7*hold
                if "upper" in push:
                    elbow = elbow+push["upper"][0]/max(push["upper"][1], .45)
                if "hand" in push and push["hand"][0] @ push["hand"][0] > wrist @ wrist:
                    wrist = push["hand"][0]
                self._bring(tr, arm, tr[first][0], tr[second][0]+V(elbow), tr[hand][0]+V(wrist))
            if hold and fingers is None:                    # Back to where it touches.
                for _ in range(3):
                    gap = -.002*size-self._into(self._placed(tr, points[along == 2], weights[along == 2]), body, ground)[0].max()
                    if gap < .002*size:
                        break
                    self._bring(tr, arm, tr[first][0], tr[second][0], tr[hand][0]+tr[hand][1] @ self.limbs[arm]["palm"]*float(gap)*hold)
            for chain, bones in (loose or {}).items():
                gave[arm, chain] = self._rest_finger(tr, arm, chain, bones, body, ground, hold)
        return gave

    def _bodies(self, tr, against=()):
        """The skin that arms may not enter: the own body, and all of the people they touch."""
        parts = [self._placed(tr, self.shell["body"][0], self.shell["body"][2], self.shell["body"][1])]
        for who, frame in against:
            if not hasattr(who, "shell"):
                who._shell()
            if who.shell and frame in who.posed:
                points, normals, weights = who.shell["skin"]
                parts.append(who._placed(who.posed[frame], points, weights, normals))
        return tuple(np.concatenate(p) for p in zip(*parts))

    def _into(self, skin, body, ground=None):
        """How deep spots are inside a body or under the ground, and the way out."""
        (at, out), size, wide = body, self.shell["size"], .012*self.shell["size"]
        deep, way = np.full(len(skin), -.02*size), np.zeros_like(skin)
        near = (at > skin.min(0)-.05*size).all(1) & (at < skin.max(0)+.05*size).all(1)
        if near.sum() >= 8:
            spots, ways = at[near], out[near]
            own = np.flatnonzero((skin > spots.min(0)-.03*size).all(1) & (skin < spots.max(0)+.03*size).all(1))
            if len(own):
                far = (skin[own]**2).sum(1)[:, None]+(spots**2).sum(1)-2*skin[own] @ spots.T
                close = np.argpartition(far, 7, 1)[:, :8]
                gone = np.take_along_axis(far, close, 1)
                least = gone.min(1, keepdims=True)
                w = np.exp(-(gone-least)/(2*wide*wide))
                w /= w.sum(1, keepdims=True)
                away = (ways[close]*w[..., None]).sum(1)
                way[own] = away/np.maximum(np.linalg.norm(away, axis=1, keepdims=True), 1e-9)
                into = -((skin[own][:, None]-spots[close])*ways[close]).sum(2)
                into, off = (into*w).sum(1), np.sqrt(least[:, 0])
                # From inside, the closest skin is straight ahead. Beside the hole where an arm leaves the body it is not.
                straight = np.clip((into/np.maximum(off, 1e-9)-.65)/.2, 0, 1)
                sure = np.maximum(straight, np.clip(2-off/(.02*size), 0, 1))
                deep[own] = np.where((off < .12*size) & (into > 0), into*sure, np.where(off < .12*size, into, 0))-.002*size
        if ground is not None:
            into = ground-skin[:, 2]
            way[into > deep] = 0, 0, 1
            deep = np.maximum(deep, into)
        return deep, way

    def _bend(self, tr, arm, chain, bones, amount):
        """Open a finger from the way it was, down to -1 for a little past straight, or close it, up to 1."""
        for k, name in enumerate(self.plan.chains[chain]):
            axis, has, full = self.curl[arm][name]
            parent, a, _ = self.joints[name]
            above, base = tr[parent]
            now = (bones[parent] if parent in bones else base).transposed() @ bones[name]
            q = now.to_quaternion()
            bend = has+degrees(2*atan2(V(q[1:]).dot(axis), q[0]))
            more = amount*(bend+(14 if k == 0 else 4)) if amount < 0 else amount*max(0., .75*full-bend)
            tr[name] = above+base @ (a-self.joints[parent][1]), base @ Matrix.Rotation(radians(more), 3, axis) @ now

    def _rest_finger(self, tr, arm, chain, bones, body, ground, wrap):
        """Lay a finger on what it touches: as closed as before, or more with wrap, but never inside. Returns the amount for _bend()."""
        s = self.shell
        points, weights = (s["arms"][arm][k][s["digits"][arm] == chain] for k in (0, 1))
        if not len(points):
            return 0.
        steps, last, least = (-1, -.6, -.3, 0, *((.25*wrap, .5*wrap, .75*wrap, wrap) if wrap else ())), None, None
        for step in steps:
            self._bend(tr, arm, chain, bones, step)
            deep = float(self._into(self._placed(tr, points, weights), body, ground)[0].max())-.001*s["size"]
            if least is None or deep < least[1]:
                least = step, deep
            if deep > 0 and last:                           # Stop where it touches.
                amount = last[0]-(step-last[0])*last[1]/(deep-last[1])
                break
            last = (step, deep) if deep <= 0 else None
        else:                                               # Nothing to hold there, or no room, and then it goes where it sinks in least.
            amount = .35*wrap if last else least[0]
        self._bend(tr, arm, chain, bones, amount)
        return amount

    @staticmethod
    def _even(rows, wide):
        """Rows of numbers without quick changes from one frame to the next."""
        steps = np.arange(-int(2.5*wide), int(2.5*wide)+1)
        weight = np.exp(-(steps/wide)**2/2)
        index = np.clip(np.arange(len(rows))[:, None]+steps, 0, len(rows)-1)
        return np.tensordot(rows[index], weight/weight.sum(), axes=(1, 0))

    def finish(self, follow=1., hold=1):
        """Call it once after posing every frame. Arms that had to leave the body do so without a jolt. Tails, ears, free arms, the spine
        and the head lag behind, swing past the end of a move and come to rest. follow makes that stronger or, with 0, turns it off.
        hold=2 keeps every pose for two frames, as many cartoons do. That looks crisp and made by hand, and nothing of the character smears."""
        if hold not in range(1, 9):
            raise ValueError("hold is a whole number of frames: 1 for smooth movement, 2 for a cartoon, 3 for puppets")
        frames = sorted(self.pushed)
        runs = np.split(frames, np.flatnonzero(np.diff(frames) > 1)+1) if frames else []
        for run in (part.tolist() for part in runs):
            moved = np.array([[v for arm in self.shell["arms"] for v in self.pushed[f][1][arm]] for f in run])
            digits = sorted({key for f in run for key in self.pushed[f][3]})
            gave = np.array([[self.pushed[f][3].get(key, 0.) for key in digits] for f in run]).reshape(len(run), -1)
            if len(run) < 3 or np.linalg.norm(moved, axis=2).max() < .002*self.shell["size"] and not np.abs(gave).max(initial=0) > .01:
                continue
            smooth, bends = self._even(moved, 2.5), self._even(gave, 2.5)
            changed = (np.linalg.norm(moved, axis=2).max(1) > 1e-4) | (np.linalg.norm(smooth, axis=2).max(1) > 1e-4) \
                | (np.abs(np.hstack([gave, bends])).max(1, initial=0) > 1e-3)

            def place(k, rows, rounds):
                raw, _, more, _ = self.pushed[run[k]]
                tr = dict(raw)
                self._push_out(tr, {arm: [V(rows[2*i]), V(rows[2*i+1])] for i, arm in enumerate(self.shell["arms"])}, rounds,
                               fingers=dict(zip(digits, bends[k].tolist())), **more)
                return raw, tr
            for k in np.flatnonzero(changed).tolist():      # Out of the body once more, and then without the last tremble.
                after = self._offsets(*place(k, smooth[k], 2))
                smooth[k] = [v for arm in self.shell["arms"] for v in after[arm]]
            smooth = self._even(smooth, 1.2)
            for k in np.flatnonzero(changed).tolist():
                self.posed[run[k]] = place(k, smooth[k], 0)[1]
                self._apply(run[k], self.posed[run[k]], self.shell["below"][self.root])
        self.pushed, self.ways = {}, {}
        if follow:
            settle.follow(self, follow)
        for given in self.carried:
            touch.carry(self, *given)
        self.handled += [given[0] for given in self.carried]
        self.carried = []
        super().finish()
        if hold > 1:
            self._keep_poses(hold)
        return self

    def _keep_poses(self, hold):
        """The step falls between two frames, so that a picture never shows two poses."""
        moved = [self.rig, *self.rig.children_recursive, *self.handled]
        data = [getattr(ob, "animation_data", None) for ob in moved]
        data += [keys.animation_data for ob in moved if (keys := getattr(ob.data, "shape_keys", None))]
        data += [slot.material.node_tree.animation_data for ob in moved for slot in ob.material_slots if slot.material and slot.material.node_tree]
        for ad in {id(ad.action): ad for ad in data if ad and ad.action}.values():
            for fc in self._curves(ad):
                for old in [m for m in fc.modifiers if m.type == "STEPPED"]:
                    fc.modifiers.remove(old)
                step = fc.modifiers.new("STEPPED")
                step.frame_step, step.frame_offset = hold, self.scene.frame_start-.5
        self.scene.frame_set(self.scene.frame_start)

    def pose_only(self, plain):
        """A quick look at a pose for planning. It keys nothing, and hands may pass through the body."""
        missed = len(self.misses)
        tr = Rig.pose(self, None, **{**plain, "solid": False})
        del self.misses[missed:]
        return tr

    def _plain(self, pose):
        """The settings that Rig.pose() knows. People turn their gaze into angles of the neck and the head here."""
        known = ("at", "yaw", "turn", "reach", "foot", "curve", "grip", "palm", "fingers", "move", "ground", "shrug", "joints", "floor")
        return {k: v for k, v in pose.items() if k in known and v is not None}

    def hands(self, seconds, moves, **pose):
        """Settings for pose() with hands that do something: touch, lean on, grab, push, cover the mouth, slam.

        moves   {arm: [(second, target, options), ...]} in order. The palm lands on the target at that second, and the way there takes as
                long as it takes a person. The hand opens on the way, comes in slowly, gives and stays. None as the target lets go.
        target  a world point, a part of the own body such as "cheek", "mouth", "chest" or "thigh", (person, part) for somebody else who
                has been posed on this frame, or a function that gives a point for a second
        options {"palm": the way the palm faces, so (0, 0, -1) on a table, "fingers": where they point, "grip": -1 flat to 1 fist, "size": how
                thick a held thing is in meters, "tips": True to touch with the fingertips, "takes": seconds on the way, "hard": 0 to 1}
        Call it last, around alive(), feel(), walk() or act(). Body and shoulders go along by themselves. Let the eyes arrive first."""
        return touch.hands(self, seconds, moves, **pose)

    def spot(self, part, frame=None):
        """The world point on the skin or the clothes and the way it faces: "cheek.L", "shoulder.R", "chest", "knee.L" and so on."""
        return touch.spot(self, part, frame)

    def carry(self, ob, arm, first, last=None):
        """Keep an object in a hand between two posed frames. Put it into the hand on the first one. It stays where it is after the last."""
        if self.pushed:                                     # finish() still smooths the arms.
            self.carried.append((ob, arm, first, last))
        else:
            touch.carry(self, ob, arm, first, last)

    def hold(self, ob, arm="arm.R", first=None, last=None, **how):
        """Put a thing into a hand and close the fingers around it. Call it before posing.

        ob      any object, wherever it is. The hand takes it at its origin, across the palm, like a stick, a cup, a sword or a phone.
        first, last   the frames between which the hand holds it, or None for the whole shot. Outside of them it stays where the hand took or left it.
        at      the point to hold, on the object as it stands now, such as the lower end of a torch
        along   the direction of its handle, now. By itself the longest way through it
        turn    degrees to roll it around the handle. flip=True lets the other end look out beside the thumb"""
        return touch.hold(self, ob, arm, first, last, **how)

    def _bring(self, tr, arm, start, elbow, wrist):
        """Move an arm to a new elbow and wrist. Nothing rolls and the hand keeps its angle."""
        first, second, hand = self.limbs[arm]["bones"]
        a, b, c = (self.joints[n][1] for n in (first, second, hand))
        old = tr[second][0]-start, tr[hand][0]-tr[second][0]
        joint, reached = solve_ik(start, wrist, elbow-start, (b-a).length, (c-b).length)
        turns = [was.rotation_difference(now).to_matrix() for was, now in zip(old, (joint-start, reached-joint))]
        was = {n: tr[n] for n in (first, second, hand)}
        tr[first] = start, turns[0] @ was[first][1]
        tr[second] = joint, turns[1] @ was[second][1]
        tr[hand] = reached, was[hand][1]
        below = self.shell["below"]
        for n in below[first]:
            if n in (second, hand):
                continue
            place, turned = tr[n]
            if n in below[hand]:
                tr[n] = place+reached-was[hand][0], turned
            else:
                over, turn = (second, turns[1]) if n in below[second] else (first, turns[0])
                tr[n] = tr[over][0]+turn @ (place-was[over][0]), turn @ turned

    def _face_palm(self, tr, spec, way):
        """Roll the forearm and hand together until the palm faces a direction."""
        _, lower, hand = spec["bones"]
        (elbow, fore), (wrist, turned) = tr[lower], tr[hand]
        along = (turned @ (self.joints[hand][2]-self.joints[hand][1])).normalized()
        now, goal = (v-along*v.dot(along) for v in (turned @ spec["palm"], way))
        if goal.length > .05*max(way.length, 1e-9) and way.length > 1e-6:
            angle = atan2(now.cross(goal).dot(along), now.dot(goal))*min(1., way.length)
            angle = max(-2.2, min(2.2, angle))
            tr[hand] = wrist, Matrix.Rotation(angle, 3, along) @ turned
            tr[lower] = elbow, Matrix.Rotation(.5*angle, 3, (wrist-elbow).normalized()) @ fore

    def _limb(self, frame, limb, spec, start, base, ground, face, goal, angles, floor=None):
        upper, lower, end = spec["bones"]
        a, b, c, tip = self.joints[upper][1], self.joints[lower][1], self.joints[end][1], self.joints[end][2]
        angles = (angles, 0, 0) if isinstance(angles, (int, float)) else angles or (0, 0, 0)
        toes = None
        if spec["planted"]:
            goal = ground+face @ self.home(limb) if goal is None else V(goal)
            up, ahead = goal.z-(floor[0] if floor else 0), face
            if floor:                                       # The whole foot tilts with the ground.
                face = Z.rotation_difference(V(floor[1])).to_matrix() @ face
            ball, under = V((tip.x, tip.y, min(tip.z, 0))), V((c.x, c.y, 0))

            def ankle(nod):
                pivot = spec["heel"] if nod < 0 and "heel" in spec else ball
                return goal+face @ (pivot-under+rotation((nod, *angles[1:])) @ (c-pivot))
            # The toes stay where they are. When the leg is too short, the heel lifts like a real step.
            nod, most = angles[0], .9995*((b-a).length+(c-b).length)
            if (ankle(nod)-start).length > most:
                tries = [nod+2*i for i in range(max(1, int((70-nod)/2)+1))]
                far = [(ankle(n)-start).length for n in tries]
                first = next((i for i, d in enumerate(far) if d <= most), None)
                if first is None:
                    nod = tries[far.index(min(far))]
                else:
                    low, nod = tries[max(0, first-1)], tries[first]
                    for _ in range(14):
                        middle = (low+nod)/2
                        low, nod = (low, middle) if (ankle(middle)-start).length <= most else (middle, nod)
            turned, wrist = face @ rotation((nod, *angles[1:])), ankle(nod)
            if "toes" in spec:  # They lie on the ground under a lifted heel and point down once the foot has left it.
                _, near, far = self.joints[spec["toes"]]
                clear = degrees(asin(min(1., max(0., up/(far-near).length))))
                toes = face @ rotation((min(nod, clear) if nod > 0 else nod, *angles[1:]))
        else:
            goal = wrist = V(goal)
        bend = (ahead if spec["planted"] else base) @ spec["bend"]
        if "palm" in spec:
            way, rest = base.transposed() @ (goal-start), (c-a).normalized()
            free = _elbow(way/((b-a).length+(c-b).length), 1 if a.x >= 0 else -1)
            bend = base @ spec["bend"].lerp(free, ease(degrees(way.angle(rest, 0))/60))
        start, first, joint, second, reached = self._two_bones(frame, limb, spec, start, base, wrist, bend)
        last = turned if spec["planted"] else second @ rotation(angles)
        return (start, first), (joint, second), (reached, last), toes

    def _across(self, base, joint, start, goal):
        """How far a hand is on its way to the other arm, from 0 at the middle of the chest to 1."""
        return ease(-(1 if joint.x >= 0 else -1)*(joint.x+(base.transposed() @ (goal-start)).x)/max(.9*abs(joint.x), 1e-6))

    def _shrug(self, arm, bone, chest, point, own, reach, turn, move):
        """How a collarbone sits for an arm: a shoulder comes up beside the neck for a hand overhead and forward for one in front."""
        upper, _, hand = self.limbs[arm]["bones"]
        joint, elbow = self.joints[upper][1:]
        wrist = self.joints[hand][1]
        start, part = point+own @ (joint-self.joints[bone][1]), 1.
        if arm in reach:
            way = V(reach[arm])-start                   # A hand at the face lifts the elbow only a little.
            part = ease((way.length/((elbow-joint).length+(wrist-elbow).length)-.4)/.5)
        else:
            way = own @ (move["local"].get(upper, Matrix.Identity(3)) if move else Matrix.Identity(3)) @ rotation(turn.get(upper, (0, 0, 0))) @ (elbow-joint)
        way = (chest.transposed() @ way).normalized()
        high, s = degrees(acos(max(-1., min(1., -way.z)))), 1 if joint.x > 0 else -1
        rise, ahead = 32*ease((high-40)/130)*part, 12*max(0., -way.y)*ease((high-30)/60)*part
        if arm in reach:                                # Folded arms bring the shoulders forward.
            ahead += 13*self._across(chest, joint, start, V(reach[arm]))
        return chest @ rotation((0, -s*rise, 0)) @ rotation((0, 0, -s*ahead)) @ chest.transposed() @ own

    def _two_bones(self, frame, limb, spec, start, base, wrist, bend):
        """Bend an elbow or knee so that the limb ends at a point."""
        a, b, c = (self.joints[n][1] for n in spec["bones"])
        joint, reached = solve_ik(start, wrist, bend, (b-a).length, (c-b).length)
        if (reached-wrist).length > .0001:
            self.misses.append((frame, limb, round((reached-wrist).length, 4)))
        # Turn each segment from its rest direction and keep the bend plane, so nothing rolls.
        def frame_of(along, side):
            y = along.normalized()
            x = (side-y*side.dot(y)).normalized()
            return Matrix((x, y, x.cross(y))).transposed()
        rest_side = (c-a).cross(spec["bend"])
        side = (reached-start).cross(bend)
        if side.length < 1e-6:
            side = base @ rest_side
        first = frame_of(joint-start, side) @ frame_of(b-a, rest_side).transposed()
        second = frame_of(reached-joint, side) @ frame_of(c-b, rest_side).transposed()
        return start, first, joint, second, reached

    def leg_length(self, limb):
        a, b, c = (self.joints[n][1] for n in self.limbs[limb]["bones"])
        return (b-a).length+(c-b).length

    def _vary(self, k):
        """A steady number from -1 to 1 for this character, so that a crowd does not move in unison."""
        return crc32(f"{self.rig.name} {k}".encode())/2**31-1

    def _stay(self, at, yaw):
        """Ground points that keep the feet in place while the body above them moves."""
        face = Matrix.Rotation(radians(yaw), 3, "Z")
        return {n: V((at[0], at[1], self._level(at)))+face @ self.home(n) for n, spec in self.limbs.items() if spec["planted"]}

    def _level(self, at):
        """The height the feet stand on. A small lift leaves them on the floor. Beyond the reach of the legs, the character stands up there."""
        high = V(at).z
        long = min((self.leg_length(n) for n, spec in self.limbs.items() if spec["planted"]), default=0)
        return high*ease((high/long-.15)/.35) if high > 0 and long else 0.

    def act(self, recording, seconds, at=(0, 0, 0), yaw=0., start=0., speed=1., loop=False, mirror=False, force=1.):
        """Settings for pose() from a recording that moves.py saved in the film.

        seconds   time since this person began the movement
        at, yaw   where the hips are above at the start and which way the movement travels, or faces if it stays
        start     seconds to skip at the beginning of the recording
        loop      repeat the part that repeats best, for a long run or walk
        mirror    swap left and right
        force     plays it bigger, with more lean, twist and longer steps. 1 as recorded, 1.3 for film, 1.6 for a cartoon"""
        need = start+seconds*speed
        fit = self._take(recording, mirror, loop, need, force)
        root, local, feet = fit.at(need)
        first, *_ = fit.at(start)
        i = min(fit.count-1, round(start*fit.rate))
        span = fit.root[min(fit.count-1, i+round(1.5*fit.rate)) if loop else -1]-first
        heads = atan2(span[0], -span[1]) if hypot(span[0], span[1]) > .8 else fit.yaw[i]
        face = Matrix.Rotation(radians(yaw)-heads, 3, "Z")
        place = lambda p: V(at)+face @ V((p[0]-first[0], p[1]-first[1], p[2]))
        stand, out = {}, {n: Matrix(r.tolist()) for n, r in local.items()}
        out[self.root] = face @ out[self.root]
        for limb, (ankle, turned, bend, down) in feet.items():
            turned = face @ Matrix(turned.tolist())
            ahead = turned @ V((0, -1, 0))
            level = Matrix.Rotation(atan2(ahead.x, -ahead.y), 3, "Z")        # Toes stay on the ground under a lifted heel.
            toes = level if ahead.z < 0 and down > .5 else turned.to_quaternion().slerp(level.to_quaternion(), .5*down if ahead.z < 0 else 0).to_matrix()
            stand[limb] = place(ankle), turned, toes, face @ V(bend)
        now = place(root)
        hold = min(.6, .2*max(0., fit.pace[min(fit.count-1, round(need*fit.rate))]-1))         # Recordings have no fingers. People who run half close them.
        return dict(move=dict(root=now, local=out, feet=stand, grip=dict.fromkeys(self.curl, hold)), at=(now.x, now.y, at[2] if len(at) > 2 else 0),
                    yaw=yaw+degrees(float(np.interp(need*fit.rate, np.arange(fit.count), fit.yaw))-heads))

    def perform(self, seconds, script, at=(0, 0, 0), yaw=0., blend=.4):
        """Recordings one after another. Each starts where the last one is at that moment and goes on in its direction.

        script    [(time, recording), (time, recording, {'loop': True, 'yaw': 30})], with times on the same clock as seconds
        yaw       in a recording's settings, a turn away from the last direction
        heading   in a recording's settings, a new direction of travel in the world, whatever came before
        blend     seconds for the change from one to the next"""
        before = done = old = clock = None
        for n, (begin, recording, *more) in enumerate(script):
            if n and seconds < begin:
                break
            own = dict(more[0]) if more else {}
            fade, turn, heading = own.pop("blend", blend), own.pop("yaw", 0.), own.pop("heading", None)
            if n:
                last = before(begin)
                # Hips swing with every step. The average of a moment tells where someone is heading.
                ways = [radians(before(begin+k/10)["yaw"]) for k in range(-4, 5)]
                at, yaw = own.pop("at", last["at"]), degrees(atan2(sum(map(sin, ways)), sum(map(cos, ways))))
            if heading is not None:
                yaw, turn = heading, 0.
            if n:
                if own.get("loop") and "start" not in own:      # Come in on the same foot.
                    new = self._take(recording, own.get("mirror", False), True, 2., own.get("force", 1.))
                    here = old.step(clock(begin))
                    own["start"] = min((k/30 for k in range(45)), key=lambda s: np.linalg.norm(new.step(s)-here))
            speed, start = own.get("speed", 1.), own.get("start", 0.)
            clock = lambda t, begin=begin, speed=speed, start=start: start+max(0., t-begin)*speed
            before = lambda t, r=recording, begin=begin, own=own, at=at, yaw=yaw+turn: self.act(r, max(0., t-begin), at=at, yaw=yaw, **own)
            now = before(seconds)
            old = self._take(recording, own.get("mirror", False), own.get("loop", False), clock(seconds), own.get("force", 1.))
            done = now if not n or seconds >= begin+fade else self.blend(done, now, ease((seconds-begin)/fade))
        return done

    def _take(self, recording, mirror, loop, need, force=1.):
        import moves
        path = Path(recording) if str(recording).endswith(".bvh") else Path.cwd()/moves.FOLDER/f"{recording}.bvh"
        if not path.is_file():
            raise FileNotFoundError(f"The film has no recording {recording}. Save it first with the add_move tool or moves.py add.")
        takes, key = self.__dict__.setdefault("takes", {}), (str(path), mirror, loop, force)
        if not .5 <= force <= 2:
            raise ValueError("Use a force from .5 to 2. 1 is as recorded and 1.3 suits most films.")
        if key not in takes or loop and takes[key].seconds < need:
            take = moves.Take(path, mirror)
            take = take.loop(max(20., 2*need)) if loop else take
            takes[key] = moves.Fit(self, take if force == 1 else moves.forceful(take, force))
        return takes[key]

    def blend(self, a, b, w):
        """Settings between two sets for pose(), for example from a walk into a recorded fall. 0 gives a and 1 gives b.
        Move w from 0 to 1 over a fifth of a second to half a second while both keep moving."""
        w = max(0., min(1., w))
        body = ("at", "yaw", "turn", "reach", "foot", "curve", "palm", "move")
        # Keep grip separate from the joint rotations so pose() can apply it once, or override it later.
        relaxed = dict.fromkeys(self.curl, 0.)
        whole, grips = [], []
        for p in (a, b):
            grips.append({**(p.get("move") or {"grip": relaxed})["grip"], **(p.get("grip") or {})})
            tr = Rig.pose(self, None, grip=relaxed, **{k: v for k, v in p.items() if k in body})
            local, feet = {}, {}
            for n, (parent, *_) in self.joints.items():
                local[n] = (tr[parent][1].transposed() if parent else Matrix.Identity(3)) @ tr[n][1]
            for limb, spec in self.limbs.items():
                if spec["planted"]:
                    hip, knee, ankle = (tr[n] for n in spec["bones"])
                    toes = tr[spec["toes"]][1] if "toes" in spec else ankle[1]
                    feet[limb] = ankle[0], ankle[1], toes, _knee_points(hip[0], knee[0], ankle[0], hip[1] @ spec["bend"])
            whole.append((tr[self.root][0], local, feet))
        turn = lambda x, y: x.to_quaternion().slerp(y.to_quaternion(), w).to_matrix()

        def between(x, y):
            some = x if x is not None else y
            if isinstance(some, dict):                  # Such as face or grip. What one side does not name is 0 there.
                x, y = x or {}, y or {}
                return {k: x.get(k, 0)+(y.get(k, 0)-x.get(k, 0))*w for k in {**x, **y}}
            if x is None or y is None:
                return some
            return tuple(p+(q-p)*w for p, q in zip(x, y)) if hasattr(some, "__len__") else x+(y-x)*w
        (r0, l0, f0), (r1, l1, f1) = whole
        out = {k: between(a.get(k), b.get(k)) for k in {**a, **b} if k not in body and k != "grip"}
        swing = (b.get("yaw", 0)-a.get("yaw", 0)+180) % 360-180
        return {**out, "at": between(tuple(a.get("at", (0, 0, 0))), tuple(b.get("at", (0, 0, 0)))), "yaw": a.get("yaw", 0)+swing*w,
                "move": dict(root=r0.lerp(r1, w), lifted=True, grip=between(*grips), local={n: turn(l0[n], l1[n]) for n in l0},
                             feet={n: (f0[n][0].lerp(f1[n][0], w), turn(f0[n][1], f1[n][1]), turn(f0[n][2], f1[n][2]), f0[n][3].lerp(f1[n][3], w)) for n in f0})}

    def seat(self, **pose):
        """Where a chair, ledge or saddle has to touch a person in a pose: the middle of the underside of hips and thighs."""
        self._parts()
        body, size = ("at", "yaw", "turn", "reach", "foot", "curve", "palm", "move"), self._size()
        points, _, weights = self.shell["body"]
        legs = [spec["bones"][0] for spec in self.limbs.values() if spec["planted"]]
        own = weights[:, [self.shell["names"].index(n) for n in (self.root, *legs)]].sum(1) > .7
        for hip, knee in ((np.array(p) for p in self.plan[n][1:3]) for n in legs):
            near = np.abs(points[:, 0]-hip[0])
            along = (points-hip) @ (knee-hip)/((knee-hip) @ (knee-hip))
            aside = np.linalg.norm(points-hip-np.clip(along, 0, 1)[:, None]*(knee-hip), axis=1)
            own &= ((along < .6) | (near > .12*size)) & ((aside < .1*size) | (near > .04*size))         # Not the hem of a skirt.
        tr = Rig.pose(self, None, **{k: v for k, v in pose.items() if k in body}, solid=False)
        spots = self._placed(tr, points[own], weights[own])
        low = np.quantile(spots[:, 2], .02)
        x, y, _ = spots[spots[:, 2] < low+.02*size].mean(0)
        return V((x, y, low))

    def sit(self, height, amount=1., hang=0., swing=0., **pose):
        """Settings for pose() with the hips lifted or lowered until they rest at a height. The feet stay where they are.
        Move the amount from 0 to 1 while a person sits down and back to 0 while they get up.

        hang    1 lets the legs hang over an edge, such as a ledge, a high wall or a branch. The knees come over the edge about 45 cm
                in front of the hips. Between 0 and 1 the legs move there from where they were.
        swing   degrees the lower legs swing forward, one number or one for each leg. Vary it slowly over time"""
        if hang:
            pose = self._hang(hang*amount, swing, pose)
        up = (height-.007*self._size()-self.seat(**pose).z)*amount      # A little weight on the seat.
        at = tuple(pose.get("at", (0, 0, 0)))
        out = {**pose, "at": (*at[:2], (at[2] if len(at) > 2 else 0)+up)}
        if not pose.get("move"):                        # The feet do not follow the hips up a stool.
            out["reach"] = {**self._stay(at, pose.get("yaw") or 0), **(pose.get("reach") or {})}
        if pose.get("move"):
            move = out["move"] = {**pose["move"], "root": pose["move"]["root"]+V((0, 0, up))}
            if hang:
                move["feet"] = {n: (ankle+V((0, 0, up*hang)), *rest) for n, (ankle, *rest) in move["feet"].items()}
        return out

    def _hang(self, amount, swing, pose):
        """A pose whose legs hang from the knees."""
        pose = self.blend(pose, pose, 0)
        move = pose["move"] = {**pose["move"], "feet": dict(pose["move"]["feet"])}
        tr, legs = Rig.pose(self, None, move=move, solid=False), list(move["feet"])
        ahead = tr[self.root][1] @ V((0, -1, 0))
        ahead.z = 0
        ahead.normalize()
        across = ahead.cross(V((0, 0, 1)))
        still = Matrix((-across, -ahead, V((0, 0, 1)))).transposed()       # Faces the way the hips do.
        for k, limb in enumerate(legs):
            hip, knee, foot = (self.joints[n][1] for n in self.limbs[limb]["bones"])
            own = 4*self._vary(limb)                    # Nobody holds both legs alike.
            lift, out = radians(-4+.5*own), radians(swing[k % len(swing)] if hasattr(swing, "__len__") else swing)+radians(5+own)
            start = tr[self.limbs[limb]["bones"][0]][0]
            aside = across*(1 if (start-tr[self.root][0]).dot(across) > 0 else -1)*.10
            joint = start+(ahead*cos(lift)+aside+V((0, 0, sin(lift)))).normalized()*(knee-hip).length
            ankle = joint+(ahead*sin(out)-V((0, 0, cos(out))))*(foot-knee).length
            old, turned, toes, bend = move["feet"][limb]
            lean = still @ rotation((22+own, 0, 0))
            turn = lambda a, b: a.to_quaternion().slerp(b.to_quaternion(), amount).to_matrix()
            move["feet"][limb] = (old.lerp(ankle, amount), turn(turned, lean), turn(toes, lean),
                                  bend.lerp(_knee_points(start, joint, ankle, ahead), amount))
        return pose

    def lie(self, height=0., amount=1., **pose):
        """Settings for pose() with the weight of a person on the ground: back, hips, head, arms and legs come to rest at a height.
        What is far from the ground stays as it is, so it can stay on for a whole fall and while the person gets up."""
        pose, size = self.blend(pose, pose, 0), self._size()
        move, parts = pose["move"], self._parts()
        near = lambda gap, full, none: 1-ease((gap-full*size)/((none-full)*size))
        lows = lambda tr, part: self._lowest(tr, part)-V((0, 0, height+.002*size))
        tr = Rig.pose(self, None, move=move, solid=False)
        gap = lows(tr, "trunk").z
        down = amount*near(gap, .08, .2)                # Nothing sinks while the person still stands or kneels.
        shift = V((0, 0, -gap*(1 if gap < 0 else near(gap, .05, .14))*down))
        move = {**move, "root": move["root"]+shift, "feet": dict(move["feet"])}
        for limb in [n for n in parts if n in move["feet"]]:
            for _ in range(2):
                tr = Rig.pose(self, None, move=move, solid=False)
                gap = lows(tr, limb).z
                ankle, *rest = move["feet"][limb]
                move["feet"][limb] = ankle-V((0, 0, gap*(1 if gap < 0 else near(gap, .04, .1))*down)), *rest
        # These rotations go back into move["local"]. The grip stays on the move for the final pose.
        tr = Rig.pose(self, None, move={**move, "grip": {}}, solid=False)
        low, joint = lows(tr, "neck") if "neck" in parts else None, tr["neck"][0] if "neck" in tr else None
        if low and joint:
            flat = V((low.x-joint.x, low.y-joint.y, 0))
            change = -low.z*(amount if low.z < 0 else near(low.z, .05, .12)*down)
            if flat.length > .02*size:
                turned = Matrix.Rotation(max(-.6, min(.6, atan2(change, flat.length))), 3, flat.cross(V((0, 0, 1))))
                for n in ("neck", *self.shell["below"]["neck"]):
                    tr[n] = joint+turned @ (tr[n][0]-joint), turned @ tr[n][1]
        self._push_out(tr, {}, 4, height)
        for arm in self.shell["arms"]:
            first, second, hand = self.limbs[arm]["bones"]
            for _ in range(3):                          # The elbow gives way. A hand that carries weight keeps its angle.
                elbow, wrist = (-z*(amount if z < 0 else near(z, .05, .12)*down) for z in (lows(tr, second).z, lows(tr, hand).z))
                if max(abs(elbow), abs(wrist)) < .001*size:
                    break
                self._bring(tr, arm, tr[first][0], tr[second][0]+V((0, 0, elbow)), tr[hand][0]+V((0, 0, wrist)))
        local = {n: (tr[parent][1].transposed() if parent else Matrix.Identity(3)) @ tr[n][1] for n, (parent, *_) in self.joints.items()}
        return {**pose, "move": {**move, "local": local, "lifted": True}, "ground": height}

    def _parts(self):
        """Spots on the parts that come to rest one after the other when a person lies down."""
        if not hasattr(self, "shell"):
            self._shell()
        if not self.shell:
            raise ValueError("Only a bound rig with human arms can sit or lie. Set at and turn by hand for this one.")
        s = self.shell
        if "parts" not in s:
            points, weights = (np.concatenate(some) for some in zip((s["body"][0], s["body"][2]), *((p, w) for p, w, *_ in s["arms"].values())))
            own, names = weights.argmax(1), s["names"]
            wanted = {"trunk": [self.root, "spine", "chest"], "neck": ["head", *s["below"]["head"]]}
            for limb, spec in self.limbs.items():
                first, second, last = spec["bones"]
                if spec["planted"]:
                    wanted[limb] = [second, last, *s["below"][last]]
                else:
                    wanted.update({second: [second], last: [last, *s["below"][last]]})
            s["parts"] = {}
            for part, bones in wanted.items():
                on = np.isin(own, [names.index(n) for n in bones if n in names])
                if on.sum() > 5:
                    s["parts"][part] = points[on], weights[on]
        return s["parts"]

    def _lowest(self, tr, part):
        spots = self._placed(tr, *self._parts()[part])
        order = np.argsort(spots[:, 2])[max(0, len(spots)//200):]
        return V(spots[order[:max(1, len(spots)//60)]].mean(0))

    def _size(self):
        return max(max(a.z, b.z) for _, a, b in self.plan.values())

    def cling(self, bar, place, way="under", thick=.03, hug=None, swing=0., kick=0., head=1, step=None, free=(), **pose):
        """Settings for pose() that hold on to a branch, a rope, a pole, a trunk or a ledge with hands and feet.

        bar     points along the middle of it, two or more, or along the edge of a ledge
        place   meters from the first point to the middle of the body, or to the middle between the hands when it dangles. Change it over
                time to climb or crawl along: hands and feet let go and grab again by turns.
        way     "under" hangs below the bar on hands and feet, "on" lies on top. A direction such as (0, 1, 0) is the side of a pole or trunk
                on which the body is. "hang" dangles by the hands, "ledge" hangs from an edge. Those two take yaw, the heading of the body.
        thick   radius of the bar in meters
        hug     1 with the belly against the bar, 0 with long arms and legs. For hang 1 is pulled up.
        swing   degrees the body swings around the bar. kick: degrees free legs kick, left and right in turns.
        head    1 with the head toward the last point, -1 toward the first
        step    meters from hold to hold
        free    limbs that let go and hang down. An arm in reach or in hands() is free too."""
        return climb.cling(self, bar, place, way, thick, hug, swing, kick, head, step, free, **pose)

    def alive(self, seconds, **pose):
        """Add breathing, small shifts of weight and glances to settings for pose(). Nobody stands perfectly still.
        Pass the time in the film. Use it on every frame of a shot, also around walk() and wave()."""
        now = seconds+20*self._vary("time")
        drift = lambda period, k=0: sin(2*pi*(now/(period*(1+.12*self._vary(k)))+self._vary(k+1)))
        size = min((self.leg_length(n) for n, spec in self.limbs.items() if spec["planted"]), default=1.)
        breath, side = drift(3.6, 1), .7*drift(7.4, 3)+.3*drift(4.3, 5)
        look, nod = .65*drift(8.3, 7)+.35*drift(3.9, 9), .6*drift(5.9, 11)+.4*drift(3.1, 13)
        add = {self.root: (0, 1.1*side, 0), "spine": (.3*nod, -1.3*side, 0), "chest": (-1.1*breath, -.4*side, .5*look),
               "neck": (.5*breath, .3*side, .6*look), "head": (.5*breath+1.0*nod, .8*side, 2.0*look)}
        for n, spec in self.limbs.items():
            if "palm" in spec:
                s, upper = 1 if self.joints[spec["bones"][0]][1].x >= 0 else -1, spec["bones"][0]
                add[self.joints[upper][0]] = (0, -s*(1.3+1.1*breath), 0)
                add[upper] = (.9*drift(6.1, 15+s), s*(1.3+1.1*breath)+.4*side, 0)
                add[spec["bones"][1]] = (-1.1-.9*drift(5.2, 19+s), 0, 0)
        add = {bone: tuple(self.lively*a for a in angles) for bone, angles in add.items()}
        side, breath = self.lively*side, self.lively*breath
        turn, grip = dict(pose.get("turn") or {}), dict(pose.get("grip") or {})
        for bone, angles in add.items():
            if bone in self.joints:
                turn[bone] = tuple(a+b for a, b in zip(angles, turn.get(bone, (0, 0, 0))))
        for arm in self.curl:
            grip[arm] = grip.get(arm, (pose.get("move") or {"grip": {}})["grip"].get(arm, 0))+.05*drift(4.7, 23+len(arm)+(self.joints[f"{arm} hand"][1].x > 0))
        if pose.get("move"):                            # A recorded person already shifts their weight.
            return {**pose, "turn": {**(pose.get("turn") or {}), "chest": add["chest"]} if "chest" in self.joints else pose.get("turn"), "grip": grip}
        yaw, at = pose.get("yaw", 0.), V(pose.get("at", (0, 0, 0)))
        reach = {**self._stay(at, yaw), **(pose.get("reach") or {})}
        at += Matrix.Rotation(radians(yaw), 3, "Z") @ V((-.013*size*side, 0, -.002*size-.0015*size*breath))
        return {**pose, "at": at, "turn": turn, "grip": grip, "reach": reach}

    def wave(self, u, at=(0, 0, 0), yaw=0., arm="arm.R", times=3, big=None):
        """Settings for pose() that raise a human hand, wave it and lower it, with u from 0 to 1. Allow about 3 seconds.
        big is 1 for a calm adult and 2 when the whole body takes part. Made-up characters wave big by themselves."""
        spec = self.limbs.get(arm, {})
        if "palm" not in spec:
            raise ValueError(f"No human arm called {arm}. Use: {', '.join(n for n, spec in self.limbs.items() if 'palm' in spec) or 'rigs.person()'}")
        a, b, c = (self.joints[bone][1] for bone in spec["bones"])
        long, s = (b-a).length+(c-b).length, 1 if a.x >= 0 else -1
        at, face = V(at), Matrix.Rotation(radians(yaw), 3, "Z")
        late = .05+.05*self._vary("late")               # Nobody in a group starts or swings at the same moment.
        u = min(1., max(0., (u-late)/(1-late)))
        up = ease(u/.20)*(1-ease((u-.78)/.22))
        run = min(1., max(0., (u-.16)/.62))
        more = max(0., min(1.5, (self.lively if big is None else big)-1))         # The first swing is shy, the next ones are big.
        busy, beat = ease((u-.14)/.10)*(1-ease((u-.70)/.14))*(1-.4*run+more*(.75*sin(pi*min(1., 1.1*run))-.25)), 2*pi*times*(1+.14*self._vary("beat"))*(run+.05*sin(2*pi*run))+1.4*self._vary("phase")
        # The body prepares the lift, gives with it and follows the hand.
        lean, sway = ease(u/.14)*(1-ease((u-.72)/.28)), sin(beat-.9)*busy
        size = min((self.leg_length(n) for n, limb in self.limbs.items() if limb["planted"]), default=1.)
        wide = 1+min(.55, max(0., 4*self._stout(arm)-.36))   # A short, thick arm cannot fold as far.
        high = V((a.x+s*(.43+.05*self._vary("out"))*long*wide, a.y-.20*long*wide, a.z+(.17+.06*self._vary("high"))*long*wide))
        past = self._beside(arm)+(.27+.35*more)*long    # A hand in front of a broad head or a hanging ear cannot be seen.
        if s*high.x < past:
            high.x = s*min(past, abs(a.x)+.74*long)
            high.z = max(high.z, a.z+.30*long)
        high.z += .22*more*long
        point = c.lerp(high, up)+V((s*(.10+.05*more+.02*self._vary("wide"))*long*sin(beat)*busy, -.16*long*sin(pi*up), 0))
        point.x -= s*(.018*size*lean+.05*more*long*up)
        if more and (point-a).length > .9*long:         # The elbow never locks.
            point = a+(point-a).normalized()*(.9*long+.06*long*(1-exp(-((point-a).length/long-.9)/.06)))
        shoulder, other = self.joints[spec["bones"][0]][0], [n for n, limb in self.limbs.items() if "palm" in limb and n != arm]
        turn = {self.root: (0, 1.6*s*lean, 0), "spine": (0, -(2.4*lean+.5*sway)*s, -1.5*s*lean), "chest": (-1.0*lean, -(1.6*lean+.8*sway)*s, -2.5*s*lean),
                shoulder: (0, -1.2*s*sway, 0), "neck": (0, 1.2*s*lean, 1.5*s*lean), "head": (1.5*lean, (4.0*up+1.2*sway)*s, 2.5*s*lean)}
        for n in other:
            turn[self.limbs[n]["bones"][0]] = (-2.5*lean+.8*sway, 1.5*s*lean, 0)
            turn[self.limbs[n]["bones"][1]] = (-4*lean, 0, 0)
        tall = min(self._size(), 4*size)
        dip = more*tall*(.035*sin(pi*min(1., u/.18))**2+.014*busy*(1-cos(2*beat))/2)      # Into the knees before the arm goes up, and with every swing.
        for bone, tilt in ((self.root, 3.2), ("spine", -3.), ("chest", -4.), ("neck", 1.5), ("head", 6.5)) if more else ():
            nod, side, twist = turn.get(bone, (0, 0, 0))
            turn[bone] = nod+(4*more*sin(pi*min(1., u/.18))**2 if bone in ("chest", "head") else 0), side+more*tilt*s*sway, twist
        for n in other if more else ():                 # The free hand comes up to the belly a little.
            first, second, _ = self.limbs[n]["bones"]
            turn[first], turn[second] = tuple(x+y for x, y in zip(turn[first], (6*more*lean, 0, 0))), (turn[second][0]-16*more*lean-3*more*sway, 0, 0)
        out = dict(at=at+face @ V((-s*(.018*lean*size+.014*more*sway*tall), 0, -.003*lean*size-dip)), yaw=yaw, reach=self._stay(at, yaw), grip={arm: -.6*up} if arm in self.curl else {},
                   turn={bone: angles for bone, angles in turn.items() if bone in self.joints})
        # Solve the arm once and hand it over as joint angles, so the raised hand moves with the body.
        tr = self.pose(None, **{**out, "reach": {**out["reach"], arm: at+face @ point}}, palm={arm: face @ V((-.2*s, -1, 0)).normalized()*up},
                       foot={arm: ((13+9*more)*sin(beat-.7-.2*more)*busy, -24*s*up, 0)})
        out["shrug"] = False
        for bone in (shoulder, *spec["bones"]):
            out["turn"][bone] = tuple(degrees(x) for x in (tr[self.joints[bone][0]][1].transposed() @ tr[bone][1]).to_euler("XYZ"))
        return out

    def _beside(self, arm):
        """How far the head, its ears and its hair stand out on the side of an arm, where a raised hand would be."""
        if not hasattr(self, "shell"):
            self._shell()
        if not self.shell or "head" not in self.joints:
            return 0.
        points, _, weights = self.shell["skin"]
        a, own = self.joints[self.limbs[arm]["bones"][0]][1], ["head", *self.shell["below"]["head"]]
        on = weights[:, [self.shell["names"].index(n) for n in own]].sum(1) > .5
        s, top = 1 if a.x >= 0 else -1, a.z+1.2*(self.joints[self.limbs[arm]["bones"][2]][1]-a).length
        level = lambda some: some[(some[:, 2] > a.z) & (some[:, 2] < top), 0]*s
        far = float(level(points[on]).max(initial=0.))
        for ob in {ob.name: ob for ob in (getattr(self, "hair", None), getattr(self, "strands", None)) if ob}.values():
            spots = ob.data.vertices if ob.type == "MESH" else ob.data.points
            hair = level(_mesh_points(ob.data, "co" if ob.type == "MESH" else "position", spots, 3))
            far = max(far, float(np.quantile(hair, .97)) if len(hair) else 0.)      # Without single strands that stray.
        return far

    def _stout(self, arm):
        """How thick a forearm is for the length of the arm. About .07 for people."""
        if not hasattr(self, "shell"):
            self._shell()
        if not self.shell:
            return .07
        points, _, along, _ = self.shell["arms"][arm]
        a, b, c = (np.array(self.plan[n][1]) for n in self.limbs[arm]["bones"])
        own = (along > 1.2) & (along < 1.8)
        return float(np.median(_segment(points[own], b, c)))/(np.linalg.norm(b-a)+np.linalg.norm(c-b)) if own.sum() > 8 else .07

    def _step(self, legs):
        """How far a relaxed step goes. Short legs with big feet reach out, or they would patter on the spot."""
        size, toes = min(self.leg_length(n) for n in legs), [self.limbs[n].get("toes") for n in legs]
        foot = max(((self.joints[t][2]-self.joints[self.limbs[n]["bones"][2]][1]).xy.length for n, t in zip(legs, toes) if t), default=0)
        return max(.66*size, min(size, 1.35*foot))

    def walk_time(self, start, end, stride=None):
        """How many seconds a relaxed walk() between two points takes. Shorter legs step a little faster."""
        legs = [n for n, spec in self.limbs.items() if spec["planted"]]
        steps = max(2, ceil((V(end)-V(start)).length/(stride or self._step(legs))-1e-6)+1)
        return steps*.58*(min(self.leg_length(n) for n in legs)/.85)**.28

    def go(self, t, stops, **how):
        """Pose settings at second t for a way with several stops, [(second, place), ...]. The same place twice is a pause.
        Much time for a short way gives small, careful steps, and little time long, quick ones, so the times tell how someone feels:
        rig.go(t, [(0, a), (1.5, b), (2.2, b), (4.5, c)]). how goes to walk(). Before the first stop and after the last one the character stands."""
        stops = [(float(when), V(place)) for when, place in stops]
        if not stops or any(b[0] <= a[0] for a, b in zip(stops, stops[1:])):
            raise ValueError("Give stops in order, each with a later second: [(0, a), (1.5, b), (2.2, b), (4.5, c)]")
        long, yaws = min(self.leg_length(n) for n, spec in self.limbs.items() if spec["planted"]), []
        for (_, a), (_, b) in zip(stops, stops[1:]):    # During a pause someone looks where they were going.
            yaws.append(degrees(atan2(b.x-a.x, a.y-b.y)) if (b-a).xy.length > 1e-4 else None)
        known = [y for y in yaws if y is not None] or [0.]
        for i, y in enumerate(yaws):
            yaws[i] = y if y is not None else yaws[i-1] if i else known[0]
        parts = []                                      # Walks, pauses and turns on the spot, one after the other: (from, to, a, b, yaw, how far it turns)
        for (first, a), (last, b), yaw in zip(stops, stops[1:], yaws):
            far, old = (b-a).length > 1e-4, parts[-1][4] if parts else yaw
            by = (yaw-old+180) % 360-180
            if far and abs(by) > 12:
                need, pause = .3+abs(by)/240, parts[-1] if not parts[-1][5] and parts[-1][2] == parts[-1][3] else None
                if pause and pause[1]-pause[0] > .35:   # Turn at the end of a pause, or before the first step.
                    when = max(pause[0], first-need)
                    parts[-1] = (pause[0], when, *pause[2:])
                else:
                    when, first = first, first+min(need, .4*(last-first))
                parts.append((when, first, a, a, old, by))
                old = yaw
            parts.append((first, last, a, b, yaw if far else old, 0.))
        if not parts or t < parts[0][0]:
            return dict(at=tuple(stops[0][1]), yaw=known[0])
        first, last, a, b, yaw, by = next((part for part in parts if t < part[1]), parts[-1])
        u, far = min(1., (t-first)/max(1e-6, last-first)), (b-a).length
        if by:
            return self._turn_round(a, yaw, by, u)
        if far < 1e-4 or t >= last:
            return dict(at=tuple(b), yaw=yaw)
        steps = max(2, round((last-first)/(.58*(long/.85)**.28)), ceil(far/(.95*long))+1)
        if (last-first)/steps < .2:
            raise ValueError(f"{far:.1f} m in {last-first:.1f} seconds is too fast for a walk. Allow about {self.walk_time(a, b):.1f} seconds.")
        return self.walk(a, b, u, **{"stride": far/(steps-1), **how})

    def _turn_round(self, at, yaw, by, u):
        """A turn on the spot with small steps. The foot on the side of the turn goes first."""
        legs = sorted((n for n, spec in self.limbs.items() if spec["planted"]), key=lambda n: -self.home(n).x*by)
        if len(legs) == 4:                              # Animals step crosswise.
            legs = [legs[k] for k in (0, 3, 1, 2)]
        rounds, size, share = ceil(abs(by)/70), min(self.leg_length(n) for n in legs), 1.04/max(2, len(legs))
        now, reach, foot = yaw+by*ease(u), {}, {}
        for k, n in enumerate(legs):
            x = min(rounds, max(0., rounds*u))
            step = min(int(x), rounds-1)
            f = min(1., max(0., (x-step-(1-share)*k/max(1, len(legs)-1))/share))
            own = yaw+by*(step+ease(f))/rounds
            _, ankle, tip = self.joints[self.limbs[n]["bones"][2]]
            ball = V((tip.x-ankle.x, tip.y-ankle.y, 0))     # A foot turns around its ball.
            reach[n] = at+Matrix.Rotation(radians(own), 3, "Z") @ (self.home(n)+ball)-Matrix.Rotation(radians(now), 3, "Z") @ ball+Z*.09*size*sin(pi*f)
            foot[n] = (12*sin(pi*f), 0, own-now)
        side = sin(2*pi*rounds*u)*(1 if self.home(legs[0]).x < 0 else -1)
        lean = Matrix.Rotation(radians(now), 3, "Z") @ V((.02*size*side*sin(pi*u), 0, -.012*size*sin(pi*u)))
        lead = by*min(.35, 25/abs(by))*sin(pi*u)*(1-u)                  # The head looks first.
        return dict(at=at+lean, yaw=now, reach=reach, foot=foot, turn={"head": (0, 0, lead)} if "head" in self.joints else {})

    def walk(self, start, end, u, gait="walk", stride=None, lift=None, bounce=1.):
        """Pose settings for walking from start to end, with u from 0 to 1. Feet stay planted between steps.
        Use gait='trot' for a faster animal. Change the result before passing it to pose()."""
        legs = [n for n, spec in self.limbs.items() if spec["planted"]]
        if not legs:
            raise ValueError("This plan has no legs")
        if gait not in ("walk", "trot"):
            raise ValueError("Choose walk or trot")
        if len(legs) == 2 and all("toes" in self.limbs[n] for n in legs):
            return self._stroll(V(start), V(end), min(1., max(0., u)), legs, stride, lift, bounce)
        start, end = V(start), V(end)
        path = end-start
        far = path.length
        yaw = degrees(atan2(path.x, -path.y)) if path.xy.length > 1e-6 else 0.
        face = Matrix.Rotation(radians(yaw), 3, "Z")
        # Order legs from back to front on each side. Neighbors on one side step in turn, sides alternate.
        size = min(self.leg_length(n) for n in legs)
        order = {}
        for s in (1, -1):
            row = sorted((n for n in legs if (self.home(n).x >= 0) == (s > 0)), key=lambda n: -self.home(n).y)
            for i, n in enumerate(row):
                gap = .5 if gait == "trot" or len(legs) > 4 else 1/max(len(legs), 1)
                order[n] = (.0 if s > 0 else .5)+gap*i
        duty = .5 if gait == "trot" else .62 if len(legs) == 2 else .68
        stride = stride or .75*size/duty*(1.15 if gait == "trot" else 1)
        lift = .16*size if lift is None else lift
        # The feet start half a step before the body and finish after it, so both ends stand at rest.
        first, total = -duty/2*stride, far+stride
        gone = first+total*min(1., max(0., u))
        soft = .3*stride

        def ramp(x):
            return 0. if x < -soft else x if x > soft else (x+soft)**2/(4*soft)
        body = ramp(gone)-ramp(gone-far)
        direction = path.normalized() if far > 1e-6 else V()
        cycle = gone/stride
        reach, foot = {}, {}
        for n in legs:
            c = cycle+order[n]
            k = floor(c+1e-9)
            a, b = (min(far, max(0., (j+duty/2-order[n])*stride)) for j in (k, k+1))
            begin = max(k+duty, first/stride+order[n])
            f = min(1., max(0., (c-begin)/(k+1-begin)))
            high = sin(pi*f)*min(1., abs(b-a)/(.3*stride))
            reach[n] = start+direction*(a+(b-a)*ease(f))+face @ self.home(n)+Z*lift*high
            foot[n] = 26*sin(pi*min(1., 1.4*f))*high
        moving = ease(min(1., (gone-first)/(.6*stride), (first+total-gone)/(.6*stride)))*bounce
        beat = 2*pi*(cycle-duty/2+.25)
        side, along = sin(beat)*moving, cos(beat)*moving
        # Lowest while the legs are spread, highest as one passes under the body.
        out = dict(at=start+direction*body+face @ V((.02*size*side, 0, (-.045-.022*cos(2*beat))*size*moving)),
                   yaw=yaw, reach=reach, foot=foot, turn={}, curve={})
        twist = 6 if len(legs) == 2 else 3
        out["turn"][self.root] = (0, -2.5*side, -3*along)
        if "chest" in self.joints:
            out["turn"]["chest"] = (0, 2.5*side, twist*along)
        if "head" in self.joints:
            out["turn"]["head"] = (2*cos(2*beat)*moving, 0, (3-twist)*along)
        if "tail" in self.plan.chains:
            out["curve"]["tail"] = (4*cos(2*beat)*moving, 0, 26*sin(beat-.9)*moving)
        for n, spec in self.limbs.items():
            if not spec["planted"]:  # Arms swing against the leg on their side.
                swing = 24*(1 if self.home(n).x >= 0 else -1)*along
                out["turn"][spec["bones"][0]] = (swing, 0, 0)
                out["turn"][spec["bones"][1]] = (-10*moving+.4*min(0., swing), 0, 0)
        return out

    def on(self, ground, tilt=True, **pose):
        """Put a pose on uneven ground: pose(f, **rig.on(hill, **rig.walk(here, there, u))). Works around walk(), act(), alive() and any other
        settings that were meant for a flat floor at height 0. Feet land on the ground and tilt with it, swinging feet clear it, and the
        body follows its height and leans into the slope. ground is an object, several, or a function of x and y that gives the height.
        Heights in the pose count from the ground. Call it last, only hands() goes around it. Use tilt=False for stairs."""
        import land
        things = ground if isinstance(ground, (list, tuple)) else [ground]

        def level(p):
            found = [z for z in (thing(p.x, p.y) if callable(thing) else land.height(thing, p.x, p.y) for thing in things) if z is not None]
            if not found:
                raise ValueError(f"{self.rig.name} is at ({p.x:.2f}, {p.y:.2f}), where there is no ground")
            return max(found)
        legs = [n for n, spec in self.limbs.items() if spec["planted"]]
        if not legs:
            raise ValueError("This plan has no legs")
        out, move, at = dict(pose), pose.get("move"), V(pose.get("at") or (0, 0, 0))
        face, size = Matrix.Rotation(radians(pose.get("yaw") or 0), 3, "Z"), min(self.leg_length(n) for n in legs)

        def broad(p):
            """The height without small bumps, as a body feels it."""
            some = [(1-.5*a*a-.5*b*b, level(p+face @ V((.3*b*size, .5*a*size, 0)))) for a in (-1, -.5, 0, .5, 1) for b in (-1, 0, 1)]
            return sum(w*z for w, z in some)/sum(w for w, _ in some)
        reach, floor, feet, needs = dict(pose.get("reach") or {}), {}, {}, []
        for n in legs:
            ankle, tip = self.joints[self.limbs[n]["bones"][2]][1:]
            rest = V((0, 0, ankle.z))
            if move:
                goal = move["feet"][n][0]-rest
            else:
                goal = V(reach[n]) if n in reach else V((at.x, at.y, 0))+face @ self.home(n)
            high, long = ease(max(0., goal.z)/(.08*size)), max(.08*size, 1.4*(tip-ankle).xy.length)
            along = face if not move else Matrix.Rotation(atan2(*(move["feet"][n][1] @ V((0, -1, 0))).xy*V((1, -1))), 3, "Z")
            heel, toe, one, two = (goal+along @ V(p)*long for p in ((0, .25, 0), (0, -.75, 0), (.2, -.25, 0), (-.2, -.25, 0)))
            if tilt:
                back, front, sides = level(heel), level(toe), (level(one), level(two))
                lean = max(-.8, min(.8, (front-back)/long)), max(-.5, min(.5, (sides[0]-sides[1])/(.4*long)))
                under = back+.25*lean[0]*long+max(0., (sides[0]+sides[1])/2-(front+back)/2)
                normal = along @ V((-lean[1], lean[0], 1))
            else:
                under, normal = level(goal+along @ V((0, -.3, 0))*long), V((0, 0, 1))
            if high:                                            # On its way over stones a foot stays above all of them.
                most = max(level(goal+V((cos(a), sin(a), 0))*.14*size) for a in (0, 1.05, 2.09, 3.14, 4.19, 5.24))
                under, normal = under+1.4*max(0., most-under)*high, Z.lerp(normal.normalized(), 1-.4*high)
            normal.normalize()
            lean = Z.rotation_difference(normal).to_matrix()
            needs.append((n, goal+rest, goal+V((0, 0, under))+lean @ rest))
            if move:
                _, turned, toes, bend = move["feet"][n]
                feet[n] = goal+V((0, 0, under))+lean @ rest, lean @ turned, None if toes is None else lean @ toes, bend
            else:
                reach[n], floor[n] = goal+V((0, 0, under)), (under, normal)
        turn = dict(pose.get("turn") or {})

        def more(bone, *angles):
            turn[bone] = tuple(a+b for a, b in zip(turn.get(bone, (0, 0, 0)), angles))
        rows = sorted((self.home(n) for n in legs), key=lambda p: p.y)
        front, back = rows[0], rows[-1]
        if back.y-front.y > .5*size:                            # The back of an animal lies along the slope.
            ends = [broad(at+face @ V((0, p.y, 0))) for p in (front, back)]
            rise = (ends[0]-ends[1])/(back.y-front.y)
            height = ends[1]+rise*(back.y-self.joints[self.root][1].y)
            wide = max(abs(p.x) for p in rows)
            cant = broad(at+face @ V((wide, 0, 0)))-broad(at-face @ V((wide, 0, 0))) if wide > .02*size else 0
            pitch = degrees(atan2(rise, 1))
            more(self.root, -pitch, -.6*degrees(atan2(cant, 2*wide or 1)), 0)
            if "head" in self.joints:
                more("head", .6*pitch, 0, 0)
            crouch, forward = (.7, .15), -.2*rise
        else:
            height, ahead = broad(at), face @ V((0, -.6*size, 0))
            pitch = degrees(atan2(broad(at+ahead)-broad(at-ahead), 1.2*size))
            crouch, forward, lean = (.3, .03), .2*_soft(tan(radians(pitch)), .1), (.5 if pitch > 0 else .2)*pitch
            bones = [n for n in ("spine", "chest") if n in self.joints]
            for n in bones:
                more(n, lean/len(bones), 0, 0)
            if bones and "head" in self.joints:
                more("head", -.6*lean, 0, 0)
        out.update(turn=turn)

        def place(z):
            by = face @ V((0, -forward*size, 0))+V((0, 0, z))   # Uphill the weight goes over the front foot.
            out["at"] = at+by
            if move:
                out["move"] = {**move, "root": move["root"]+by, "feet": feet}
            else:
                out.update(reach=reach, floor=floor)
        place(height)
        # Knees bend on a slope, most of all downhill, and as far as it takes for every foot to reach the ground.
        steep = tan(radians(pitch))
        sink = size*(crouch[0]*_soft(-steep, .1)+crouch[1]*_soft(steep, .1))
        was, now = (self.pose_only(self._plain(p)) for p in (pose, out))
        for n, *spots in needs:
            lacks = []
            for tr, foot in zip((was, now), spots):
                hip = tr[self.limbs[n]["bones"][0]][0]
                lacks.append(_soft(hip.z-foot.z-max(.3*size, max(0., (self.leg_length(n))**2-(foot-hip).xy.length_squared)**.5), .12*size))
            ahead = (face @ V((0, -1, 0))).dot(foot-hip)        # The heel of a foot behind the body may lift instead.
            sink = max(sink, (.2+.8*ease(1+ahead/(.3*size)))*(1 if "heel" in self.limbs[n] else .4)*(lacks[1]-lacks[0]))
        place(height-min(.3*size, sink))
        for n, (ankle, turned, toes, bend) in feet.items():
            upper, _, end = self.limbs[n]["bones"]
            hip, foot = now[upper][0]-V((0, 0, min(.3*size, sink))), self.joints[end]
            ball, side, most = ankle+turned @ (foot[2]-foot[1]), turned @ V((1, 0, 0)), .999*self.leg_length(n)
            tries = [Matrix.Rotation(radians(k/2), 3, side) for k in range(120)] if (ankle-hip).length > most else []
            best = min(tries, key=lambda r: (max(0., (ball+r @ (ankle-ball)-hip).length-most), r.to_quaternion().angle), default=None)
            if best:
                feet[n] = ball+best @ (ankle-ball), best @ turned, toes, bend
        return out

    def _stroll(self, start, end, u, legs, stride, lift, bounce):
        """A person's walk. The heel lands first and the foot leaves the ground from its toes."""
        path, size = end-start, min(self.leg_length(n) for n in legs)
        n = max(2, ceil(path.length/(stride or self._step(legs))-1e-6)+1)
        step = path.length/(n-1)/size
        yaw = degrees(atan2(path.x, -path.y)) if path.xy.length > 1e-6 else 0.
        face = Matrix.Rotation(radians(yaw), 3, "Z")
        t = u*n
        k = min(int(t), n-1)
        phase = t-k
        weight, fade = sin(pi*phase), ease(t)*ease(n-t)
        full = min(1., step/.40)

        def on_path(i):
            return start+path*min(1., max(0., i/(n-1)))
        def push(i):
            return 25*full if 0 < i < n else 0.
        def land(i):
            return -14*full if 0 <= i < n-1 else 0.
        out = dict(yaw=yaw, reach={}, foot={}, turn={}, curve={})
        legs = sorted(legs, key=lambda name: -self.home(name).x)
        for i, name in enumerate(legs):
            moving = i == k % 2
            j = k if moving else k-1
            a, b = on_path(j-1), on_path(j+1)
            drop = 0.
            if moving:  # The toes trail just after they leave the ground. The foot rises only enough to clear it.
                drop = (7+20*full*(0 < k < n))*ease(phase/.30)*(1-ease((phase-.26)/.42))
                roll = push(k)*(1-ease(phase/.30))+land(k)*ease((phase-.5)/.42)
            else:
                roll = push(k+1)*ease((phase-.56)/.44)+land(k-1)*(1-ease(phase/.20))
            _, ball, tip = self.joints[self.limbs[name]["toes"]]
            high = (tip-ball).length*sin(radians(drop))+(lift or .031*size)*weight**1.3 if moving else 0.
            out["reach"][name] = a+(b-a)*(ease(phase) if moving else 1.)+face @ self.home(name)+Z*high
            out["foot"][name] = roll+drop
        # Steady speed through the walk, easing in and out.
        along = .5*t*t if t < 1 else n-1-.5*(n-t)**2 if t > n-1 else t-.5
        # The body sways over the standing foot. It gathers and settles that sway instead of starting or stopping dead.
        side, swing = sin(pi*t)*ease(2*t)*ease(2*(n-t)), cos(pi*t)*fade
        # Short legs far apart carry the whole body over each foot. A slim adult has 0 of this waddle, a round monster 1.
        rock = fade*bounce*full*min(1., max(0., (max(abs(self.home(n).x) for n in legs)/size/.13-1)/2.2))
        more = max(0., min(1.2, self.lively-1))*fade*full       # Made-up characters bounce and swing more than people.
        # The hips ride on the standing leg, which is nearly straight when its heel lands and when the body passes over it, as real ones are.
        # Hips that stay too low make a person sneak on bent knees. Legs that stand bent, as those of many animals, keep that.
        joints = [[self.joints[b][1] for b in self.limbs[n]["bones"]] for n in legs]
        usual = min((c-a).length/((b-a).length+(c-b).length) for a, b, c in joints)
        reach = lambda far, long: max(.05, long*long-far*far)**.5
        low, high = reach(min(.9, step/2), min(.998, usual+.01)), min(.9955, usual)
        hips = low+(high-low)*weight**2-.035*more*cos(2*pi*(phase-.15))           # Lively ones dip after the landing and rise before the next.
        far = reach(hypot(step*(phase-.5), (.040+.12*rock)*side), .998)+step*step/6*(1-weight)
        hips = .5*(hips+far-hypot(hips-far, .006))                                # The lower of the two, without a jolt where they cross.
        out["at"] = on_path(along)+face @ V((-(.040+.12*rock)*size*side, 0, (hips-usual)*size*fade*bounce))
        lean, twist, roll, tilt = (1.2+3*full)*fade, 6*swing, 2.6*side*fade*bounce, 2*side*fade*bounce
        turn = {self.root: (0, roll-10*rock*side, -5*rock*swing), "spine": (.44*lean, .56*tilt-.8*roll+2*rock*side, .4*twist), "chest": (.56*lean, .44*tilt-.2*roll, .6*twist),
                "head": (-.67*lean, -tilt+4.5*rock*side, -.4*twist+2*rock*swing)}
        for name, spec in self.limbs.items():
            if not spec["planted"]:  # Arms swing against the leg on their side.
                forward = (1 if self.home(name).x >= 0 else -1)*swing*full
                turn[spec["bones"][0]] = (-15*(1+more)*forward+2*fade, 6*rock*sin(pi*t-.5), 0)   # Arms hang on while the body rocks.
                turn[spec["bones"][1]] = (-4*fade-13*(1+1.2*more)*max(0., forward), 0, 0)
        out["turn"] = {bone: angles for bone, angles in turn.items() if bone in self.joints}
        return out
