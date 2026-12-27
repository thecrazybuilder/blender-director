"""Bodies, heads, limbs, hands, paws and feet with real proportions for characters built from shapes. Runs inside Blender.

    plan = rigs.person(1.7)                                 # Or your own plan with the same names for the bones of the trunk.
    parts = anatomy.trunk(plan, skin)                       # Hips, waist, ribs, shoulders and neck.
    parts += anatomy.head(plan, skin, "bear", pale=cream)      # Skull, muzzle, cheeks, brow, nose and ears as one form.
    parts += anatomy.limb(plan, "arm.L", skin)                 # Muscles from the shoulder to the wrist. Before rigs.fuse().
    parts += anatomy.hand(plan, "arm.L", skin, fingers=3)      # A thumb, jointed fingers and their bones.
    parts += anatomy.limb(plan, "leg.L", skin)
    parts += anatomy.foot(plan, "leg.L", skin, toes=3)
    claws = anatomy.claws(plan, horn)                          # Optional. Give them to the rig beside the body.

cartoon.character() puts all of this together in one line."""
from __future__ import annotations

from math import cos, pi, radians, sin, sqrt

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector as V

import autorig

# From the thumb side to the little finger: length for the longest finger, and how far each points to the side in degrees.
FINGERS = {2: ((1., .96), (7, -7)), 3: ((.93, 1., .84), (8, 0, -9)), 4: ((.92, 1., .94, .76), (7, 1, -4, -11))}
TOES = {1: (1.,), 2: (1., .96), 3: (1., 1., .88), 4: (.94, 1., .96, .84), 5: (1., .97, .90, .81, .70)}

# Along the upper and the lower half of a limb: (where, thickness, how far it bulges to the back of the joint).
SHAPES = {"leg": (((0, 1., 0), (.30, .92, -.06), (.70, .72, -.05), (1, .60, 0)), ((0, .60, 0), (.12, .60, .05), (.32, .64, .14), (.62, .48, .08), (1, .40, 0))),
          "arm": (((0, 1., 0), (.22, .92, 0), (.55, .82, -.05), (.86, .66, 0), (1, .64, 0)), ((0, .64, 0), (.24, .72, 0), (.58, .58, 0), (1, .47, 0))),
          "paw": (((0, 1., 0), (.35, .92, .05), (.75, .58, .02), (1, .44, 0)), ((0, .44, 0), (.30, .39, .04), (.70, .30, 0), (1, .29, 0)))}

# Heads. Lengths are shares of the height of the skull.
# muzzle: how far it stands out from the face, snout and root: its radius at the front and where it leaves the face, eyes: their radius,
# apart: from the middle to an eye, brow, cheeks, jaw and chin: 0 for none, 1 for a strong one.
HEADS = {
    "person": dict(muzzle=.0, snout=.13, root=.20, cheeks=.30, brow=.20, jaw=.45, chin=.7, wide=.92, eyes=.105, apart=.165, nose="bulb", ears="human"),
    "cat": dict(muzzle=.10, snout=.125, root=.21, cheeks=.75, brow=.15, jaw=.30, chin=.5, wide=1.12, eyes=.135, apart=.200, nose="button", ears="point"),
    "fox": dict(muzzle=.40, snout=.080, root=.27, cheeks=.85, brow=.20, jaw=.20, chin=.3, wide=1.04, eyes=.100, apart=.180, nose="button", ears="tall"),
    "dog": dict(muzzle=.34, snout=.150, root=.23, cheeks=.35, brow=.45, jaw=.45, chin=.5, wide=.98, eyes=.100, apart=.175, nose="button", ears="flop"),
    "rabbit": dict(muzzle=.17, snout=.150, root=.25, cheeks=.90, brow=.30, jaw=.40, chin=.4, wide=.98, eyes=.115, apart=.210, nose="button", ears="long"),
    "squirrel": dict(muzzle=.19, snout=.095, root=.23, cheeks=.95, brow=.20, jaw=.20, chin=.3, wide=1.02, eyes=.145, apart=.215, nose="button", ears="tuft"),
    "mouse": dict(muzzle=.32, snout=.055, root=.27, cheeks=.80, brow=.05, jaw=.10, chin=.1, wide=1.02, eyes=.105, apart=.185, nose="button", ears="dish"),
    "bear": dict(muzzle=.22, snout=.150, root=.22, cheeks=.70, brow=.40, jaw=.50, chin=.5, wide=1.14, eyes=.080, apart=.175, nose="button", ears="round"),
    "horse": dict(muzzle=.72, snout=.150, root=.27, cheeks=.20, brow=.30, jaw=1., chin=.5, wide=.86, eyes=.095, apart=.290, nose="nostrils", ears="leaf"),
    "monster": dict(muzzle=.06, snout=.260, root=.30, cheeks=.60, brow=.90, jaw=1., chin=.9, wide=1.16, eyes=.130, apart=.205, nose="button", ears="side")}
# Ears: base, the way they grow, length, half width, the turn of their opening to the side in degrees, how they bend over, and their outline.
EARS = {"point": ((.235, .04, .30), (.40, .02, 1.), .48, .175, 24, 0, "point"), "tall": ((.195, .05, .33), (.26, .06, 1.), .70, .16, 24, 0, "point"),
        "tuft": ((.26, .06, .33), (.40, .14, 1.), .40, .12, 26, 0, "leaf"), "round": ((.31, .06, .31), (.72, .04, .75), .28, .17, 14, 0, "round"),
        "dish": ((.27, .06, .32), (.66, .08, .85), .58, .32, 18, 0, "round"), "long": ((.15, .06, .43), (.20, .18, 1.), 1.18, .15, 16, 12, "leaf"),
        "flop": ((.33, .02, .30), (1., .02, .42), .62, .19, 40, 125, "leaf"), "leaf": ((.24, .10, .38), (.36, .02, 1.), .46, .12, 34, 0, "leaf"),
        "side": ((.40, .02, .12), (1., .12, .16), .52, .16, 8, 22, "leaf"), "human": ((.375, .07, -.10), (.10, .16, 1.), .27, .115, 62, 0, "round")}


class Head(list):
    """The parts of a head, with the place for its eyes, mouth and brows, and the pieces that stay hard."""


def _tube(bm, points, radii, flat=None, sides=14):
    """Round joints and tapered links. Flat is (direction, share) to make everything thinner one way."""
    squash = Matrix.Identity(3)
    if flat:
        way, share = flat
        squash = Matrix([[(1 if i == j else 0)-(1-share)*way[i]*way[j] for j in range(3)] for i in range(3)])
    for p, r in zip(points, radii):
        bmesh.ops.create_uvsphere(bm, u_segments=sides, v_segments=sides//2+2, radius=r, matrix=Matrix.Translation(p) @ squash.to_4x4())
    for a, b, r, q in zip(points, points[1:], radii, radii[1:]):
        if (b-a).length > 1e-6:
            turn = squash @ (b-a).to_track_quat("Z", "Y").to_matrix()
            stretch = (b-a).length/max((turn @ V((0, 0, 1))).length, 1e-9)
            place = Matrix.Translation((a+b)/2) @ (turn @ Matrix.Diagonal((1, 1, stretch))).to_4x4()
            # Squashing also tilts a link, so put its ends back on the joints.
            way = place.to_3x3() @ V((0, 0, 1))
            fix = way.rotation_difference(b-a).to_matrix().to_4x4()
            bmesh.ops.create_cone(bm, cap_ends=True, segments=sides, radius1=r, radius2=q, depth=1.,
                                  matrix=Matrix.Translation((a+b)/2) @ fix @ Matrix.Translation(-(a+b)/2) @ place)


def _finish(bm, name, mat, detail=None):
    mesh = bpy.data.meshes.new(name)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.verts.index_update()
    rows = []                                           # Blender makes the faces of a sphere in another order each time. In a fixed order every build is the same.
    for f in bm.faces:
        corners = [v.index for v in f.verts]
        first = corners.index(min(corners))
        rows.append((tuple(corners[first:]+corners[:first]), f.material_index, f.smooth))
    rows.sort()
    mesh.from_pydata([v.co[:] for v in bm.verts], [], [row[0] for row in rows])
    mesh.polygons.foreach_set("material_index", [row[1] for row in rows])
    mesh.polygons.foreach_set("use_smooth", [row[2] for row in rows])
    bm.free()
    if mat:
        mesh.materials.append(mat)
    ob = bpy.data.objects.new(name, mesh)
    if detail:
        ob["detail"] = detail                           # For rigs.fuse().
    bpy.context.scene.collection.objects.link(ob)
    return ob


def _tips(plan):
    if not hasattr(plan, "tips"):
        plan.tips = []                                  # (bone, tip, direction, up, radius) of each finger and toe.
    return plan.tips


def _loft(bm, sections, level=False, rings=44, sides=36):
    """A closed skin through ovals: (center, half width, half depth) from one end to the other. The left and right side mirror each other.
    The ovals stand across the line through their centers, or lie level."""
    at = np.array([(*c, w, d) for c, w, d in sections], float)
    knots = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(at[:, :3], axis=0), axis=1)**.5)))
    slope = np.gradient(at, knots, axis=0)
    line = []
    for s in np.linspace(0, knots[-1], rings):          # Smooth curves through every oval.
        k = min(len(knots)-2, int(np.searchsorted(knots, s, "right"))-1)
        long = knots[k+1]-knots[k]
        t = (s-knots[k])/long
        line.append((2*t**3-3*t**2+1)*at[k]+(t**3-2*t**2+t)*long*slope[k]+(3*t**2-2*t**3)*at[k+1]+(t**3-t**2)*long*slope[k+1])
    line = np.array(line)
    ways, rows = np.gradient(line[:, :3], axis=0), []
    if level:
        ways[:] = 0, 0, 1
    ends = [(0, -q) for q in (.95, .75, .42)], [(-1, q) for q in (.42, .75, .95)]       # Round caps.
    for i, q in (*ends[0], *((i, 0) for i in range(rings)), *ends[1]):
        way, (x, y, z, w, d) = V(ways[i]).normalized(), line[i]
        side = V((1, 0, 0))
        front = side.cross(way).normalized()
        size = sqrt(1-q*q)
        middle = V((x, y, z))+way*q*min(w, d)*.8
        rows.append([bm.verts.new(middle+side*w*size*cos(2*pi*j/sides)+front*d*size*sin(2*pi*j/sides)) for j in range(sides)])
    for a, b in zip(rows, rows[1:]):
        for j in range(sides):
            bm.faces.new((a[j], a[(j+1)%sides], b[(j+1)%sides], b[j]))
    bm.faces.new(rows[0][::-1])
    bm.faces.new(rows[-1])


def trunk(plan, mat=None, wide=1., deep=1., belly=0., neck=None):
    """The body from the hips to the neck, for a plan with the bones pelvis, spine, chest and neck. Returns a list of parts for rigs.fuse().
    Its size follows the distance between the shoulders and between the hips, and the legs if limb() made them before. Works for somebody upright and for a four-legged animal.

    wide, deep  against a slim adult or a lean animal, as shares of its width and its depth
    belly       0 to 1.5, for a round one
    neck        its radius. The head is up to you and should cover the end of the neck"""
    missing = [n for n in ("pelvis", "spine", "chest", "neck") if n not in plan]
    legs = [spec["bones"][0] for spec in plan.limbs.values() if spec["planted"]]
    if missing or not legs:
        raise ValueError(f"The plan has no {' and no '.join(missing) or 'legs'}. Name the bones of the trunk like those of rigs.person()")
    low, hips = plan["pelvis"][1], np.mean([(abs(plan[n][1].x), plan[n][1].z) for n in legs if plan[n][0] == plan[legs[-1]][0]], axis=0)
    chest, throat, top = plan["chest"][1], plan["neck"][1], plan["neck"][2]
    bm = bmesh.new()
    upright = abs(throat.z-low.z) > abs(throat.y-low.y)
    if upright:
        arms = [plan[spec["bones"][0]][1] for spec in plan.limbs.values() if not spec["planted"]]
        out, high = (np.mean([abs(p.x) for p in arms]), np.mean([p.z for p in arms])) if arms else (1.8*hips[0], throat.z)
        line = sorted([low, plan["spine"][1], chest, throat, top], key=lambda p: p.z)
        tall = high-hips[1]
        spine = lambda z: float(np.interp(z, [p.z for p in line], [p.y for p in line]))
        thigh = max((plan.girth.get(n.rsplit(" ", 1)[0]+" top", 0) for n in legs), default=0)
        w, c = hips[0]*wide+max(.57*hips[0]*wide, .66*thigh), .90*out*(.5+.5*wide)
        waist, r = .43*(w+c), neck or .33*out
        dw, dc = max(.70*w/wide*deep, 1.05*thigh), .71*c/(.5+.5*wide)*deep
        rows = []
        for t, across, depth, back in ((-.07, .70*w, .50*dw, .22), (.05, .99*w, .97*dw, .09), (.18, .97*w*(1+.08*belly), .97*dw, .06),
                                       (.44, waist*(1+.30*belly), .67*waist/(.5+.5*wide)*deep, .03), (.72, c*(1+.08*belly), dc, -.03), (.90, 1.02*c, .92*dc, .0), (1.05, .97*out, .64*dc, .05)):
            z = hips[1]+t*tall
            rows.append((V((0, spine(z)+back*dw, z)), across, depth))
        slope = high+max(.11*tall, .85*(throat.lerp(top, .5).z-high))
        rows += [(V((0, spine(high)+.05*dw, slope)), max(.60*out, min(.90*out, 1.32*r)), max(.56*dc, min(.95*dc, 1.26*r))), (throat.lerp(top, .75), 1.14*r, 1.12*r), (top, .98*r, r), (top+(top-throat)*.35, .90*r, .92*r)]
        if belly > 0:                                   # Round, below the ribs, and hanging a little forward.
            size = waist*(1+.24*belly), .67*waist*deep*(1+.38*belly), tall*.50
            middle = V((0, spine(hips[1]+.40*tall)+.62*waist*deep-size[1], hips[1]+.40*tall))
            bmesh.ops.create_uvsphere(bm, u_segments=36, v_segments=24, radius=1., matrix=Matrix.Translation(middle) @ Matrix.Diagonal((*size, 1)))
        rows = [row for i, row in enumerate(rows) if i == 0 or row[0].z > rows[i-1][0].z+1e-3*tall]
    else:                                               # On four legs. The spine runs along the back, and the body hangs below it.
        size = .20*chest.z*deep
        w = max(.70*.20*chest.z, 1.04*hips[0])*wide
        hind = max(.96, (hips[0]+.42*max((plan.girth.get(n.rsplit(" ", 1)[0]+" top", 0) for n in legs), default=0))/w)
        points = [(low, .60*hind, .55, .30), (low.lerp(plan["spine"][1], .50), hind, .88, .42), (plan["spine"][1].lerp(chest, .45), .86+.3*belly, .78+.5*belly, .42+.35*belly),
                  (chest, 1.+.15*belly, .98+.2*belly, .58+.1*belly), (chest.lerp(throat, .50), 1., 1.08, .66), (throat, .82, .94, .46)]
        rows = [(p-V((0, 0, down*size)), across*w, depth*size) for p, across, depth, down in points]
        r = neck or .50*size
        rows += [(throat.lerp(top, .50)-V((0, 0, .12*size)), 1.15*r, 1.40*r), (top, .95*r, r)]
    _loft(bm, rows, upright)
    return [_finish(bm, "Trunk", mat)]


def limb(plan, name, mat=None, radius=None, taper=1.):
    """An arm or a leg of the plan from the shoulder or hip to the wrist or ankle, with its muscles. Returns a list of parts for rigs.fuse().

    radius  at the shoulder or hip, in meters. The rest follows from it. None looks like a slim adult or a lean animal
    taper   0 for an even tube such as a noodle arm, 1 for a natural limb

    Hands and feet made after it fit its end on their own."""
    spec = plan.limbs.get(name)
    if not spec:
        raise ValueError(f"No arm or leg called {name} in the plan. Use plan.arm() or plan.leg() first")
    if spec["planted"]:
        plan.sole(name)
    kind = "arm" if not spec["planted"] else "leg" if "toes" in spec else "paw"
    a, b, c = (plan[bone][1] for bone in spec["bones"])
    size = (b-a).length+(c-b).length
    top = radius or {"leg": .106, "arm": .105, "paw": .15 if a.y < 0 else .21}[kind]*size
    bm, back = bmesh.new(), -V(spec["bend"])
    for (start, end), shape, slim in zip(((a, b), (b, c)), SHAPES[kind], (1-.34*taper, 1-.14*taper)):
        steps = np.linspace(0, 1, 11)                   # Close together, so the outline is smooth.
        share, bulge = (np.interp(steps, [row[0] for row in shape], [row[k] for row in shape]) for k in (1, 2))
        for row in (share, bulge):
            for _ in range(2):
                row[1:-1] = (row[:-2]+2*row[1:-1]+row[2:])/4
        thick = [float(top*(1-taper*(1-s))) for s in share]
        _tube(bm, [start.lerp(end, t)+back*float(b)*top*taper for t, b in zip(steps, bulge)], thick,
              (V((1, 0, 0)), slim) if kind == "paw" else None)            # The thighs of animals are flat.
    plan.girth.update({name: thick[-1], name+" top": top})
    return [_finish(bm, name, mat)]


def chain(plan, name, mat=None, radii=(.03, .01)):
    """The flesh of a tail, ear, trunk or neck that was added with plan.chain(). Radii are spread evenly from its root to its tip."""
    if name not in plan.chains:
        raise ValueError(f"No chain called {name} in the plan. Use plan.chain() first")
    links = [plan[bone] for bone in plan.chains[name]]
    points = [links[0][1], *(end for _, _, end in links)]
    fine = []                                           # A soft curve through the joints.
    for i, (p, q) in enumerate(zip(points, points[1:])):
        o, r = points[max(i-1, 0)], points[min(i+2, len(points)-1)]
        fine += [.5*(2*p+(q-o)*t+(2*o-5*p+4*q-r)*t*t+(3*p-3*q+r-o)*t**3) for t in (0, .2, .4, .6, .8)]
    points = [*fine, points[-1]]
    bm, spots = bmesh.new(), [i*(len(radii)-1)/(len(points)-1) for i in range(len(points))]
    thick = [radii[int(s)]+(radii[min(int(s)+1, len(radii)-1)]-radii[int(s)])*(s-int(s)) for s in spots]
    _tube(bm, points, thick)
    return [_finish(bm, name, mat, max(.8*min(radii), .25*max(radii)))]


def paint(parts, mat, where):
    """Give a region of parts another material before rigs.fuse(): a pale belly, socks, a mask, the tip of a tail.

    where   says for a point on the skin and its direction outward whether it belongs to the region: lambda p, n: p.z < .1"""
    for ob in parts:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        for _ in range(2):                              # Smaller faces along the edge of the region give it a clean line.
            bm.normal_update()
            inside = {v: bool(where(v.co, v.normal)) for v in bm.verts}
            edge = [f for f in bm.faces if len({inside[v] for v in f.verts}) > 1]
            bmesh.ops.subdivide_edges(bm, edges=list(dict.fromkeys(e for f in edge for e in f.edges)), cuts=2, use_grid_fill=True)
        bm.to_mesh(ob.data)
        bm.free()
        if not ob.data.materials:
            ob.data.materials.append(None)
        ob.data.materials.append(mat)
        for f in ob.data.polygons:
            if where(f.center, f.normal):
                f.material_index = len(ob.data.materials)-1
    return parts


def head(plan, mat=None, kind="person", pale=None, dark=None, inner=None, at=None, size=None, **change):
    """The head of a cartoon character with a real profile: skull, brow, cheeks, jaw, muzzle, chin, nose and ears with bones. A list of parts for rigs.fuse().

    kind   person, cat, fox, dog, rabbit, squirrel, mouse, bear, horse or monster. A start, not a finished design: change it for every character
    pale   material of the muzzle. dark: of the nose. inner: of the inside of the ears. None uses mat, except for the nose
    at, size   the middle and the height of the skull in meters. None takes them from the head bone
    change     any value of anatomy.HEADS[kind], such as muzzle=.4, brow=1., cheeks=.5, wide=1.2, ears="round" or ears=None

        skull = anatomy.head(plan, coat, "rabbit", pale=cream)
        body = rigs.fuse(scene, "Hare", parts+skull, detail=.01)
        hare = faces.Creature("Hare", scene, plan, [body, *skull.hard], hard=dict.fromkeys(skull.hard, "head"),
                              eyes={**skull.eyes, "iris": (.3, .2, .05)}, mouth=skull.mouth, brows={"color": (.1, .1, .1)})"""
    if kind not in HEADS:
        raise ValueError(f"kind is one of {', '.join(HEADS)}")
    if "head" not in plan:
        raise ValueError("The plan has no bone called head")
    o = {**HEADS[kind], **change}
    if set(o) != set(HEADS[kind]):
        raise ValueError(f"A head takes {', '.join(HEADS[kind])}, not {', '.join(sorted(set(o)-set(HEADS[kind])))}")
    _, base, top = plan["head"]
    long = (top-base).length
    upright = (top-base).z > .5*long
    s = size or (long if upright else .92*long)
    c = V(at) if at else base+(V((0, -.03*s, .52*s)) if upright else V((0, -.30*s, .16*s)))
    out, w = Head(), o["wide"]
    tip, r = -(.43+o["muzzle"]), o["snout"]             # The front of the muzzle and its radius there.
    low = -.16-.16*o["muzzle"]                          # It points down a little.
    field, own = _skull(o, tip, low)
    # Look from every side at the shape and take the outermost skin. Looks are dense toward the muzzle, which stands out.
    rings, sides = 96, 88
    eye = np.array((0, -.06, -.06))
    front = np.array((0, tip, low))-eye
    front /= np.linalg.norm(front)
    up = np.cross((1., 0, 0), front)
    angle = np.concatenate(([0], pi*(np.arange(1, rings)/rings)**1.6, [pi]))
    turn = np.arange(sides)*2*pi/sides
    ways = np.array([front]+[cos(t)*front+sin(t)*(cos(q)*np.array((1., 0, 0))+sin(q)*up) for t in angle[1:-1] for q in turn]+[-front])
    far = np.full(len(ways), 1.2-tip)
    for _ in range(90):
        far = np.maximum(far-.75*field(eye+ways*far[:, None]), .01)
    points = eye+ways*far[:, None]
    bm = bmesh.new()
    verts = [bm.verts.new(q) for q in points]
    at_ = lambda i, j: 1+(i-1)*sides+j % sides
    last = len(verts)-1
    for i in range(1, rings-1):
        for j in range(sides):
            bm.faces.new([verts[q] for q in (at_(i, j), at_(i, j+1), at_(i+1, j+1), at_(i+1, j))])
    for j in range(sides):
        bm.faces.new((verts[0], verts[at_(1, j+1)], verts[at_(1, j)]))
        bm.faces.new((verts[last], verts[at_(rings-1, j)], verts[at_(rings-1, j+1)]))
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    if pale:
        middles = np.array([f.calc_center_median()[:] for f in bm.faces])
        for f, inside in zip(bm.faces, own(middles)):
            f.material_index = int(inside)
    place = Matrix.Translation(c) @ Matrix.Scale(s, 4)
    bm.transform(place)
    skull = _finish(bm, "Skull", mat, .013*s)
    if pale:
        if not mat:
            skull.data.materials.append(None)
        skull.data.materials.append(pale)
    out.append(skull)

    def piece(name, material, build):
        bm = bmesh.new()
        build(bm)
        bm.transform(place)
        return _finish(bm, name, material)
    out.hard = []
    if o["nose"] == "button":                           # Wide on top, narrow below, with a soft triangle as on a cat or a bear.
        k = .30+.85*min(max(r, .085), .17)/.17
        z0 = low+min(.60*r, .10)
        y0 = -np.linalg.norm(points[np.argmin(np.abs(points[:, 0])+np.abs(points[:, 2]-z0)+(points[:, 1] > -.2)*9)]-[0, 0, z0])

        def button(bm):
            bmesh.ops.create_uvsphere(bm, u_segments=28, v_segments=20, radius=1.)
            for v in bm.verts:
                x, y, z = v.co
                v.co = V((x*(.074+.026*z)*k, y0+(y*.048+.010-(.012 if z > 0 else 0))*k, z0+(z*.050-.010*(1-abs(x)))*k))
        out.hard.append(piece("Nose", dark or _skin("Nose", (.03, .02, .02), .28), button))
    elif o["nose"] == "nostrils":
        def holes(bm):
            for side in (1, -1):
                spot = np.array((side*.62*r, tip+.30*r, low+.42*r))
                spot = points[np.argmin(((points-spot)**2).sum(1))]
                bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=14, radius=1., matrix=Matrix.Translation(V(spot)*.985) @ Matrix.Rotation(side*.5, 4, "Z") @ Matrix.Diagonal((.15*r, .16*r, .22*r, 1)))
        out.hard.append(piece("Nostrils", dark or _skin("Nostril", (.02, .012, .012), .6), holes))
    elif o["nose"] not in (None, "bulb"):
        raise ValueError("nose is button, bulb, nostrils or None")
    if o["ears"]:
        out += ears(plan, mat, o["ears"], inner, c, s, w)
    out.eyes = {"at": (o["apart"]*w*s+c.x, c.z+.025*s), "size": o["eyes"]*s}
    out.mouth = {"at": c.z+(low-.42*r)*s, "wide": (.10+1.5*r+1.05*o["muzzle"])*s}
    return out


def _skull(o, tip, low):
    """The shape of a head as a distance to its skin, below 0 inside, and a test for the part that a pale muzzle colors."""
    w, r, long = o["wide"], o["snout"], o["muzzle"]

    def egg(p, at, size):
        q = (p-np.array(at))/np.array(size)
        a, b = np.linalg.norm(q, axis=1), np.linalg.norm(q/np.array(size), axis=1)
        return a*(a-1)/np.maximum(b, 1e-9)

    def cone(p, a, b, ra, rb, flat=1.):
        a, b = np.array(a), np.array(b)
        d = b-a
        t = np.clip((p-a) @ d/(d @ d), 0, 1)
        q = p-a-t[:, None]*d
        q[:, 2] /= flat
        return (np.linalg.norm(q, axis=1)-(ra+(rb-ra)*t))*min(1., flat)

    def join(a, b, soft):
        h = np.maximum(soft-np.abs(a-b), 0)/soft
        return np.minimum(a, b)-h*h*soft/4

    def nose(p):
        """Muzzle and the soft pads on both sides of its front."""
        d = cone(p, (0, -.12, -.12), (0, tip+r, low), o["root"], r, .92)
        pads = egg(p, (.46*r, tip+.80*r, low-.02*r), (.72*r, .82*r, .72*r))
        return join(d, pads, .5*r)

    def shape(p):
        p = p*[1, 1, 1]
        p[:, 0] = np.abs(p[:, 0])
        d = egg(p, (0, .03, .07), (.405*w, .47, .43))
        d = join(d, egg(p, (0, -.03, -.20), ((.27+.06*o["jaw"])*w, .35, .25+.02*o["jaw"])), .16)
        if o["cheeks"]:
            k = o["cheeks"]
            d = join(d, egg(p, ((.20+.05*k)*w, -.20, -.17), (.13+.05*k, .13+.05*k, .14+.04*k)), .15)
        if o["jaw"] > .6 and long > .5:                 # The deep jaw of a horse.
            d = join(d, egg(p, (.10*w, -.10, -.26), (.13, .24, .22)), .14)
        d = join(d, nose(p), .10+.08*min(1., long/.4))
        if long > .12:                                  # The lower jaw, deep enough for a mouth that opens.
            d = join(d, cone(p, (0, -.16, -.20-.10*o["jaw"]), (0, tip+1.30*r, low-.72*r), .60*o["root"], .52*r), .07)
        if o["chin"]:
            k = o["chin"]
            d = join(d, egg(p, (0, tip+1.25*r+.10*long, low-.95*r), (.62*r, .75*r+.10*long, (.22+.24*k)*r)), .30*r)
        if o["brow"]:
            k = o["brow"]
            out, thick = o["apart"]+1.1*o["eyes"], .040+.022*k  # Along the skull, and gone where the forehead turns to the side.
            y = [.03-.47*sqrt(max(.05, 1-(x/.405)**2-.05)) for x in (0, .55*out, out)]
            line = [(0, y[0]+.75*thick-.04*k, .195-.035*k), (.55*out*w, y[1]+.4*thick-.05*k, .200+.01*k), (out*w, y[2]+1.1*thick, .150+.02*k)]
            d = join(d, cone(p, line[0], line[1], .8*thick, thick), .10)
            d = join(d, cone(p, line[1], line[2], thick, .7*thick), .10)
        if o["nose"] == "bulb":
            d = join(d, cone(p, (0, -.415, .045), (0, -.475, -.050), .022, .046), .045)
            d = join(d, egg(p, (.036, -.445, -.064), (.030, .040, .030)), .03)
            d = join(d, egg(p, (0, tip+.02, low-.42*r+.022), (.085, .035, .026)), .03)
            d = join(d, egg(p, (0, tip+.022, low-.42*r-.026), (.065, .035, .024)), .03)
        return d

    def own(p):
        p = p*[1, 1, 1]
        p[:, 0] = np.abs(p[:, 0])
        # Pale around the nose, down over the chin, and a little onto the cheeks.
        near = nose(p)-.036-.014*np.clip((low-p[:, 2])/.15+.5, 0, 1)
        return join(-near, -(p[:, 1]+.27+.10*long), .10) > 0
    return shape, own


def _skin(name, color, rough):
    mat = bpy.data.materials.new(name)
    base = mat.node_tree.nodes["Principled BSDF"]
    base.inputs["Base Color"].default_value, base.inputs["Roughness"].default_value = (*color, 1), rough
    return mat


def ears(plan, mat=None, kind="point", inner=None, at=None, size=None, wide=1.):
    """A pair of cupped ears with bones, called ear.L and ear.R. head() makes them, and any other head can wear them too.

    kind       point, tall, tuft, round, dish, long, flop, leaf, side or human, or your own (base, direction, length, half width, turn, bend, outline)
    inner      material of the inside
    at, size   the middle and the height of the skull. None takes them from the head bone"""
    if isinstance(kind, str) and kind not in EARS:
        raise ValueError(f"Ears are {', '.join(EARS)}")
    base, way, long, half, turn, bend, outline = EARS[kind] if isinstance(kind, str) else kind
    _, a, b = plan["head"]
    s = size or (b-a).length
    c = V(at) if at else a+V((0, -.03*s, .52*s))
    made, steps, across = [], 18, 15
    for sign, end in ((1, ".L"), (-1, ".R")):
        now, spot = V(way).normalized(), V((base[0]*wide, base[1], base[2]))-V(way).normalized()*.10*long
        line, ways = [], []
        for i in range(steps+1):                        # The middle line, which falls over where the ear is soft.
            u = i/steps
            line.append(spot.copy())
            ways.append(now.copy())
            fall = radians(bend)/steps*1.9*max(0., 1-abs(u-.42)/.42)
            axis = now.cross(V((0, 0, -1)))
            now = Matrix.Rotation(fall, 3, axis.normalized() if axis.length > 1e-4 else V((0, 1, 0))) @ now
            spot = spot+now*1.10*long/steps
        front = Matrix.Rotation(radians(turn), 3, "Z") @ V((0, -1, 0))
        bm, skins = bmesh.new(), ([], [])
        for i, (p, t) in enumerate(zip(line, ways)):
            u = i/steps
            if outline == "point":
                share = (1-u)**.78*(1-.08*u)+.06
            elif outline == "round":
                share = sqrt(max(0., 1-((u-.42)/.60)**2))
            else:
                share = max(.04, sin(pi*min(1., max(0., .10+.90*u**.75))))**.75
            f = (front-t*front.dot(t)).normalized()
            side = t.cross(f)
            for j in range(across):
                v = -cos(pi*j/(across-1))                # Close together at the rim, which is round.
                x = v*half*share
                cup = .42*half*share*(v*v)-.16*half*share
                thick = ((.030+.030*(1-v*v)*(1-.6*u))*(1-v**6)**.5+.007)*(1-.55*u**4)
                for skin, depth in zip(skins, (cup-.012+thick*.5, cup-.012-thick)):
                    q = p+side*x+f*depth
                    skin.append(bm.verts.new((sign*q.x, q.y, q.z)))
        at_ = lambda i, j: i*across+j
        inside = []
        for i in range(steps):
            for j in range(across-1):
                quad = (at_(i, j), at_(i, j+1), at_(i+1, j+1), at_(i+1, j))
                face = bm.faces.new([skins[0][q] for q in quad])
                if inner and 1 < j < across-3 and i > 2:
                    inside.append(face)
                bm.faces.new([skins[1][q] for q in quad[::-1]])
        rim = [at_(0, j) for j in range(across)]+[at_(i, across-1) for i in range(1, steps+1)]+[at_(steps, j) for j in range(across-2, -1, -1)]+[at_(i, 0) for i in range(steps-1, 0, -1)]
        for p, q in zip(rim, rim[1:]+rim[:1]):
            bm.faces.new((skins[0][p], skins[1][p], skins[1][q], skins[0][q]))
        for face in inside:
            face.material_index = 1
        bm.transform(Matrix.Translation(c) @ Matrix.Scale(s, 4))
        ob = _finish(bm, "ear"+end, mat, .010*s)
        if inner:
            if not mat:
                ob.data.materials.append(None)
            ob.data.materials.append(inner)
        made.append(ob)
        if "ear"+end not in plan.chains:
            points = [c+V((sign*line[i].x, line[i].y, line[i].z))*s for i in (1, steps//3, 2*steps//3, steps)]
            plan.chain("ear"+end, "head", points)
    return made


def hand(plan, arm, mat=None, fingers=3, thick=1., wide=1., wrist=None, spread=1.):
    """A hand from the wrist to the fingertips of an arm in the plan, with bones that curl. Returns a list of parts for rigs.fuse().

    fingers  2, 3 or 4 beside the thumb. Three look right on most cartoon characters
    thick    1.3 for a chubby child or a monster, .8 for slim fingers
    wide     of the palm. wrist is its radius, and comes from limb() on its own
    spread   how far the fingers stand apart"""
    if fingers not in FINGERS:
        raise ValueError(f"A hand has 2, 3 or 4 fingers beside the thumb, not {fingers}")
    if "palm" not in plan.limbs.get(arm, {}):
        raise ValueError(f"No human arm called {arm} in the plan. Use plan.arm(..., human=True) first")
    if arm in plan.fingers:
        raise ValueError(f"{arm} already has fingers")
    _, start, tip = plan[f"{arm} hand"]
    along, long = (tip-start).normalized(), (tip-start).length
    palm = plan.limbs[arm]["palm"]
    palm = (palm-along*palm.dot(along)).normalized()
    front = V((0, -1, 0)) if abs(along.y) < .8 else V((0, 0, 1))
    side = along.cross(palm)                            # Toward the thumb.
    side = -side if side.dot(front) < 0 else side
    lengths, turns = FINGERS[fingers]
    wrist = wrist or plan.girth.get(arm)
    width = long*(.40 if fingers == 2 else .46)*wide*(.85+.15*thick)
    r = width/(2*fingers)*(.98 if fingers < 4 else .94)*min(1.15, .75+.25*thick)
    at = lambda x, y, z=0.: start+along*x*long+side*y*width+palm*z*long
    bm, lines = bmesh.new(), []
    step = (width-2*r)/max(1, fingers-1)
    for k, (share, turn) in enumerate(zip(lengths, turns)):
        y = (width/2-r-k*step)/width
        root = at(.47-.10*abs(y-.12)**1.3, y, -.018*cos(pi*y))
        way = Matrix.Rotation(radians(turn*spread*(1 if side.cross(along).dot(palm) < 0 else -1)), 3, palm) @ along
        way = way if (way-along).dot(side)*turn >= 0 else Matrix.Rotation(radians(-turn*spread*(1 if side.cross(along).dot(palm) < 0 else -1)), 3, palm) @ along
        line, reach = [root], (long-(root-start).dot(along))*share-.5*r
        for part, bend in zip((.44, .31, .25), (5, 7, 6)):      # Nearly straight, so the skin between the fingers is clean.
            way = way.lerp(palm, sin(radians(bend))).normalized()
            line.append(line[-1]+way*reach*part)
        lines.append(line)
        _tube(bm, line, [1.04*r, .99*r, .93*r, .80*r])
        _tips(plan).append((None, line[-1]+way*.8*r, way, -palm, .8*r, arm, k+1))
        _tube(bm, [at(.0, .2*y), at(.27, .85*y, -.015), root], [.8*(wrist or .27*width), 1.02*r, 1.06*r], (palm, .9))
    # The thumb starts low in the palm, stands apart from it and reaches the first joint of the index finger.
    base, t = at(.13, .22, .035), 1.08*r
    way = (along*.74+side*.60+palm*.30).normalized()
    line, reach = [base], .60*long
    for part, bend in zip((.40, .32, .28), (0, 5, 7)):
        way = (way+along*sin(radians(bend))).normalized()
        line.append(line[-1]+way*reach*part)
    lines.insert(0, line)
    _tube(bm, line, [1.25*t, 1.10*t, .98*t, .82*t])
    _tips(plan).append((None, line[-1]+way*.8*t, way, (side*.6-palm*.8).normalized(), .8*t, arm, 0))
    # The palm is a flat cushion with a ball below the thumb and one on the outer edge.
    deep = .115*long*(.6+.4*thick)*1.25
    for x, y, z, sizes in ((.27, 0, 0, (.29*long, .47*width, .92*deep)), (.17, .24, .045, (.17*long, .24*width, .8*deep)), (.18, -.25, .03, (.17*long, .22*width, .75*deep))):
        frame = Matrix((along, side, palm)).transposed() @ Matrix.Diagonal(sizes)
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=1., matrix=Matrix.Translation(at(x, y, z)) @ frame.to_4x4())
    size = wrist or .27*width
    _tube(bm, [start-along*.22*long, start, at(.10, 0), at(.40, 0, -.01)], [.97*size, size, .93*size, min(1.02*deep, .45*width)])
    # The hand bone ends at the knuckles, and the fingers follow it.
    plan[f"{arm} hand"] = plan[f"{arm} hand"][0], start, sum((line[0] for line in lines[1:]), V())/fingers
    before = set(plan)
    autorig.add_fingers(plan, arm, lines)
    made = [n for n in plan if n not in before]
    for i, (bone, *rest) in enumerate(plan.tips):       # The last bone of each finger carries its claw.
        if bone is None and rest[4] == arm:
            plan.tips[i] = (made[3*rest[5]+2], *rest)
    return [_finish(bm, f"{arm} hand", mat, .30*r)]


def foot(plan, leg, mat=None, toes=0, thick=1., wide=1., ankle=None):
    """A foot or paw for a leg in the plan, flat on the ground. Returns a list of parts for rigs.fuse().

    toes   0 for a sock or a shoe, 5 for a person, 3 or 4 for a paw or a monster
    ankle  the radius at the ankle. It comes from limb() on its own"""
    if not 0 <= toes <= 5:
        raise ValueError(f"A foot has 0 to 5 toes, not {toes}")
    spec = plan.limbs.get(leg, {})
    if not spec.get("planted"):
        raise ValueError(f"No leg called {leg} in the plan. Use plan.leg() first")
    plan.sole(leg)
    _, high, ball = plan[spec["bones"][2]]
    tip = plan[spec["toes"]][2] if "toes" in spec else ball
    ahead = V((*(tip-high).xy, 0)).normalized()
    heel = V((*spec["heel"].xy, 0)) if "heel" in spec else V((*high.xy, 0))
    person, inner = "heel" in spec, -1 if high.x >= 0 else 1
    side = V((-ahead.y, ahead.x, 0))
    side = -side if side.x*inner < 0 else side          # Toward the other foot, where the big toe is.
    end = V((*tip.xy, 0))
    long = max((end-heel).dot(ahead), 1e-4)
    width = long*(.38 if person else .62)*wide
    ankle = ankle or plan.girth.get(leg)
    size = ankle or .30*width
    if not person:                                      # An animal stands on its toes, with the heel high above them.
        size = ankle or .28*(ball-high).length
        width = 2.7*size*wide
        long, end = 1.45*width, end+ahead*.45*width
        heel = end-ahead*long
    at = lambda x, y, z: heel+ahead*x*long+side*y*width+V((0, 0, z*long))
    bm = bmesh.new()
    rise = max(high.z, .12*long)
    n = toes or 3
    r = width/(2*n)*(1. if toes else 1.12)
    if person:
        back = .15*long*(.7+.3*thick)
        _tube(bm, [V((*high.xy, 1.15*rise)), at(.17, 0, 0)+V((0, 0, .60*rise)), at(.155, 0, 0)+V((0, 0, .82*back))], [.96*size, .90*size, back])
        _tube(bm, [V((*high.xy, 1.05*rise)), at(.36, .03, 0)+V((0, 0, .66*rise)), at(.64, .02, .10*thick)], [size, .92*size, .11*long*thick])
        _tube(bm, [at(.155, 0, 0)+V((0, 0, .75*back)), at(.45, -.06, .085*thick)], [.92*back, .10*long*thick])
    else:
        _tube(bm, [high, at(.34, 0, .20*thick)], [size, .95*size])
    front = .74 if toes else .60
    for x, w, deep in ((.40, .33 if person else .42, .11), (.64, .47, .125 if person else .15)):
        bmesh.ops.create_uvsphere(bm, u_segments=20, v_segments=12, radius=1., matrix=Matrix.Translation(at(x, 0, .55*deep*thick)) @ (
            Matrix((ahead, side, V((0, 0, 1)))).transposed() @ Matrix.Diagonal((.24*long, w*width, deep*long*thick))).to_4x4())
    for k in range(n):
        share = TOES[n][k] if toes else (.93, 1., .72)[k]
        y = .5-(k+.5)/n
        big = (1.22 if k == 0 else .96) if toes == 5 else 1.
        q = r*big
        low = V((0, 0, q*(.86 if toes else 1.05)*min(1.2, thick)))
        top = at(front+(1-front)*share, y*1.04, 0)-ahead*q+low
        root = at(.60, y*.92, .02)+low
        _tube(bm, [root, root.lerp(top, .62)+V((0, 0, .18*q if toes else 0)), top], [1.02*q, .98*q, q])
        if toes:
            _tips(plan).append((spec.get("toes") or spec["bones"][2], top+ahead*.85*q+V((0, 0, .1*q)), ahead.copy(), V((0, 0, 1)), .85*q, leg, k))
    for v in bm.verts:                                  # A flat sole.
        v.co.z = max(v.co.z, 0.)
    return [_finish(bm, f"{leg} foot", mat, .30*r if toes else None)]


def claws(plan, mat=None, length=1., only=None):
    """A claw on each finger and toe that hand() and foot() made. Give the object to the rig together with the body.
    Length is for the thickness of the finger. Only picks limbs, such as ["leg.L", "leg.R"]."""
    tips = [t for t in getattr(plan, "tips", ()) if only is None or t[5] in only]
    if not tips:
        raise ValueError("Make hands or feet with toes first")
    bm = bmesh.new()
    for _, tip, way, up, r, limb, _ in tips:
        line, now = [tip-way*.9*r+up*.25*r], (way+up*.25).normalized()
        for bend in (0, .30, .45):
            now = (now-up*bend).normalized()
            line.append(line[-1]+now*r*.75*length)
        _tube(bm, line, [.52*r, .44*r, .28*r, .05*r], sides=10)
    ob = _finish(bm, "Claws", mat)
    ob.data.polygons.foreach_set("use_smooth", [True]*len(ob.data.polygons))
    return ob
