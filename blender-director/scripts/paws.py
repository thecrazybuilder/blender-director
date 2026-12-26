"""Hands, paws and feet with real proportions for characters built from shapes. Runs inside Blender.

    plan.arm("arm.L", "shoulder.L", shoulder, elbow, wrist, fingertips, human=True)
    parts += paws.hand(plan, "arm.L", skin, fingers=3)      # A thumb, jointed fingers and their bones. Before rigs.fuse().
    parts += paws.foot(plan, "leg.L", skin, toes=3)
    claws = paws.claws(plan, horn)                          # Optional. Give them to the rig beside the body."""
from __future__ import annotations

from math import cos, pi, radians, sin

import bmesh
import bpy
from mathutils import Matrix, Vector as V

import autorig

# From the thumb side to the little finger: length for the longest finger, and how far each points to the side in degrees.
FINGERS = {2: ((1., .96), (7, -7)), 3: ((.93, 1., .84), (8, 0, -9)), 4: ((.92, 1., .94, .76), (7, 1, -4, -11))}
TOES = {1: (1.,), 2: (1., .96), 3: (1., 1., .88), 4: (.94, 1., .96, .84), 5: (1., .97, .90, .81, .70)}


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
    bm.to_mesh(mesh)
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


def hand(plan, arm, mat=None, fingers=3, thick=1., wide=1., wrist=None, spread=1.):
    """A hand from the wrist to the fingertips of an arm in the plan, with bones that curl. Returns a list of parts for rigs.fuse().

    fingers  2, 3 or 4 beside the thumb. Three look right on most cartoon characters
    thick    1.3 for a chubby child or a monster, .8 for slim fingers
    wide     of the palm. wrist is its radius, and should match the end of the forearm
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
    ankle  the radius at the ankle. It should match the end of the shin"""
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
