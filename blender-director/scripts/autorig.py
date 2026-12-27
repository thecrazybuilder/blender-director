"""Bring in a finished human-shaped model and give it a skeleton. The joints are found from its shape.

    hero = autorig.person("Hero", scene, "assets/hero.glb", height=1.75)
    for f in range(1, last+1):
        hero.pose(f, **hero.walk((0, 1, 0), (0, -2, 0), (f-1)/(last-1)))
    hero.finish()
"""
from math import atan2, cos, degrees, radians, sin
from pathlib import Path
import re
import shutil
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector

import faces
import rigs

V = Vector

CELL = .006     # Size of the grid used to look inside the body, as a share of its height.


class Body:
    """A person-shaped mesh, turned to face -Y and scaled to a height of 1, as a grid of cells."""

    def __init__(self, points, tris):
        area = np.linalg.norm(np.cross(points[tris[:, 1]]-points[tris[:, 0]], points[tris[:, 2]]-points[tris[:, 0]]), axis=1)
        dice = np.random.default_rng(0)
        pick = tris[dice.choice(len(tris), 40000, p=area/area.sum())]
        u, v = dice.random((2, len(pick), 1))
        u, v = np.where(u+v > 1, 1-u, u), np.where(u+v > 1, 1-v, v)
        skin = points[pick[:, 0]]*(1-u-v)+points[pick[:, 1]]*u+points[pick[:, 2]]*v
        self.size = np.ptp(points[:, 2])
        self.base = np.array([*(np.quantile(skin[:, :2], .002, axis=0)+np.quantile(skin[:, :2], .998, axis=0))/2, points[:, 2].min()])
        self.yaw, self.shift = 0., 0.
        skin = self.into(skin)
        self.alike, self.yaw, self.shift = max(self._mirror(skin, yaw) for yaw in np.radians(range(0, 180, 15)))
        skin = self._turn(skin)
        low = skin[skin[:, 2] < .04, 1]
        shin = np.median(skin[(skin[:, 2] > .06) & (skin[:, 2] < .11), 1])
        if shin-np.quantile(low, .02) < np.quantile(low, .98)-shin:   # Toes point forward.
            self.yaw, self.shift = self.yaw+np.pi, -self.shift
        flat = self.into(points)
        self.low = flat.min(0)-2.5*CELL
        shape = tuple(np.ceil((flat.max(0)-self.low)/CELL+3).astype(int))
        solid = rigs.inside(flat, tris, self.low, CELL, shape)
        self.index = np.full(shape, -1)
        self.cell = np.argwhere(solid)
        self.index[solid] = np.arange(len(self.cell))
        self.at = self.low+(self.cell+.5)*CELL
        steps = np.array([s for s in np.ndindex(3, 3, 3) if s != (1, 1, 1)])-1
        self.near = np.stack([self.index[tuple((self.cell+s).T)] for s in steps], 1)
        self.far = np.linalg.norm(steps, axis=1)*CELL

    def _mirror(self, skin, yaw):
        """How well left matches right when the body is turned by yaw."""
        c, s = np.cos(yaw), np.sin(yaw)
        flat = np.stack((c*skin[:, 0]-s*skin[:, 1], s*skin[:, 0]+c*skin[:, 1], skin[:, 2]), 1)
        def code(p):
            return np.unique((np.floor(p/.03).astype(int)+[100, 100, 2]) @ [1000000, 1000, 1])
        tries = []
        for shift in np.linspace(-.04, .04, 9):
            mine = code(flat+[shift, 0, 0])
            tries.append((len(np.intersect1d(mine, code((flat+[shift, 0, 0])*[-1, 1, 1])))/len(mine)
                          - .02*(yaw % (np.pi/2) > .01)-.2*abs(shift), yaw, shift))
        return max(tries)

    def _turn(self, p):
        c, s = np.cos(self.yaw), np.sin(self.yaw)
        return np.stack((c*p[:, 0]-s*p[:, 1]+self.shift, s*p[:, 0]+c*p[:, 1], p[:, 2]), 1)

    def into(self, points):
        """World points in the body's own space."""
        points = np.asarray(points, float)
        return self._turn((points.reshape(-1, 3)-self.base)/self.size).reshape(points.shape)

    def walk(self, seeds):
        """Distance from the seeds to every cell, measured through the inside of the body."""
        far = np.full(len(self.at)+1, np.inf)
        far[seeds] = 0
        active = np.unique(seeds)
        while len(active):
            to, reach = self.near[active], far[active][:, None]+self.far
            keep = (to >= 0) & (reach < far[to]-1e-9)
            to, reach = to[keep], reach[keep]
            np.minimum.at(far, to, reach)
            active = np.unique(to)
        return far[:-1]

    def arm(self, s, middle):
        """Follow the center line of one arm from the fingertips to the chest. Returns its points, widths and radii."""
        p = self.at*[s, 1, 1]
        out = (p[:, 0] > .06) & (p[:, 2] > .2) & np.isfinite(middle)
        if not out.any():
            raise ValueError("This model has no arms to follow")
        tip = np.flatnonzero(out)[np.argmax(middle[out])]
        far = self.walk(np.array([tip]))
        n = 100
        band = np.where(far < n*BAND, far/BAND, n).astype(int)
        count = np.bincount(band, minlength=n+1)[:n]
        line = np.stack([np.bincount(band, p[:, i], n+1)[:n] for i in range(3)], 1)/np.maximum(count, 1)[:, None]
        thick = np.sqrt(count*CELL**3/BAND/np.pi)
        wide = np.zeros(n)
        for i in range(2, n-3):
            along = line[i+3]-line[i-2]
            q = p[(band > i-9) & (band < i+9)]-line[i]
            q = q[np.abs(q @ along)/max(np.linalg.norm(along), 1e-9) < CELL]
            wide[i] = 4*np.linalg.eigvalsh(np.cov(q.T))[-1]**.5 if len(q) > 3 else 0
        return line, wide, thick, far


def _join(points, edges, piece, reach):
    """Link separate pieces, such as the segments of a mannequin, each to the piece it touches."""
    kinds, members = np.unique(piece[np.unique(edges)]), {}
    for kind in kinds:
        own = np.flatnonzero(piece == kind)
        members[kind] = own[np.linspace(0, len(own)-1, min(len(own), 4000//len(kinds))).astype(int)]
    gaps = []
    for i, a in enumerate(kinds):
        for b in kinds[:i]:
            far = np.linalg.norm(points[members[a]][:, None]-points[members[b]], axis=2)
            if far.min() < reach:
                gaps.append((far.min(), a, b, far))
    group, extra = {k: k for k in kinds}, []
    for least, a, b, far in sorted(gaps, key=lambda g: g[0]):   # Nearest first, so fingers link to the palm and not to each other.
        if group[a] != group[b]:
            old, new = group[a], group[b]
            group = {k: new if v == old else v for k, v in group.items()}
            best = far.argmin(1)
            close = np.flatnonzero(far.min(1) <= least+.6*reach)
            extra.append(np.column_stack((members[a][close], members[b][best[close]])))
    return np.concatenate((edges, *extra))


def fingers(points, tris, wrist, hand, size):
    """Center lines of the fingers of one hand, from knuckle to tip, thumb first. points is the skin of the whole body.
    wrist is a point, hand a unit direction and size the length of the hand."""
    near = np.linalg.norm(points-wrist, axis=1) < 1.35*size
    near &= (points-wrist) @ hand > -.12*size
    tris = tris[near[tris].all(1)]
    if not len(tris):
        return []
    used = np.unique(tris)
    spots, same = np.unique(np.round(points[used]*1e5).astype(int), axis=0, return_inverse=True)
    same = same.ravel()
    skin = np.zeros((len(spots), 3))
    skin[same] = points[used]
    number = np.zeros(len(points), int)
    number[used] = same
    tris = number[tris]
    edges = np.unique(np.sort(np.concatenate((tris[:, :2], tris[:, 1:], tris[:, ::2])), 1), axis=0)
    edges = edges[edges[:, 0] != edges[:, 1]]
    piece = rigs._pieces(len(skin), edges)
    if len(np.unique(piece[edges[:, 0]])) > 6:
        edges = _join(skin, edges, piece, .1*size)
        piece = rigs._pieces(len(skin), edges)
    edges = edges[piece[edges[:, 0]] == np.bincount(piece[edges[:, 0]]).argmax()]
    a, b = np.concatenate((edges, edges[:, ::-1])).T
    long = np.linalg.norm(skin[a]-skin[b], axis=1)
    def spread(start):
        """Distance over the skin."""
        far = np.full(len(skin), np.inf)
        far[start] = 0
        while True:
            reach = far[a]+long
            better = reach < far[b]-1e-9
            if not better.any():
                return far
            np.minimum.at(far, b[better], reach[better])
    along = (skin-wrist) @ hand
    linked = np.bincount(a, minlength=len(skin)) > 0
    start = np.flatnonzero(linked & (np.abs(along) < .1*size))
    if not len(start):
        return []
    from_wrist = spread(start)
    taken, found = from_wrist.copy(), []
    while len(found) < 6:
        ends = np.where(np.isfinite(taken), taken, -1)
        tip = int(ends.argmax())
        if ends[tip] < (.30 if found else .6)*size:
            break
        far = spread([tip])
        # Walk down the finger until it joins the palm.
        step, line, thick = .045*size, [], []
        for i in range(24):
            ring = skin[(far >= i*step) & (far < (i+1.6)*step)]
            if len(ring) < 3:
                if i:
                    line.append(line[-1])
                    thick.append(thick[-1])
                else:
                    line.append(skin[tip])
                    thick.append(0)
                continue
            line.append(ring.mean(0))
            thick.append(np.linalg.norm(ring-ring.mean(0), axis=1).max())
        usual = np.median(thick[2:6])
        end = next((i for i in range(4, 24) if thick[i] > 1.7*usual), 23)
        found.append(dict(tip=skin[tip], line=np.array(line), end=end, free=end*step, r=usual, root=line[end-1]))
        # Cover this finger, then look for the next one.
        cover = spread(np.flatnonzero(far < (end-.5)*step))
        taken = np.minimum(taken, cover)
    if not found:
        return []
    usual = np.median([f["r"] for f in found])
    found = sorted((f for f in found if f["r"] < 1.9*usual and f["free"] > .2*size), key=lambda f: (f["root"]-wrist) @ hand)
    rest = np.median([(f["root"]-wrist) @ hand for f in found[1:]]) if len(found) > 1 else 0
    # The thumb starts nearest the wrist. The others go in order, starting beside the thumb.
    if len(found) < 3 or len(found) > 5 or (found[0]["root"]-wrist) @ hand > rest-.06*size:
        return []
    thumb = found[0]
    return [thumb, *sorted(found[1:], key=lambda f: np.linalg.norm(f["root"]-thumb["root"]))]


BAND = .01


def _at(line, i):
    """A point part of the way between two entries of a line."""
    k = min(int(i), len(line)-2)
    return line[k]+(line[k+1]-line[k])*(i-k)


def joints(points, tris):
    """Joints of a person-shaped mesh in the body's own space, as {name: point}, left side only on +X."""
    body = Body(points, tris)
    skin = body.into(points)
    if body.alike < .6:
        raise ValueError("The left and right sides of this model do not match. Use a character standing straight, facing forward.")
    p = body.at
    z = p[:, 2]
    core = np.flatnonzero((np.abs(p[:, 0]) < .03) & (np.abs(z-.6) < .02))
    if not len(core):
        raise ValueError("This model has no body in the middle. Use one standing person without props.")
    middle = body.walk(core)
    found, sides = {}, []
    limb = np.zeros(len(p), bool)
    for s in (1, -1):
        line, wide, thick, far = body.arm(s, middle)
        before = lambda i: np.median(thick[i-10:i])
        ends = [i for i in range(22, 70) if thick[i] > 1.3*before(i) and thick[i+2] > 1.5*before(i) and line[i][0] > .035]
        ends = [i for i, last in zip(ends, [-9, *ends]) if i-last > 2]
        end = ends[-1] if ends else None                # An earlier jump is the opening of a wide sleeve.
        if end is None or np.linalg.norm(line[end]-line[2]) < .18:
            raise ValueError("The arms are hard to tell from the body. Use a model with its arms held away from its sides.")
        limb |= far < (end-2)*BAND
        sides.append(dict(s=s, line=line, end=end, r=np.median(thick[end-6:end-1]), wide=wide, loose=len(ends) > 1))
    # The hand is widest across the thumb. The wrist is where it has narrowed again.
    wide, end = np.mean([side["wide"] for side in sides], 0), min(side["end"] for side in sides)
    palm = 3+int(np.argmax(wide[3:int(.3*end)]))
    reach = wide[palm:palm+max(6, int(.24*end))]
    for side in sides:
        side["wrist"] = palm+int(np.argmax(reach <= 1.2*reach.min()))
    trunk = ~limb
    levels = np.arange(.0, 1, CELL)+CELL/2
    row = np.minimum((z/CELL).astype(int), len(levels)-1)
    def section(k, keep):
        return p[(np.abs(row-k) <= 1) & keep]
    level = lambda height: int(np.clip(height/CELL, 0, len(levels)-1))
    pit = min(side["line"][side["end"]][2] for side in sides)
    def edge(k):
        """Half the width of the body at a level, without hair, straps or hanging cloth."""
        q = section(k, trunk)
        out = np.minimum((np.abs(q[:, 0])/CELL).astype(int), 60)
        deep = np.array([np.ptp(q[out == i, 1]) if (out == i).any() else 0 for i in range(61)])
        return np.max(np.flatnonzero(deep >= .35*deep[:6].max()), initial=0)*CELL+CELL/2 if len(q) else 0
    flank = [edge(k) for k in range(len(levels))]
    # The neck is the narrowest place between the shoulders and the head.
    area = np.bincount(row[trunk & (np.abs(p[:, 0]) < .12)], minlength=len(levels)).astype(float)
    area = np.convolve(area, np.ones(3)/3, "same")
    lo, hi = level(pit+.02), len(levels)-3
    valley = [min(area[lo:k].max(), area[k+1:hi+2].max())/max(area[k], 1) for k in range(lo+1, hi)]
    neck = levels[lo+1+int(np.argmax(valley))] if max(valley) > 1.25 else None
    # A wide sleeve meets the shirt before the shoulder.
    inner = np.mean([side["line"][side["end"]][0]+(-.005 if side["loose"] else .022) for side in sides])
    chest = np.median([flank[k] for k in range(level(pit-.06), level(pit-.025))])
    for side in sides:
        line, end = side["line"], side["end"]
        along = line[end-3]-line[side["wrist"]]
        raised = 1-min(1., max(0., (abs(along[2])/np.linalg.norm(along)-.35)/.3))   # 1 for a T-pose, 0 for hanging arms.
        path = line[:end+12]
        level_arm = path[np.argmin(np.abs(path[:, 0]-min(chest, inner)))]
        q = p*[side["s"], 1, 1]
        column = q[(np.abs(q[:, 0]-chest) < CELL) & (z < (neck or .9))]
        top = column[:, 2].max()
        cap = column[column[:, 2] > top-.05]
        hanging = np.array([chest, cap[:, 1].mean(), top+CELL/2-side["r"]])
        side["shoulder"] = level_arm*raised+hanging*(1-raised)
    shoulder = np.mean([side["shoulder"] for side in sides], axis=0)
    neck = neck or shoulder[2]+.045
    # Between the legs the body has no depth in the middle.
    split = level(.62*neck)
    for k in range(split, level(.2), -1):
        q = section(k, trunk)
        center = q[np.abs(q[:, 0]) < CELL]
        if not len(center) or np.ptp(center[:, 1])+CELL < .72*(np.ptp(q[:, 1])+CELL):
            break
    crotch = levels[k]
    width = flank[level(crotch+.05)]
    hip = np.clip((crotch+.6*width+.65*(neck-.025))/2, .3, .62)
    for side in sides:
        s = side["s"]
        q = p*[s, 1, 1]
        def leg(height, thick=1):
            return q[(np.abs(row-level(height)) <= thick) & trunk & (q[:, 0] > 0)]
        sole = leg(0, 3)
        shin = np.quantile(leg(.13, 3)[:, 1], .03)
        toe = np.quantile(sole[:, 1], .01)
        ankle = next((h for h in levels if h > .025 and leg(h)[:, 1].min() > shin-.25*(shin-toe)), .05)+.005
        center = lambda h: np.array([*leg(h)[:, :2].mean(0), h])
        front = sole[sole[:, 1] < toe+.02]
        rear = np.quantile(sole[:, 1], .99)
        side.update(ankle=center(ankle), toe=np.array([front[:, 0].mean(), toe, .01]),
                    heel=np.array([sole[sole[:, 1] > rear-.02][:, 0].mean(), rear-.008, 0]),
                    hip=np.array([.45*width, section(level(hip), trunk)[:, 1].mean(), hip]))
        side["knee"] = center((hip+ankle)/2)
    # Armor leaves its gaps at the joints, so a plate around the forearm ends at the elbow.
    spots, same = np.unique(np.round(skin/1e-5).astype(int), axis=0, return_inverse=True)
    tied = same.ravel()[tris]
    piece = rigs._pieces(len(spots), np.concatenate((tied[:, :2], tied[:, 1:])))[same.ravel()]
    def bracer(side, elbow):
        line, wrist = side["line"], side["wrist"]
        q = skin*[side["s"], 1, 1]
        near = np.flatnonzero(q[:, 0] > line[side["end"]][0])
        band = np.concatenate([np.argmin(((part[:, None]-line[None, :side["end"]])**2).sum(2), 1)
                               for part in np.array_split(q[near], len(near)//20000+1)])
        whole = np.bincount(piece)
        for k in np.unique(piece[near]):
            own = band[piece[near] == k]
            if len(own) < whole[k]:
                continue
            low, high = np.quantile(own, (.02, .98))
            around = np.ptp(q[piece == k], axis=0)[1:].min() > .6*side["wide"][int((low+high)/2)]
            if around and abs(low-wrist) < .4*(elbow-wrist) and 0 < high-elbow < .35*(elbow-wrist):
                return min(int(high), side["end"]-4)
        return elbow
    back = lambda h, by: section(level(h), trunk & (np.abs(p[:, 0]) < .1))[:, 1].mean()+by
    low, high = hip+.01, neck-.025
    found = dict(pelvis=(0, back(low, 0), low), waist=(0, back(low+.28*(high-low), .003), low+.28*(high-low)),
                 chest=(0, back(low+.6*(high-low), .01), low+.6*(high-low)), neck=(0, back(neck, 0), high),
                 head=(0, back(neck, 0), neck+.03), top=(0, back(neck, 0), 1))
    found = {k: np.array(v) for k, v in found.items()}
    for side in sides:
        line, wrist = side["line"], _at(side["line"], side["wrist"])
        middle = range(side["wrist"]+4, side["end"]+1)
        elbow = min(middle, key=lambda i: abs(np.linalg.norm(line[i]-side["shoulder"])-1.03*np.linalg.norm(line[i]-wrist)))
        elbow = bracer(side, elbow)
        side.update(wrist=wrist, elbow=line[elbow], fingers=line[1], trunk=trunk, pit=pit)
        long = np.linalg.norm(line[1]-wrist)
        # The flanks stay with the body when an arm goes up.
        side["ribs"] = [np.array([.75*flank[level(h)], back(h, 0), h]) for h in np.linspace(low+.1*(high-low), pit-.03, 5)]
        side["digits"] = fingers(skin*[side["s"], 1, 1], tris, wrist, (line[1]-wrist)/long, long)
    return body, found, sides


# Bringing a model in

READERS = {".glb": "import_scene.gltf", ".gltf": "import_scene.gltf", ".vrm": "import_scene.gltf", ".fbx": "import_scene.fbx", ".obj": "wm.obj_import",
           ".usd": "wm.usd_import", ".usdc": "wm.usd_import", ".usda": "wm.usd_import", ".usdz": "wm.usd_import",
           ".ply": "wm.ply_import", ".stl": "wm.stl_import"}


def _read(scene, path):
    """Everything in a model file, linked to the scene."""
    path = Path(path).expanduser()
    if not path.is_file():
        raise ValueError(f"No model at {path}. Put it in the film folder and list it in the shot's assets")
    before = set(bpy.data.objects)
    if path.suffix.lower() == ".blend":
        with bpy.data.libraries.load(str(path)) as (source, wanted):
            wanted.objects = source.objects
        for ob in wanted.objects:
            if ob and ob.name not in scene.objects:
                scene.collection.objects.link(ob)
    elif path.suffix.lower() in READERS:
        module, name = READERS[path.suffix.lower()].split(".")
        with tempfile.TemporaryDirectory() as folder:
            if path.suffix.lower() == ".vrm":  # An avatar file is a renamed .glb.
                path = shutil.copy(path, Path(folder)/f"{path.stem}.glb")
            getattr(getattr(bpy.ops, module), name)(filepath=str(path))
    else:
        raise ValueError(f"Cannot open {path.suffix or path.name}. Use one of: {', '.join([*READERS, '.blend'])}")
    return [ob for ob in bpy.data.objects if ob not in before]


def _clean(scene, objects):
    """The character's meshes in their modeled pose, free of any old skeleton."""
    bones = [ob for ob in objects if ob.type == "ARMATURE"]
    shapes = {b.custom_shape for rig in bones for b in rig.pose.bones if b.custom_shape}
    for rig in bones:
        rig.data.pose_position = "REST"
        rig.animation_data_clear()
    meshes = [ob for ob in objects if ob.type == "MESH" and len(ob.data.polygons) and ob not in shapes and not ob.hide_render]
    worn = [ob for ob in meshes if ob.find_armature() or any(m.type == "ARMATURE" for m in ob.modifiers) or ob.parent in bones]
    meshes = worn or meshes
    if not meshes:
        raise ValueError("There is no mesh in this model")
    bpy.context.view_layer.update()
    for ob in meshes:
        for mod in list(ob.modifiers):
            if mod.type == "MULTIRES":
                mod.levels = min(mod.levels, 2)
            elif mod.type == "ARMATURE":
                ob.modifiers.remove(mod)
    graph = bpy.context.evaluated_depsgraph_get()
    kept = []
    for ob in meshes:
        placed = ob.matrix_world.copy()
        if ob.data.users > 1:
            ob.data = ob.data.copy()
        if any(m.type != "SUBSURF" for m in ob.modifiers):
            ob.data = bpy.data.meshes.new_from_object(ob.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
            ob.modifiers.clear()
        ob.animation_data_clear()
        ob.vertex_groups.clear()
        ob.parent = None
        ob.constraints.clear()
        ob.matrix_world = placed
        kept.append(ob)
    for ob in objects:
        if ob not in kept:
            bpy.data.objects.remove(ob)
    return kept


def _lit(parts):
    """Let the film's lights fall on materials that were saved to glow evenly, as avatars often are."""
    for mat in {slot.material for ob in parts for slot in ob.material_slots if slot.material and slot.material.node_tree}:
        nodes, links = mat.node_tree.nodes, mat.node_tree.links
        rays = [n for n in nodes if n.type == "LIGHT_PATH"]
        if not rays or any(n.type == "BSDF_PRINCIPLED" for n in nodes):
            continue
        for link in [link for n in rays for out in n.outputs for link in out.links]:
            target = link.to_socket
            links.remove(link)
            target.default_value = 1
        for glow in [n for n in nodes if n.type == "EMISSION"]:
            skin = nodes.new("ShaderNodeBsdfPrincipled")
            skin.inputs["Roughness"].default_value = .65
            skin.inputs["Base Color"].default_value = glow.inputs["Color"].default_value
            for link in list(glow.inputs["Color"].links):
                links.new(link.from_socket, skin.inputs["Base Color"])
            for link in list(glow.outputs[0].links):
                links.new(skin.outputs[0], link.to_socket)
            nodes.remove(glow)


def _upright(parts):
    """Stand up a model that was saved lying on its back, as happens when a file does not say which way is up."""
    points = np.concatenate([rigs._world_mesh(ob)[0] for ob in parts])
    wide, deep, tall = np.ptp(points, axis=0)
    if tall < .6*min(wide, deep):
        x, y = points[:, 0]-np.median(points[:, 0]), points[:, 1]
        center = y[np.abs(x) < .03*deep]                # The head is in the middle. The feet are not.
        up = 1 if y.max()-center.max() < center.min()-y.min() else -1
        for ob in parts:
            ob.matrix_world = Matrix.Rotation(up*radians(90), 4, "X") @ ob.matrix_world
        bpy.context.view_layer.update()


def person(name, scene, model, height=None):
    """A human-shaped model with a skeleton, standing at the center of the scene and facing -Y.

    model   a file, or the meshes of one character that are already in the scene
    height  meters, or None to keep the size it has

    A head without a face can get one with add_face(). See faces.Creature."""
    if scene != bpy.context.scene:
        raise ValueError("Make the supplied scene active first.")
    objects = _read(scene, model) if isinstance(model, (str, Path)) else list(model)
    parts = _clean(scene, objects)
    bpy.context.view_layer.update()
    _upright(parts)
    _lit(parts)
    points, polys = [], []
    for ob in parts:
        at, f, _ = rigs._world_mesh(ob)
        start = sum(map(len, points))
        polys += [tuple(start+i for i in face) for face in f]
        points.append(at)
    try:
        body, spine, sides = joints(np.concatenate(points), rigs.triangles(polys))
    except (ValueError, IndexError) as error:
        if not re.search("zero-size|empty|out of bounds|argmax|argmin", str(error)):
            raise
        raise ValueError("The body, arms and legs of this model cannot be told apart. Use one standing person facing forward, with the arms "
                         "held away from the sides and no props") from error
    if any(not side["ankle"][2] < side["knee"][2] < side["hip"][2] or side["ankle"][2] > .25 for side in sides):
        raise ValueError("This model has no two legs that reach the ground. Use one standing person facing forward, without a base or props.")
    size = height or body.size
    if not .02 < size < 100:
        raise ValueError(f"This model is {size:.3g} m tall. Pass height= in meters.")
    place = (Matrix.Diagonal((size, size, size, 1)) @ Matrix.Translation((body.shift, 0, 0)) @ Matrix.Rotation(body.yaw, 4, "Z")
             @ Matrix.Diagonal((1/body.size, 1/body.size, 1/body.size, 1)) @ Matrix.Translation(-V(body.base)))
    for ob in parts:
        full = place @ ob.matrix_world
        ob.data.transform(full, shape_keys=True)
        if full.determinant() < 0:
            ob.data.flip_normals()
        ob.matrix_world = Matrix.Identity(4)
    return faces.Creature(name, scene, _plan(body, spine, sides, size), parts)


def _plan(body, spine, sides, size):
    at = {k: V(p)*size for k, p in spine.items()}
    plan = rigs.Plan()
    plan.bone("pelvis", None, at["pelvis"], at["waist"]).bone("spine", "pelvis", at["waist"], at["chest"])
    plan.bone("chest", "spine", at["chest"], at["neck"]).bone("neck", "chest", at["neck"], at["head"])
    plan.bone("head", "neck", at["head"], at["top"])
    for side in sides:
        s, end = side["s"], ".L" if side["s"] > 0 else ".R"
        def point(key):
            return V(side[key]*[s, 1, 1])*size
        hip, knee, ankle, toe = (point(k) for k in ("hip", "knee", "ankle", "toe"))
        ahead = (toe-ankle)*V((1, 1, 0))
        ahead.normalize()
        ball = V((*(toe+(point("heel")-toe)*.33).xy, .3*ankle.z))
        plan.leg("leg"+end, "pelvis", hip, knee+ahead*.010*size, ankle, ball, bend=ahead, tip=V((*toe.xy, ball.z*.7)), heel=point("heel"))
        # Models often stand with their legs apart. Bring the feet back under the hips.
        plan.limbs["leg"+end]["home"] = V((s*min(abs(ankle.x), 1.1*abs(hip.x)+.008*size), ankle.y, 0))
        shoulder, elbow, wrist, fingers = (point(k) for k in ("shoulder", "elbow", "wrist", "fingers"))
        ribs = [V(q*[s, 1, 1])*size for q in side["ribs"]]
        for a, b in zip(ribs, ribs[1:]):                # The belt belongs to the hips.
            z = (a.z+b.z)/2
            plan.ribs.append(("chest" if z > at["chest"].z else "spine" if z > at["waist"].z else "pelvis", a, b))
        if side["digits"]:  # The hand bone ends at the knuckles.
            fingers = V(np.mean([digit["root"] for digit in side["digits"][1:]], axis=0)*[s, 1, 1])*size
        plan.bone("shoulder"+end, "chest", V((.22*shoulder.x, shoulder.y, shoulder.z)), shoulder)
        plan.arm("arm"+end, "shoulder"+end, shoulder, elbow, wrist, fingers, bend=(0, 1, 0), human=True)
        _hang(plan, body, side, "arm"+end, size)
        if side["digits"]:
            _digits(plan, side, "arm"+end, size)
    return plan


NAMES = {3: ("thumb", "index", "pinky"), 4: ("thumb", "index", "middle", "pinky"), 5: ("thumb", "index", "middle", "ring", "pinky")}


def _digits(plan, side, arm, size):
    """Find the joints of the fingers along their middle lines."""
    s, lines = side["s"], []
    for k, digit in enumerate(side["digits"]):
        line = digit["line"][:digit["end"]][::-1]
        if k == 0:  # The thumb's first joint is deep in the palm.
            line = np.vstack((line[0]+(line[0]-digit["tip"])*.42, line))
        line = np.vstack((line, digit["tip"]))*[s, 1, 1]*size
        far = np.concatenate(([0], np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))))
        lines.append([V([np.interp(t*far[-1], far, line[:, i]) for i in range(3)]) for t in (0, .38, .71, 1)])
    add_fingers(plan, arm, lines)


def add_fingers(plan, arm, lines):
    """Add bones to the fingers, thumb first, and let them curl a little, like a hand at rest."""
    s, end = 1 if plan[f"{arm} hand"][1].x >= 0 else -1, arm[-2:] if arm[-2:] in (".L", ".R") else "."+arm
    _, wrist, tip = plan[f"{arm} hand"]
    along = (sum((q[0] for q in lines[1:]), V())/len(lines[1:])-wrist).normalized()
    across = lines[1][0]-lines[-1][0]                   # From the little finger to the index finger.
    palm = along.cross(across).normalized()*s
    plan.limbs[arm]["palm"] = palm
    if f"{arm} hand" in plan.stance:
        face_thigh(plan, arm)
    count = len(lines)
    for k, (name, points) in enumerate(zip(NAMES[count], lines)):
        plan.chain(name+end, f"{arm} hand", points)
        way = (points[-1]-points[0]).normalized()
        toward = palm if k else (palm*.6-across.normalized()*.8)
        axis = way.cross(toward).normalized()
        share = (k-1)/max(1, count-2)                   # A resting hand curls more toward the little finger.
        rest = (12+12*share, 26+8*share, 14+4*share) if k else (0, 8, 14)
        fist = (78, 98, 60) if k else (28, 42, 55)
        before, bends = along if k else way, []
        for a, b, wish in zip(points, points[1:], rest):
            now = (b-a).normalized()
            flat = [(v-axis*v.dot(axis)).normalized() for v in (before, now)]
            has = degrees(atan2(flat[0].cross(flat[1]).dot(axis), flat[0].dot(flat[1])))
            bends.append((has, max(0., min(wish, wish-has))))
            before = now
        plan.fingers.setdefault(arm, {})[name+end] = dict(axis=axis, bends=[(has, add, full) for (has, add), full in zip(bends, fist)])


def face_thigh(plan, arm):
    """Turn the palm of a hanging arm toward the thigh. The forearm takes part of the twist, like a real one."""
    _, lower, hand = plan.limbs[arm]["bones"]
    s, turned = 1 if plan[hand][1].x >= 0 else -1, plan.stance[hand]
    down = (turned @ (plan[hand][2]-plan[hand][1])).normalized()
    flat = [(v-down*v.dot(down)).normalized() for v in (turned @ plan.limbs[arm]["palm"], V((-s, .35, 0)))]
    twist = max(-75., min(75., degrees(atan2(flat[0].cross(flat[1]).dot(down), flat[0].dot(flat[1])))))
    plan.stance[hand] = Matrix.Rotation(radians(twist), 3, down) @ turned
    plan.stance[lower] = Matrix.Rotation(radians(.45*twist), 3, down) @ plan.stance[lower]


def _hang(plan, body, side, arm, size):
    s, skin = side["s"], body.at[side["trunk"]]*size
    hang(plan, arm, skin[(skin[:, 0]*s > 0) & (skin[:, 2] > .3*size) & (skin[:, 2] < (side["pit"]-.03)*size)], side["r"], size)


def hang(plan, arm, skin, thick, size, most=24):
    """Let the arm hang down beside the body, as close as the skin of the trunk allows. Thick is the arm's radius for a height of 1.
    Most is the widest angle to try. Returns whether the arm is clear of the body."""
    s, upper, lower, hand = 1 if arm.endswith(".L") else -1, *plan.limbs[arm]["bones"]
    (_, a, b), (_, _, c), (_, _, d) = (plan[n] for n in (upper, lower, hand))
    def swing(out, back):
        return V((s*sin(radians(out)), sin(radians(back)), -cos(radians(out)))).normalized()
    # Where the elbow has to stay out, the forearm still comes back toward the thigh.
    for out, inward in ((out, inward) for out in range(6, most+2, 2) for inward in (12, 8, 4)):
        down, bent = swing(out, 3), swing(out-inward, -13)
        elbow = a+down*(b-a).length
        wrist = elbow+bent*(c-b).length
        tip = wrist+bent*(d-c).length
        # A sleeve may press against the shirt. Forearms and hands stay clear of the hips.
        spots = np.array([a+down*(b-a).length, *(elbow+bent*(c-b).length*t for t in (.33, .67, 1)), *(wrist+(tip-wrist)*t for t in (.35, .7))])
        gap = np.array([np.linalg.norm(skin-p, axis=1).min() for p in spots])/size
        level = [skin[(np.abs(skin[:, 1:]-p[1:]) < .025*size).all(1), 0]*s for p in spots]
        beside = all(not len(x) or p[0]*s > x.max() for x, p in zip(level, spots))      # Deep inside wide hips is far from the skin too.
        clear = beside and (gap > np.array([.5, .65, .65, .75, .65, .6])*thick+.004).all()
        if clear:
            break
    first = (b-a).normalized().rotation_difference(down).to_matrix()
    second = (first @ (c-b)).normalized().rotation_difference(bent).to_matrix() @ first
    ahead = (second @ (d-c)).normalized()               # Most of a bent wrist straightens too.
    third = ahead.rotation_difference(ahead.lerp(bent, .75).normalized()).to_matrix() @ second
    plan.stance.update({upper: first, lower: second, hand: third})
    return clear
