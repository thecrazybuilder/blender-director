"""Give any character a skeleton that bends smoothly: people, animals, creatures, robots, plants.

    plan = rigs.animal(length=.9, height=.6)       # or rigs.person(...), or an empty rigs.Plan()
    plan.chain('ear.L', 'head', [(.05, -.5, .7), (.07, -.5, .8)])
    fox = rigs.Rig('Fox', scene, plan, [body, eyes])
    fox.pose(1, turn={'head': (0, 0, 25)}, reach={'front.L': (.1, -.4, .15)})

Characters face -Y with their left on +X. Z is up and the ground is z = 0. Units are meters and degrees.
"""
from math import atan2, ceil, cos, degrees, floor, pi, radians, sin

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

V = Vector
Z = V((0, 0, 1))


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


# Skeleton plans

class Plan(dict):
    """Bones as {name: (parent, start, end)} plus the limbs that can reach for a point."""

    def __init__(self):
        super().__init__()
        self.limbs = {}
        self.chains = {}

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

    def leg(self, name, parent, hip, knee, ankle, toe, bend=None):
        """A leg that keeps its foot where you put it. Draw the knee slightly bent, or pass a bend direction."""
        return self._limb(name, parent, (hip, knee, ankle, toe), ("thigh", "shin", "foot"), bend, True)

    def arm(self, name, parent, shoulder, elbow, wrist, fingertips, bend=None):
        """An arm whose wrist goes where you put it."""
        return self._limb(name, parent, (shoulder, elbow, wrist, fingertips), ("upper", "lower", "hand"), bend, False)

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
        plan.leg("leg"+side, "pelvis", (x, 0, .52*h), (x, -.012*h, .285*h), (x, 0, .05*h), (x, -.10*h, .02*h))
        plan.bone("shoulder"+side, "chest", (.15*w, 0, .80*h), (w, 0, .81*h))
        plan.arm("arm"+side, "shoulder"+side, (w, 0, .81*h), (w+s*.10*h, .01*h, .66*h), (w+s*.19*h, 0, .53*h),
                 (w+s*.23*h, 0, .45*h))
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


def fused(verts, faces, size):
    """Turn overlapping closed shapes into one even skin. Returns points, faces and edges."""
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
    Each area keeps the material of the part it came from. Shapes must be closed. Removes the parts."""
    verts, faces, materials = [], [], []
    for ob in parts:
        points, f, mats = _world_mesh(ob)
        faces += [tuple(len(verts)+i for i in face) for face in f]
        verts += points.tolist()
        materials += mats
    if not faces:
        raise ValueError("The parts have no faces")
    span = np.ptp(np.array(verts), axis=0)
    if np.prod(span/detail+4) > 2e8:
        raise ValueError(f"detail={detail} is too fine for a body of this size. Try {max(span)/200:.3g}")
    tree = BVHTree.FromPolygons(verts, faces)
    points, made, edges = fused(verts, faces, detail)
    if not made:
        raise ValueError("Nothing was left after merging. Use closed shapes or a smaller detail.")
    points = relax(points, edges, smooth, .5)
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points.tolist(), [], made)
    kinds = list(dict.fromkeys(materials))
    for mat in kinds:
        mesh.materials.append(mat)
    owner = np.array([kinds.index(materials[tree.find_nearest(p)[2]]) for p in points.tolist()])
    share = relax(np.eye(len(kinds))[owner], edges, 12)  # Clean borders between colors.
    mesh.polygons.foreach_set("material_index", [int(share[list(f)].sum(0).argmax()) for f in made])
    mesh.polygons.foreach_set("use_smooth", [True]*len(made))
    body = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(body)
    for ob in parts:
        bpy.data.objects.remove(ob)
    return body


def _segment(points, a, b):
    """Distance from each point to its own segment."""
    d = b-a
    t = np.clip(((points-a)*d).sum(-1)/np.maximum((d*d).sum(-1), 1e-12), 0, 1)
    return np.linalg.norm(points-a-t[..., None]*d, axis=-1)


class Field:
    """Bone weights solved through the inside of a body.

    Heat spreads from the bones through a grid of cells, so an arm resting beside the body does not
    pull it, and overlapping parts move together. Open, overlapping and separate shapes all work."""

    def __init__(self, points, faces, heads, tails, cells=26000):
        corners = [np.array(f) for f in faces]
        tris = np.array([(f[0], f[i], f[i+1]) for f in corners for i in range(1, len(f)-1)])
        low, high = points.min(0), points.max(0)
        size = max(high-low)/40
        for _ in range(4):  # Settle on a cell size that gives about the wanted number.
            self.h, self.low = size, low-2.5*size
            shape = tuple(np.ceil((high-low)/size+5).astype(int))
            solid = self._solid(points, tris, shape)
            count = solid.sum()
            if .6*cells < count < 1.5*cells:
                break
            size *= max(.35, min(2.5, (count/cells)**(1/2.6)))
            size = max(size, (np.prod(high-low+4*size)/3e7)**(1/3))
        self.index = np.full(shape, -1)
        cell = np.argwhere(solid)
        self.index[solid] = np.arange(len(cell))
        self.centers = self.low+(cell+.5)*self.h
        steps = np.array([(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)])
        near = np.stack([self.index[tuple((cell+s).T)] for s in steps], 1)
        self.weights = self._heat(near, heads, tails)

    def _solid(self, points, tris, shape):
        a, b, c = (points[tris[:, i]] for i in range(3))
        long = np.sqrt(np.maximum.reduce([((p-q)**2).sum(1) for p, q in ((a, b), (b, c), (c, a))]))
        parts = np.ceil(long/(.6*self.h)).astype(int).clip(1)
        shell = np.zeros(shape, bool)
        for n in np.unique(parts):
            pick = parts == n
            i, j = (g.ravel() for g in np.meshgrid(np.arange(n+1), np.arange(n+1)))
            u, v = (x[i+j <= n, None]/n for x in (i, j))
            for x, y, z in zip(*(np.array_split(p[pick], max(1, pick.sum()*len(u)//2000000)) for p in (a, b, c))):
                spots = x[:, None]*(1-u-v)+y[:, None]*u+z[:, None]*v
                shell[tuple(((spots.reshape(-1, 3)-self.low)/self.h).astype(int).T)] = True
        outside = np.zeros(shape, bool)
        outside[0, 0, 0] = True
        while True:  # Flood the space around the body. What stays dry is inside.
            before = outside.sum()
            for _ in range(8):
                for axis in range(3):
                    o = np.moveaxis(outside, axis, 0)
                    o[1:] |= o[:-1].copy()
                    o[:-1] |= o[1:].copy()
                    outside &= ~shell
            if outside.sum() == before:
                return ~outside

    def _heat(self, near, heads, tails):
        n, bones = len(near), len(heads)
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
            d = _segment(self.centers[seeds], heads[b], tails[b])
            closer = d < far[seeds]
            label[seeds[closer]], far[seeds[closer]] = b, d[closer]
        active = np.flatnonzero(label >= 0)
        while len(active):  # Hand labels to neighbors inside the body while that brings a closer bone.
            to, given = near[active].ravel(), np.repeat(label[active], 6)
            keep = to >= 0
            to, given = to[keep], given[keep]
            d = _segment(self.centers[to], heads[given], tails[given])
            better = d < far[to]-1e-9
            to, given, d = to[better], given[better], d[better]
            order = np.argsort(-d)
            label[to[order]], far[to[order]] = given[order], d[order]
            active = np.unique(to)
        lost = np.flatnonzero(label < 0)  # Pieces that do not touch any bone follow the nearest one.
        if len(lost):
            all_far = np.stack([_segment(self.centers[lost], heads[b], tails[b]) for b in range(bones)])
            label[lost], far[lost] = all_far.argmin(0), all_far.min(0)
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

    def at(self, points):
        """Weights for points on or near the body."""
        spot = (points-self.low)/self.h-.5
        base = np.floor(spot).astype(int)
        part = spot-base
        top = np.array(self.index.shape)-1
        out, total = np.zeros((len(points), self.weights.shape[1])), np.zeros(len(points))
        for corner in np.ndindex(2, 2, 2):
            i = self.index[tuple(np.clip(base+corner, 0, top).T)]
            share = np.where(np.array(corner), part, 1-part).prod(1)*(i >= 0)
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


# Posing

class Keyed:
    """Turns world positions and rotations into bone keys. Shared by Human and Rig."""

    def _rest(self, rig, joints, moving):
        self.rig, self.joints, self.moving = rig, joints, set(moving)
        self.rest = {n: rig.data.bones[n].matrix_local.copy() for n in joints}
        self.local_inv = {n: m.inverted() @ (self.rest[joints[n][0]] if joints[n][0] else Matrix.Identity(4))
                          for n, m in self.rest.items()}
        self.aim = {n: m.to_3x3() for n, m in self.rest.items()}
        self.previous = {}

    def _apply(self, frame, tr):
        world = {}
        for key, (point, turned) in tr.items():
            parent = self.joints[key][0]
            world[key] = Matrix.Translation(point) @ (turned @ self.aim[key]).to_4x4()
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

    def finish(self):
        """Use linear interpolation for densely baked motion."""
        ad = self.rig.animation_data
        if ad and ad.action:
            for layer in ad.action.layers:
                for strip in layer.strips:
                    bag = strip.channelbag(ad.action_slot)
                    for fc in bag.fcurves if bag else ():
                        for pt in fc.keyframe_points:
                            pt.interpolation = "LINEAR"
                        fc.update()
        self.scene.frame_set(self.scene.frame_start)
        return self


class Rig(Keyed):
    """A skeleton bound to finished meshes. Model first, in the pose the plan describes, then bind.

    Small separate pieces such as eyes, teeth and buttons stay rigid. Name other rigid parts in hard as
    {object: bone}. All parts keep their materials and stay separate, editable objects."""

    def __init__(self, name, scene, plan, parts=(), hard=None):
        if scene != bpy.context.scene:
            raise ValueError("Make the supplied scene active first.")
        roots = [n for n, (parent, *_) in plan.items() if parent is None]
        if len(roots) != 1:
            raise ValueError(f"The plan needs exactly one bone without a parent. Found: {', '.join(roots) or 'none'}")
        self.scene, self.plan, self.root, self.misses = scene, plan, roots[0], []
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
        feet = [self.joints[s["bones"][2]][1].z for s in plan.limbs.values() if s["planted"]]
        if feet:
            rig["Sole height"] = feet[0]  # Lets the motion check measure foot slip.
        self.parts = []
        if parts:
            self.bind(parts, hard)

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
                faces += [tuple(sum(map(len, points))+i for i in f.vertices) for f in mesh.polygons]
                points.append(at)
            elif ob.name not in hard:
                raise ValueError(f"{ob.name} has no faces")
        names = list(self.joints)
        if soft:
            heads, tails = (np.array([self.joints[n][i] for n in names]) for i in (1, 2))
            whole = np.concatenate(points)
            field = Field(whole, faces, heads, tails)
            small = .13*max(np.ptp(whole, axis=0))
        for ob, at in soft:
            w = field.at(at)
            edges = _mesh_points(ob.data, "vertices", ob.data.edges, 2, int)
            if len(edges):
                w = relax(w, edges, 2, .5)
            piece = _pieces(len(at), edges)
            if piece.max() or len(soft) > 1:
                for k in range(piece.max()+1):
                    own = piece == k
                    if max(np.ptp(at[own], axis=0)) < small:
                        w[own] = field.at(at[own].mean(0)[None])[0]
            keep = np.argsort(-w, 1)[:, :4]  # Four bones per vertex, which every engine supports.
            top = np.take_along_axis(w, keep, 1)
            top[top < .015] = 0
            top /= top.sum(1, keepdims=True)
            groups = {}
            for column in range(top.shape[1]):
                for bone in np.unique(keep[:, column]):
                    group = groups.get(bone) or groups.setdefault(bone, ob.vertex_groups.get(names[bone]) or ob.vertex_groups.new(name=names[bone]))
                    for i in np.flatnonzero((keep[:, column] == bone) & (top[:, column] > 0)).tolist():
                        group.add((i,), float(top[i, column]), "REPLACE")
            self._attach(ob)
        for ob in parts:
            if ob.name in hard:
                group = ob.vertex_groups.get(hard[ob.name]) or ob.vertex_groups.new(name=hard[ob.name])
                group.add(range(len(ob.data.vertices)), 1., "REPLACE")
                self._attach(ob)
        return self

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
        spec = self.plan.limbs[limb]
        point = self.joints[spec["bones"][2]][1].copy()
        if spec["planted"]:
            point.z = 0
        return point

    def pose(self, frame, at=(0, 0, 0), yaw=0., turn=None, reach=None, foot=None, curve=None):
        """Pose the whole character and key it. Use None as the frame to preview.

        at      where the character stands, with z lifting or lowering the body while its feet stay down
        yaw     heading in degrees
        turn    {bone: (nod, tilt, turn)} in degrees, added to what the bone inherits
        reach   {limb: point} in the world. A foot takes the ground point under its ankle, an arm its wrist.
                Feet without a point stand under the body.
        foot    {limb: degrees} lifts the heel around the toes, or (nod, tilt, turn). Also turns a hand.
        curve   {chain: (nod, tilt, turn)} spread along a tail, ear or tentacle
        """
        turn, reach, foot, curve = (dict(d or {}) for d in (turn, reach, foot, curve))
        for given, known, kind in ((turn, self.joints, "bone"), (reach, self.plan.limbs, "limb"),
                                   (foot, self.plan.limbs, "limb"), (curve, self.plan.chains, "chain")):
            for key in given:
                if key not in known:
                    raise ValueError(f"No {kind} called {key}. Use: {', '.join(known)}")
        for chain, angles in curve.items():
            links = self.plan.chains[chain]
            for link in links:
                turn[link] = tuple(a/len(links)+b for a, b in zip(angles, turn.get(link, (0, 0, 0))))
        at, face = V(at), Matrix.Rotation(radians(yaw), 3, "Z")
        ground = V((at.x, at.y, 0))
        limb_of = {b: (n, i) for n, spec in self.plan.limbs.items() for i, b in enumerate(spec["bones"])}
        tr, solved = {}, {}
        for name, (parent, a, _) in self.joints.items():
            if parent is None:
                point, base = at+face @ a, face
            else:
                above, base = tr[parent]
                point = above+base @ (a-self.joints[parent][1])
            limb, part = limb_of.get(name, (None, 0))
            spec = self.plan.limbs.get(limb)
            solve = limb and (spec["planted"] or limb in reach)
            if solve and part == 0:
                solved[limb] = self._limb(frame, limb, spec, point, base, ground, face, reach.get(limb), foot.get(limb))
            if solve:
                tr[name] = solved[limb][part]
            else:
                extra = foot.get(limb) if part == 2 else None
                if isinstance(extra, (int, float)):
                    extra = (extra, 0, 0)
                tr[name] = point, base @ rotation(turn.get(name, (0, 0, 0))) @ rotation(extra or (0, 0, 0))
        self._apply(frame, tr)
        return tr

    def _limb(self, frame, limb, spec, start, base, ground, face, goal, angles):
        upper, lower, end = spec["bones"]
        a, b, c, tip = self.joints[upper][1], self.joints[lower][1], self.joints[end][1], self.joints[end][2]
        angles = (angles, 0, 0) if isinstance(angles, (int, float)) else angles or (0, 0, 0)
        if spec["planted"]:
            goal = ground+face @ self.home(limb) if goal is None else V(goal)
            sole = V((tip.x, tip.y, min(tip.z, 0)))
            toes = goal+face @ (sole-V((c.x, c.y, 0)))

            def ankle(nod):
                return toes+face @ rotation((nod, *angles[1:])) @ (c-sole)
            # The toes stay where they are. When the leg is too short, the heel lifts like a real step.
            nod, most = angles[0], .9995*((b-a).length+(c-b).length)
            if (ankle(nod)-start).length > most:
                tries = [nod+2*i for i in range(max(1, int((70-nod)/2)+1))]
                far = [(ankle(n)-start).length for n in tries]
                first = next((i for i, d in enumerate(far) if d <= most), None)
                if first is None:
                    nod = tries[far.index(min(far))]
                else:
                    low, nod = tries[first-1], tries[first]
                    for _ in range(14):
                        middle = (low+nod)/2
                        low, nod = (low, middle) if (ankle(middle)-start).length <= most else (middle, nod)
            turned, wrist = face @ rotation((nod, *angles[1:])), ankle(nod)
        else:
            goal = wrist = V(goal)
        bend = (face if spec["planted"] else base) @ spec["bend"]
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
        last = turned if spec["planted"] else second @ rotation(angles)
        return (start, first), (joint, second), (reached, last)

    def leg_length(self, limb):
        a, b, c = (self.joints[n][1] for n in self.plan.limbs[limb]["bones"])
        return (b-a).length+(c-b).length

    def walk(self, start, end, u, gait="walk", stride=None, lift=None, bounce=1.):
        """Pose settings for walking from start to end, with u from 0 to 1. Feet stay planted between steps.
        Use gait='trot' for a faster animal. Change the result before passing it to pose()."""
        legs = [n for n, spec in self.plan.limbs.items() if spec["planted"]]
        if not legs:
            raise ValueError("This plan has no legs")
        if gait not in ("walk", "trot"):
            raise ValueError("Choose walk or trot")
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
        for n, spec in self.plan.limbs.items():
            if not spec["planted"]:  # Arms swing against the leg on their side.
                swing = 24*(1 if self.home(n).x >= 0 else -1)*along
                out["turn"][spec["bones"][0]] = (swing, 0, 0)
                out["turn"][spec["bones"][1]] = (-10*moving+.4*min(0., swing), 0, 0)
        return out
