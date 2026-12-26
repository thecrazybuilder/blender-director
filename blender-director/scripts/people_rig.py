"""Build a person saved by people.py inside Blender: body, clothes, hair, artists' joint weights, gaze and expressions.

    blender -b -P people_rig.py -- FILM NAME PICTURE.jpg    draws a person
"""
from collections import Counter
from math import asin, atan2, degrees, floor, pi, radians, sin
from pathlib import Path
import gzip
import json
import re
import subprocess
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector as V
from mathutils.kdtree import KDTree
from mathutils.bvhtree import BVHTree
sys.path.insert(0, str(Path(__file__).resolve().parent))
import autorig  # noqa: E402
import fabric  # noqa: E402
import looks  # noqa: E402
import media  # noqa: E402
import people  # noqa: E402
import rigs  # noqa: E402
import strands  # noqa: E402

BODY = 13380                                            # The first points are the body. Helpers for clothes and joints follow.
DIGITS = ("thumb", "index", "middle", "ring", "pinky")
# Which of the artists' bones each of ours takes over.
BONES = [(r"root|pelvis.*|spine05|special03", "pelvis"), (r"spine0[34]", "spine"), (r"spine0[12]|breast.*", "chest"), (r"neck.*", "neck"),
         (r"(?:clavicle|shoulder01)(\..)", r"shoulder\1"), (r"upperarm..(\..)", r"arm\1 upper"), (r"lowerarm..(\..)", r"arm\1 lower"),
         (r"(?:wrist|metacarpal\d)(\..)", r"arm\1 hand"), (r"upperleg..(\..)", r"leg\1 thigh"), (r"lowerleg..(\..)", r"leg\1 shin"),
         (r"foot(\..)", r"leg\1 foot"), (r"toe.*(\..)", r"leg\1 toes")]
# Expressions as amounts of the artists' face shapes. Names without left or right move both sides.
MOODS = {
    "happy": {"mouth-corner-puller": .8, "mouth-part-later": .25, "eye-slit": .3, "eyebrows-up": .1},
    "sad": {"eyebrows-inner-up": .9, "eyebrows-down": .15, "mouth-depression": .55, "eye-closure": .16, "mouth-elevation": .25},
    "crying": {"eyebrows-inner-up": 1., "eyebrows-down": .45, "eye-closure": .55, "eye-slit": .4, "mouth-depression-retraction": .3,
               "mouth-depression": .4, "mouth-elevation": .4},
    "angry": {"eyebrows-down": 1., "eye-slit": .45, "mouth-compression": .5, "nose-dilatation": .6},
    "afraid": {"eyebrows-up": .5, "eyebrows-inner-up": .7, "eye-opened-up": .9, "mouth-retraction": .5, "mouth-open": .15},
    "surprised": {"eyebrows-up": 1., "eye-opened-up": .8, "mouth-open": .4},
    "pain": {"eyebrows-down": .9, "eyebrows-inner-up": .4, "eye-closure": .6, "eye-slit": .5, "mouth-upward-retraction": .6, "nose-compression": .5,
             "mouth-open": .12},
    "disgusted": {"nose-elevation": .8, "eyebrows-down": .5, "eye-slit": .4, "mouth-depression": .4},
}
# Mouth shapes for speech.
SOUNDS = {
    "say a": {"mouth-open": .5}, "say e": {"mouth-open": .22, "mouth-retraction": .35}, "say i": {"mouth-open": .1, "mouth-retraction": .5},
    "say o": {"mouth-open": .35, "mouth-pursing": .45}, "say u": {"mouth-open": .1, "mouth-protusion": .4, "mouth-pursing": .6},
    "say m": {"mouth-compression": .35}, "say f": {"mouth-open": .06, "mouth-elevation": .35},
}


def _obj(path):
    """Points, texture points, faces as corners of (point, texture point), and the points of each named group."""
    points, uv, faces, groups, group = [], [], [], {}, ""
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        key, _, rest = line.partition(" ")
        if key == "v":
            points.append([float(x) for x in rest.split()[:3]])
        elif key == "vt":
            uv.append([float(x) for x in rest.split()[:2]])
        elif key == "g":
            group = rest.strip()
        elif key == "f":
            corners = [(c+"/").split("/")[:2] for c in rest.split()]
            faces.append([(int(a)-1, int(b)-1 if b else -1) for a, b in corners])
            groups.setdefault(group, []).append(len(faces)-1)
    return np.array(points), np.array(uv), faces, groups


def _target(home, path):
    """How far one of the artists' shapes moves each point."""
    rows = [line.split() for line in gzip.open(home/"body"/"targets"/(path+".target.gz"), "rt", encoding="utf-8")
            if line.strip() and line[0] != "#"]
    return np.array([int(r[0]) for r in rows], int), np.array([[float(x) for x in r[1:4]] for r in rows]).reshape(-1, 3)


class _Fit:
    """How a part follows the body: each point hangs on three points of the body with an offset."""

    def __init__(self, folder):
        rows, hidden, scales, mode = [], [], {}, ""
        self.mesh = self.material = None
        for line in next(folder.glob("*.mhclo")).read_text(encoding="utf-8", errors="replace").splitlines():
            words = line.split()
            if not words or line[0] == "#":
                continue
            if words[0] in ("verts", "delete_verts"):
                mode = words[0]
            elif words[0][0].isalpha():                 # Some files have these lines between the points.
                if words[0] in ("x_scale", "y_scale", "z_scale"):
                    scales["xyz".index(words[0][0])] = int(words[1]), int(words[2]), float(words[3])
                elif words[0] == "obj_file":
                    self.mesh = folder/Path(words[1]).name
                elif words[0] == "material":
                    self.material = folder/Path(words[1]).name
            elif mode == "verts":
                rows.append([float(x) for x in words] if len(words) == 9 else [int(words[0])]*3+[1, 0, 0, 0, 0, 0])
            elif mode == "delete_verts":
                for first, last in re.findall(r"(\d+)(?:\s*-\s*(\d+))?", line):
                    hidden += range(int(first), int(last or first)+1)
        rows = np.array(rows)
        self.on, self.share, self.offset = rows[:, :3].astype(int), rows[:, 3:6], rows[:, 6:]
        self.hidden, self.scales = hidden, scales

    def picture(self):
        note = self.material.read_text(encoding="utf-8", errors="replace")
        return self.material.parent/re.split(r"[\\/ ]", re.search(r"diffuseTexture (.+)", note)[1].strip())[-1]

    def place(self, body):
        size = np.array([abs(body[a, k]-body[b, k])/usual for k, (a, b, usual) in sorted(self.scales.items())]) if len(self.scales) == 3 else 1
        return self.carry(body)+self.offset*size

    def carry(self, values):
        return (values[self.on]*self.share[:, :, None]).sum(1)


def _linear(text):
    c = np.array([int(text[i:i+2], 16)/255 for i in (0, 2, 4)])
    return np.where(c <= .04045, c/12.92, ((c+.055)/1.055)**2.4)


def _tone(image):
    """The average color of the visible part of a picture."""
    pixels = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(-1, image.channels)[::7]
    if image.channels == 4 and (pixels[:, 3] > .5).any():
        pixels = pixels[pixels[:, 3] > .5]
    return (pixels[:, :3]**2.2).mean(0)


def _loud(image):
    """How strongly light and dark alternate on a cloth. Folds stay below .3 and printed patterns reach .5 and more."""
    px = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(px)
    px = px.reshape(-1, 4)[::7]
    light = np.log(np.maximum(px[px[:, 3] > .5][:, :3] @ np.array([.2126, .7152, .0722]), .01))
    return float(light.std()) if len(light) else 0.


def _grain(image):
    """How much more a picture changes across than along its height: above 1 strands run up and down, near 1 they curl, below 1 they lie flat."""
    wide, high = image.size
    pixels = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(high, wide, image.channels)
    gray = pixels[..., :3].mean(-1)*(pixels[..., 3] if image.channels == 4 else 1)
    k = max(1, max(wide, high)//1024)
    gray = gray[::k, ::k]
    return float(np.abs(np.diff(gray, axis=1)).mean()/max(np.abs(np.diff(gray, axis=0)).mean(), 1e-6))


def _material(kind, note, color=None):
    """An editable material from the artists' description. A color dyes the cloth or hair and keeps its folds and strands."""
    facts = {}
    if note and note.is_file():
        for line in note.read_text(encoding="utf-8", errors="replace").splitlines():
            key, _, value = line.strip().partition(" ")
            facts[key] = value.strip()
    mat = bpy.data.materials.new(note.stem if note else kind)
    if not mat.node_tree:
        mat.use_nodes = True
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")

    def picture(key, data=False):
        file = note.parent/re.split(r"[\\/]", facts[key])[-1] if facts.get(key) else None
        if not file or not file.is_file():
            return None
        node = nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(file), check_existing=True)
        if data:
            node.image.colorspace_settings.name = "Non-Color"
        return node

    cover = picture("diffuseTexture")
    if cover:
        output = cover.outputs["Color"]
        if color is not None:
            usual = max(.004, float(_tone(cover.image) @ np.array([.2126, .7152, .0722])))
            gray, scale, dye = nodes.new("ShaderNodeRGBToBW"), nodes.new("ShaderNodeMath"), nodes.new("ShaderNodeVectorMath")
            link(output, gray.inputs[0])
            scale.operation, scale.inputs[1].default_value = "DIVIDE", usual
            link(gray.outputs[0], scale.inputs[0])
            loud = _loud(cover.image) if kind in CLOTH else 0
            if loud > .4:                               # A plain color was asked for, so a print fades into it.
                calm = nodes.new("ShaderNodeMath")
                calm.operation, calm.inputs[1].default_value = "POWER", .12/loud
                link(scale.outputs[0], calm.inputs[0])
                scale = calm
            limit = nodes.new("ShaderNodeClamp")
            limit.inputs["Max"].default_value = 2.6
            link(scale.outputs[0], limit.inputs["Value"])
            dye.operation, dye.inputs[0].default_value = "SCALE", color
            link(limit.outputs[0], dye.inputs["Scale"])
            output = dye.outputs[0]
        link(output, shader.inputs["Base Color"])
        if kind in ("hair", "beard", "brows", "lashes", "eyes") or facts.get("transparent") == "True":
            link(cover.outputs["Alpha"], shader.inputs["Alpha"])
            mat.surface_render_method = "DITHERED"
    else:
        plain = [float(x) for x in facts.get("diffuseColor", ".5 .5 .5").split()[:3]]
        shader.inputs["Base Color"].default_value = (*(plain if color is None else color), 1)
    bumps = picture("normalmapTexture", True) if "objnorm" not in facts.get("normalmapTexture", "") else None
    if bumps:
        normal = nodes.new("ShaderNodeNormalMap")
        link(bumps.outputs["Color"], normal.inputs["Color"])
        link(normal.outputs[0], shader.inputs["Normal"])
    shader.inputs["Roughness"].default_value = {"skin": .52, "hair": .55, "beard": .5, "brows": .6, "lashes": .6, "eyes": .04, "teeth": .25,
                                                "tongue": .35, "shoes": .5}.get(kind, .8)
    if kind in ("hair", "beard", "brows", "lashes"):
        shader.inputs["Specular IOR Level"].default_value = .25
        curly = cover and kind in ("hair", "beard") and .75 < _grain(cover.image) < 1.35
        if curly:                                       # Curls scatter light. A shine would show the pieces the hair is made of.
            shader.inputs["Roughness"].default_value, shader.inputs["Specular IOR Level"].default_value = 1., .04
        elif cover and kind in ("hair", "beard"):       # The shine breaks up along the strands.
            gray, lines = nodes.new("ShaderNodeRGBToBW"), nodes.new("ShaderNodeBump")
            lines.inputs["Strength"].default_value, lines.inputs["Distance"].default_value = .5, .001
            link(cover.outputs["Color"], gray.inputs[0])
            link(gray.outputs[0], lines.inputs["Height"])
            if bumps:
                link(normal.outputs[0], lines.inputs["Normal"])
            link(lines.outputs[0], shader.inputs["Normal"])
    if kind == "skin":                                  # Light enters real skin and leaves nearby. Pores break up the shine.
        shader.inputs["Subsurface Weight"].default_value = .15
        shader.inputs["Subsurface Radius"].default_value = (1, .35, .2)
        shader.inputs["Subsurface Scale"].default_value = .012
        where, pores, bump = (nodes.new(f"ShaderNode{n}") for n in ("TexCoord", "TexNoise", "Bump"))
        pores.inputs["Scale"].default_value, pores.inputs["Detail"].default_value = 900, 3
        bump.inputs["Strength"].default_value, bump.inputs["Distance"].default_value = .12, .0004
        link(where.outputs["UV"], pores.inputs["Vector"])
        link(pores.outputs[0], bump.inputs["Height"])
        link(bump.outputs[0], shader.inputs["Normal"])
    elif kind in CLOTH:
        shader.inputs["Sheen Weight"].default_value = .15
    return mat


CLOTH = ("top", "bottom", "full", "hat", "gloves")
FABRICS = {"leather": "leather", "jeans": "canvas", "knit": "wool", "sweater": "wool", "suit": "wool", "coat": "wool", "jacket": "wool",
           "dress": "silk", "skirt": "silk", "gown": "silk", "blouse": "silk"}


class Person(rigs.Rig):
    """A rigs.Rig with a face. pose() also takes look, attention, face and blink."""

    def __init__(self, scene, name, home, cloth=True):
        note = home/f"{name}.json"
        if not note.is_file():
            known = [p["name"] for p in people.saved(home.parents[1])]
            raise FileNotFoundError(f"There is no person called {name} in this film. "+(f"Saved: {', '.join(known)}. " if known else "")
                                    + "Make one with the make_person tool or people.py make.")
        self.details = details = json.loads(note.read_text(encoding="utf-8"))
        body, uv, faces, groups = _obj(home/"body"/"base.obj")
        for path, amount in details["shapes"].items():
            at, moves = _target(home, path)
            np.add.at(body, at, moves*amount)
        fits = [(p, _Fit(home/"parts"/p["id"])) for p in details["parts"] if p["kind"] != "skin"]
        fits += [(dict(id=key, kind={"eyeballs": "eyes"}.get(key, key)), _Fit(home/"parts"/key)) for key in people.ALWAYS]
        placed = [fit.place(body) for _, fit in fits]
        meshes = [_obj(fit.mesh)[1:3] for _, fit in fits]
        # MakeHuman works in decimeters with Y up. Stand the person on their soles at the height that was asked for.
        size = details["height"]
        self.scale = size/(np.ptp(body[:BODY, 1]))
        low = min(p[:, 1].min() for p in (body[:BODY], *placed))
        middle = body[groups_points(faces, groups, "joint-pelvis")].mean(0)
        into = lambda p: np.column_stack((p[:, 0]-middle[0], middle[2]-p[:, 2], p[:, 1]-low))*self.scale
        world, placed = into(body), [into(p) for p in placed]
        joint = lambda key: V(world[groups_points(faces, groups, "joint-"+key)].mean(0))

        weights = json.loads((home/"body"/"weights.json").read_text(encoding="utf-8"))["weights"]
        plan = self._skeleton(world, joint, size)
        names = list(plan)
        self.shares = np.zeros((len(body), len(names)))
        for bone, rows in weights.items():
            ours = _ours(bone)
            rows = np.array(rows, float).reshape(-1, 2)     # Some bones move nothing themselves.
            np.add.at(self.shares, (rows[:, 0].astype(int), names.index(ours)), rows[:, 1])
        trunk = self.shares[:, [names.index(n) for n in ("pelvis", "spine", "chest", "leg.L thigh", "leg.R thigh")]].sum(1) > .6
        skins = np.vstack([world[:BODY][trunk[:BODY]], *(p[fit.carry(trunk[:, None].astype(float))[:, 0] > .6]
                                                        for p, (part, fit) in zip(placed, fits) if part["kind"] in CLOTH)])
        for side, s in ((".L", 1), (".R", -1)):
            arm, a, b = "arm"+side, *plan[f"arm{side} lower"][1:]
            lower = self.shares[:BODY, names.index(f"{arm} lower")] > .9
            line = np.array((b-a).normalized())
            around = world[:BODY][lower]-np.array(a)
            thick = np.linalg.norm(around-np.outer(around @ line, line), axis=1).mean()/size
            beside = skins[(skins[:, 0]*s > 0) & (skins[:, 2] > .3*size) & (skins[:, 2] < joint("l-shoulder").z-.10*size)]
            autorig.hang(plan, arm, beside, thick, size)
            autorig.add_fingers(plan, arm, [[joint(f"{side[1].lower()}-finger-{k}-{i}") for i in (1, 2, 3, 4)] for k in range(1, 6)])
        order = names+[n for n in plan if n not in names]
        fingers = self.shares
        self.hair = self.strands = self.wind = None
        self.swings = {}
        super().__init__(name, scene, plan)
        self.shares = np.zeros((len(body), len(order)))
        self.shares[:, :len(names)] = fingers
        for bone, rows in weights.items():              # The fingers only exist now.
            digit = re.fullmatch(r"finger(\d)-(\d)(\..)", bone)
            if digit:
                rows, own = np.array(rows, float).reshape(-1, 2), order.index(f"{DIGITS[int(digit[1])-1]}{digit[2]}{digit[3]}")
                at = rows[:, 0].astype(int)
                np.add.at(self.shares, (at, own), rows[:, 1])
                np.add.at(self.shares, (at, order.index(f"arm{digit[3]} hand")), -rows[:, 1])
        assert order == list(self.joints)

        shown = _layers(world, faces, groups, fits, placed, meshes, size, trunk[:BODY])
        used = np.unique([a for f in shown for a, _ in f])
        number = np.full(len(body), -1)
        number[used] = np.arange(len(used))
        skin = next(p for p in details["parts"] if p["kind"] == "skin")
        self.body = self._mesh("Body", world[used], uv, [[(number[a], b) for a, b in f] for f in shown],
                               _material("skin", next((home/"parts"/skin["id"]).glob("*.mhmat"), None)))
        self.wears = {}
        grown = details.get("hair")
        tones = [_linear(grown["color"])] if grown else []
        tones += [_linear(p["color"]) if "color" in p else _tone(image) for p, fit in fits if p["kind"] in ("hair", "beard")
                 for image in [bpy.data.images.load(str(fit.picture()), check_existing=True)]]
        hair = tones[0] if grown else next((_linear(p["color"]) for p, _ in fits if p["kind"] == "hair" and "color" in p), None)
        self.weigh(self.body, self.shares[used])
        moving, skirts = [(self.body, lambda moves: moves[used])], []
        for (part, fit), at, (own_uv, own_faces) in zip(fits, placed, meshes):
            sheet = home/"parts"/"eyes"/(details["eyes"]+".mhmat") if part["kind"] == "eyes" else fit.material
            color = _linear(part["color"]) if "color" in part else None
            if part["kind"] == "brows":                 # Like the hair, a little darker.
                color = (color if color is not None else tones[0] if tones else np.array([.03, .018, .01]))*.6
            elif part["kind"] == "beard" and color is None and hair is not None:
                color = hair*.85
            ob = self._mesh(part["id"].replace("_", " ").capitalize(), at, own_uv, own_faces, _material(part["kind"], sheet, color))
            if part["kind"] == "eyes":
                w = np.zeros((len(at), len(order)))
                w[np.arange(len(at)), [order.index("eye.L" if x > 0 else "eye.R") for x in at[:, 0]]] = 1
            else:
                w = np.clip(fit.carry(self.shares), 0, None)
                w /= np.maximum(w.sum(1, keepdims=True), 1e-6)
                if part["kind"] in ("bottom", "full"):
                    edges = np.array([e.vertices[:] for e in ob.data.edges])
                    hangs = self._hanging(at, rigs.triangles([tuple(f.vertices) for f in ob.data.polygons]), edges, rigs._pieces(len(at), edges))
                    w = self._drape(w, at, hangs, order)
                    if hangs is not None:
                        skirts.append((ob, hangs))
            self.weigh(ob, w)
            moving.append((ob, fit.carry))
            if part["kind"] in ("hair", "beard", "brows", "lashes"):
                ob["soft"] = True                       # Hands may go through it.
            if part["kind"] in people.CLOTHES:
                self.wears[part["id"]] = ob
            elif part["kind"] == "hair":
                self.hair = ob
                self._loose(ob, w, tones[0] if tones else np.array([.03, .018, .01]), size, _grain(bpy.data.images.load(str(fit.picture()), check_existing=True)))
        skin = [[a for a, _ in faces[k]] for k in groups["body"]]
        covers = [(at, rigs.triangles([[a for a, _ in f] for f in own])) for (part, _), at, (_, own) in zip(fits, placed, meshes) if part["kind"] in CLOTH]
        hats = [(at, rigs.triangles([[a for a, _ in f] for f in own])) for (part, _), at, (_, own) in zip(fits, placed, meshes) if part["kind"] == "hat"]
        if grown:
            self._strands(grown, strands.Head(world, skin, joint, size, covers, hats), used, tones[0])
        if details.get("beard"):
            strands.build(scene, self.rig, strands.Head(world, skin, joint, size, covers, hats), details["beard"]["cut"], _linear(details["beard"]["color"]), name="Beard")
        if skirts:
            self._push(skirts, world, [faces[k] for k in groups["body"]], order, size)
        self.under = None
        if cloth:
            soft = [(self.wears[part["id"]], part, fit, at) for (part, fit), at in zip(fits, placed) if part["kind"] in ("top", "bottom", "full")]
            self.under = fabric.under(self, world, skin, self.shares, size)
        self._face(home, moving, body.shape)
        for ob in (self.body, *self.wears.values()):    # Rounder outlines in the picture, fast in the viewport.
            smooth = ob.modifiers.new("Smooth", "SUBSURF")
            smooth.levels, smooth.render_levels = 0, 1
            first = next((i for i, m in enumerate(ob.modifiers) if m.type == "SHRINKWRAP"), None)
            if first is not None:                       # Finer cloth wraps around a thigh better.
                ob.modifiers.move(len(ob.modifiers)-1, first)
        if cloth:
            tops = [at for ob, part, fit, at in soft if part["kind"] == "top"]
            for ob, part, fit, at in soft:
                fabric.wear(self, ob, self.under, size, part["kind"] == "bottom", np.linalg.norm(at-fit.carry(world), axis=1),
                            next((kind for word, kind in FABRICS.items() if word in part["id"]), "cotton"),
                            np.vstack(tops) if tops and part["kind"] == "bottom" else None)

    def _strands(self, grown, head, used, color):
        """Real hair that grows from the scalp. The skin below it is a little darker, as between real strands."""
        self.strands = self.hair = strands.build(self.scene, self.rig, head, grown["cut"], color)
        cut = grown["cut"]["length"]
        self.long = cut if not isinstance(cut, str) else head.eye[2]-head.level(cut)
        cover = np.clip((head.above[used]+4)/16, 0, 1)*(.55 if self.long < .012 else .85)
        layer = self.body.data.color_attributes.new("Scalp", "FLOAT_COLOR", "POINT")
        layer.data.foreach_set("color", np.column_stack([cover]*3+[np.ones(len(cover))]).astype(np.float32).ravel())
        tree = self.body.data.materials[0].node_tree
        shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        mask, mix = tree.nodes.new("ShaderNodeAttribute"), tree.nodes.new("ShaderNodeMix")
        mask.attribute_name, mix.data_type = "Scalp", "RGBA"
        first, second = [i for i in mix.inputs if i.type == "RGBA"]
        second.default_value = (*[float(c)*.5 for c in color], 1)
        tree.links.new(shader.inputs["Base Color"].links[0].from_socket, first)
        tree.links.new(mask.outputs["Fac"], next(i for i in mix.inputs if i.enabled and i.type == "VALUE"))
        tree.links.new(next(o for o in mix.outputs if o.enabled), shader.inputs["Base Color"])
        for name in ("Specular IOR Level", "Subsurface Weight"):    # Skin that shines through the hair looks like a bald spot.
            less = tree.nodes.new("ShaderNodeMapRange")
            less.inputs["To Min"].default_value, less.inputs["To Max"].default_value = shader.inputs[name].default_value, 0
            tree.links.new(mask.outputs["Fac"], less.inputs["Value"])
            tree.links.new(less.outputs[0], shader.inputs[name])

    def _apply(self, frame, tr, only=None):
        super()._apply(frame, tr, only)
        if frame is not None and self.strands and "swing_input" in self.strands:
            place, turn = tr["head"]
            self.swings[frame] = turn, place+turn @ V((0, 0, .10*self.details["height"]/1.7))

    def finish(self):
        if self.strands and self.swings:
            frames = sorted(self.swings)
            runs = np.split(frames, np.flatnonzero(np.diff(frames) > 1)+1)
            for run in runs:
                strands.swing(self.strands, run.tolist(), *([self.swings[f][k] for f in run.tolist()] for k in (0, 1)), self.scene.render.fps, self.long, self.wind)
        soft = [ob for ob in self.wears.values() if ob.get("fabric")]
        if soft and self.wind:
            fabric.blow(soft, self.wind, self.scene)
        super().finish()
        for fc in self._curves() if soft else ():               # Cloth settles while the person already moves on at the same speed.
            if fc.data_path == f'pose.bones["{self.root}"].location':
                fc.extrapolation = "LINEAR"
        return self

    def _loose(self, hair, weights, color, size, grain, seed=4):
        """Single strands that lie over the hair and stray from it, so that it catches light and its outline is not a hard edge."""
        mesh, chance = hair.data, np.random.default_rng(seed)
        mesh.calc_loop_triangles()
        points = np.array([v.co for v in mesh.vertices])
        corners, loops = (np.array([getattr(t, k)[:] for t in mesh.loop_triangles]) for k in ("vertices", "loops"))
        uv = np.empty(2*len(mesh.loops), np.float32)
        mesh.uv_layers.active.uv.foreach_get("vector", uv)
        uv = uv.reshape(-1, 2)[loops]
        p = points[corners]
        a, b, s, t = p[:, 1]-p[:, 0], p[:, 2]-p[:, 0], uv[:, 1]-uv[:, 0], uv[:, 2]-uv[:, 0]
        turn = s[:, 0]*t[:, 1]-s[:, 1]*t[:, 0]
        curly, axis = .75 < grain < 1.35, 0 if grain >= .75 else 1
        along = b*s[:, axis:axis+1]-a*t[:, axis:axis+1]
        along *= np.where(along[:, 2] > 0, -1, 1)[:, None]
        along /= np.maximum(np.linalg.norm(along, axis=1, keepdims=True), 1e-12)
        area = np.linalg.norm(np.cross(a, b), axis=1)/2*(np.abs(turn) > 1e-9)
        tree, middle = BVHTree.FromPolygons(points.tolist(), corners.tolist()), np.array([0, points[:, 1].mean(), np.quantile(points[:, 2], .7)])
        steps, rings, ties, shades = 7 if curly else 10, [], [], []
        for k in chance.choice(len(area), int(min(9000 if curly else 4200, 60000*area.sum()/size**2)), p=area/area.sum()):
            u, v = sorted(chance.random(2))
            spot = p[k].T @ (u, v-u, 1-v)
            out = (spot-middle)/np.linalg.norm(spot-middle)
            if tree.ray_cast(V(spot+out*.004*size), V(out))[0] is not None and chance.random() < .9:
                continue                                # Only the outer layer shows.
            step = size*(chance.uniform(.006, .014) if curly else chance.uniform(.018, .065))/steps
            stray, side = size*(.0025*chance.random() if curly else min(.0010*chance.standard_gamma(1.3), .009)), chance.normal()*.5
            way, line, near = along[k], [], k
            for i in range(steps):
                hit = tree.find_nearest(V(spot))
                if hit[3] < 1.5*step+.002*size:         # It follows the hair, and hangs on past the end of it.
                    near, spot = hit[2], np.array(hit[0])
                    own = along[near] if along[near] @ way > 0 else -along[near]
                    way = .5*way+.5*own
                else:
                    way = .8*way+np.array([0, 0, -.2])
                if curly:
                    way = way+np.cross(out, way)*1.1*(1 if side > 0 else -1)+out*.5
                way /= np.linalg.norm(way)
                out = (spot-middle)/np.linalg.norm(spot-middle)
                w = i/(steps-1)
                line.append(spot+out*(.0007*size+stray*w**1.4)+np.cross(way, out)*side*stray*np.sin(2.6*w))
                ties.append(corners[near])
                spot = spot+way*step
            line = np.array(line)
            ahead = np.gradient(line, axis=0)
            ahead /= np.maximum(np.linalg.norm(ahead, axis=1, keepdims=True), 1e-9)
            x = np.cross(ahead, out)
            x /= np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)
            y, thick = np.cross(ahead, x), (size*.00006*(1-.75*np.linspace(0, 1, steps)**2))[:, None]
            rings.append(np.stack([line+thick*(np.cos(q)*x+np.sin(q)*y) for q in (0, 2.094, 4.189)], 1))
            shades.append(chance.uniform(.7, 1.7))
        if not rings:
            return
        n = len(rings)
        i, j = np.meshgrid(np.arange(steps-1), np.arange(3), indexing="ij")
        one = np.stack([i*3+j, i*3+(j+1) % 3, i*3+3+(j+1) % 3, i*3+3+j], -1).reshape(-1, 4)
        faces = (np.arange(n)[:, None, None]*3*steps+one).reshape(-1, 4)
        data = bpy.data.meshes.new("Loose hair")
        data.from_pydata(np.array(rings).reshape(-1, 3).tolist(), [], faces.tolist())
        data.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
        tint = np.ones((n*3*steps, 4), np.float32)
        tint[:, :3] = np.repeat(np.clip(np.array(shades)[:, None]*np.maximum(color, .004), 0, 1), 3*steps, 0)
        data.color_attributes.new("Shade", "FLOAT_COLOR", "POINT").data.foreach_set("color", tint.ravel())
        mat = bpy.data.materials.new("Loose hair")
        if not mat.node_tree:
            mat.use_nodes = True
        shader, shade = next(m for m in mat.node_tree.nodes if m.type == "BSDF_PRINCIPLED"), mat.node_tree.nodes.new("ShaderNodeAttribute")
        shade.attribute_name = "Shade"
        mat.node_tree.links.new(shade.outputs["Color"], shader.inputs["Base Color"])
        shader.inputs["Roughness"].default_value = .8 if curly else .38
        data.materials.append(mat)
        ob = bpy.data.objects.new("Loose hair", data)
        self.scene.collection.objects.link(ob)
        ob["soft"], self.strands = True, ob
        self.weigh(ob, np.repeat(weights[np.array(ties)].mean(1), 3, 0))

    def _push(self, skirts, world, faces, order, size):
        """Let the legs push a skirt out of their way. They are hidden copies, because skin under clothes is left out."""
        own = [n for n, name in enumerate(order) if name.startswith("leg")]
        leg = self.shares[:, own].sum(1) > .5
        faces = [[a for a, _ in f] for f in faces]
        faces = [f for f in faces if all(leg[a] for a in f)]
        used = np.unique([a for f in faces for a in f])
        number = np.full(len(world), -1)
        number[used] = np.arange(len(used))
        world = world.copy()
        for boot in (ob for k, ob in self.wears.items() if "boots" in k):       # The legs are as thick as what they wear.
            tree = BVHTree.FromPolygons([v.co for v in boot.data.vertices], [p.vertices for p in boot.data.polygons])
            normals = np.zeros_like(world)
            for f in faces:
                normals[f] += np.cross(world[f[2]]-world[f[0]], world[f[-1]]-world[f[1]])
            for i in used:
                p, n, gone = V(world[i]), V(normals[i]).normalized(), 0.
                while (hit := tree.ray_cast(p+n*(gone+1e-4), n, .06*size-gone))[0] is not None:
                    gone += hit[3]+1e-4
                world[i] = p+n*(gone+.012*size if gone else 0)
        legs = self._mesh("Legs", world[used], [], [[(number[a], 0) for a in f] for f in faces], None)
        self.weigh(legs, self.shares[used])
        legs.hide_render = legs.hide_viewport = True
        for ob, hangs in skirts:
            group = ob.vertex_groups.new(name="Skirt")
            for i in np.flatnonzero(hangs > .01):
                group.add([int(i)], min(1., 3*float(hangs[i])), "REPLACE")
            m = ob.modifiers.new("Outside the legs", "SHRINKWRAP")
            m.target, m.wrap_method, m.wrap_mode, m.offset, m.vertex_group = legs, "NEAREST_SURFACEPOINT", "OUTSIDE", .008*size, group.name

    def _skeleton(self, world, joint, size):
        plan = rigs.Plan()
        plan.bone("pelvis", None, joint("pelvis"), joint("spine-4")).bone("spine", "pelvis", joint("spine-4"), joint("spine-2"))
        plan.bone("chest", "spine", joint("spine-2"), joint("neck")).bone("neck", "chest", joint("neck"), joint("head"))
        plan.bone("head", "neck", joint("head"), joint("head-2"))
        for k, side in (("l", ".L"), ("r", ".R")):
            s = 1 if k == "l" else -1
            hip, knee, ankle = (joint(f"{k}-{n}") for n in ("upper-leg", "knee", "ankle"))
            knuckles, ends = (sum((joint(f"{k}-toe-{i}-{n}") for i in range(1, 6)), V())/5 for n in (1, 3))
            foot = world[:BODY]
            foot = foot[(foot[:, 0]*s > 0) & (foot[:, 2] < ankle.z*1.1)]
            tip, heel = foot[:, 1].min(), foot[:, 1].max()
            ball = V((knuckles.x, knuckles.y, .3*ankle.z))
            plan.leg("leg"+side, "pelvis", hip, knee+V((0, -.010*size, 0)), ankle, ball, bend=(0, -1, 0),
                     tip=V((ends.x, tip, ball.z*.7)), heel=V((ankle.x, heel, 0)))
            plan.limbs["leg"+side]["home"] = V((s*min(abs(ankle.x), 1.1*abs(hip.x)+.008*size), ankle.y, 0))
            plan.bone("shoulder"+side, "chest", joint(f"{k}-clavicle"), joint(f"{k}-shoulder"))
            knuckles = sum((joint(f"{k}-finger-{i}-1") for i in range(2, 6)), V())/4
            plan.arm("arm"+side, "shoulder"+side, joint(f"{k}-shoulder"), joint(f"{k}-elbow"), joint(f"{k}-hand"), knuckles, bend=(0, 1, 0), human=True)
            eye = joint(f"{k}-eye")
            plan.bone("eye"+side, "head", eye, eye+V((0, -.02*size, 0)))
        return plan

    def _mesh(self, name, points, uv, faces, mat):
        data = bpy.data.meshes.new(name)
        data.from_pydata(points.tolist(), [], [[a for a, _ in f] for f in faces])
        if len(uv):
            data.uv_layers.new(name="UV").data.foreach_set("uv", np.array([uv[b] for f in faces for _, b in f]).ravel())
        data.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
        if mat:
            data.materials.append(mat)
        data.update()
        ob = bpy.data.objects.new(name, data)
        self_scene = bpy.context.scene
        self_scene.collection.objects.link(ob)
        return ob

    # Face

    def _face(self, home, meshes, shape):
        """Give the face, brows, lashes and mouth the same expression sliders. The body's sliders drive the others."""
        race = people.RACES[self.details["looks"]]
        self.sliders, self.used = {}, set()
        for unit in people.UNITS:
            at, moves = _target(home, f"expression/units/{race}/{unit}")
            full = np.zeros(shape)
            np.add.at(full, at, moves)
            for ob, carry in meshes:
                own = carry(full)
                own = np.column_stack((own[:, 0], -own[:, 2], own[:, 1]))*self.scale
                if ob is not self.body and np.abs(own).max() < 2e-5*self.details["height"]:
                    continue
                if not ob.data.shape_keys:
                    ob.shape_key_add(name="Basis")
                key = ob.shape_key_add(name=unit, from_mix=False)
                flat = np.empty(len(own)*3)
                ob.data.shape_keys.key_blocks["Basis"].data.foreach_get("co", flat)
                key.data.foreach_set("co", flat+own.ravel())
                key.slider_max, key.value = 1.5, 0
                if ob is self.body:
                    self.sliders[unit] = key
                else:
                    driver = key.driver_add("value").driver
                    driver.type = "AVERAGE"
                    source = driver.variables.new().targets[0]
                    source.id_type, source.id, source.data_path = "KEY", self.body.data.shape_keys, f'key_blocks["{unit}"].value'
        self.lids = {s: self._lift(s) for s in ("left", "right")}

    def _lift(self, side):
        """How far the upper lid must open at rest to leave the pupil free. Age and face shape can pull it down."""
        size, at = self.details["height"]/1.7, self.joints["eye.L" if side == "left" else "eye.R"][1]
        flat, more = (np.empty(len(self.body.data.vertices)*3) for _ in range(2))
        keys = self.body.data.shape_keys.key_blocks
        keys["Basis"].data.foreach_get("co", flat)
        keys[f"eye-{side}-opened-up"].data.foreach_get("co", more)
        flat, more = flat.reshape(-1, 3), more.reshape(-1, 3)
        near = np.linalg.norm(flat-np.array(at), axis=1) < .05*size
        faces = [f for p in self.body.data.polygons if near[(f := tuple(p.vertices))[0]]]
        for amount in np.arange(0, 1, .1):
            lids = BVHTree.FromPolygons((flat+(more-flat)*amount).tolist(), faces)
            hit = lids.ray_cast(at+V((0, -.1, .0032))*size, V((0, 1, 0)))[0]
            if hit is None or hit.y > at.y-.008*size:
                break
        return float(amount)

    def _amounts(self, face):
        """Expression names and single face shapes, mixed into one amount for each slider."""
        out = {}
        for name, amount in face.items():
            if not 0 <= amount <= 1.5:
                raise ValueError(f"Use 0 to 1.5 for {name}")
            for unit, part in {**MOODS, **SOUNDS}.get(name, {name: 1.}).items():
                first, _, rest = unit.partition("-")
                both = [u for u in (unit, f"{first}-left-{rest}", f"{first}-right-{rest}") if u in self.sliders]
                if not both:
                    raise ValueError(f"No expression called {name}. Use {', '.join((*MOODS, *SOUNDS))}, or a single shape: "
                                     + ", ".join(dict.fromkeys(re.sub("-(left|right)-", "-", u) for u in self.sliders)))
                for u in both:
                    out[u] = out.get(u, 0.)+part*amount
        return out

    def pose(self, frame, look=None, attention=.7, face=None, blink=0., turn=None, aim=None, **rest):
        """rigs.Rig.pose() for a person with a face.

        look        a world point for the eyes. The head follows as far as attention says, from 0 to 1.
        aim         a world point for the head where it differs from the eyes, such as a head that has not caught up yet
        face        {expression: amount}, for example {"sad": .8, "mouth-open": .2}
        blink       0 open to 1 closed"""
        turn, amounts = dict(turn or {}), self._amounts(face or {})
        tr = super().pose(None if look is not None else frame, turn=turn, **rest)
        if look is not None:
            look = V(look)
            self._gaze(tr, turn, look if aim is None else V(aim), attention)
            tr = super().pose(None, turn=turn, **rest)
            downs = []
            for eye in ("eye.L", "eye.R"):
                nod, side = self._toward(tr, "head", look, self.joints[eye][1])
                nod, side = max(-24., min(30., nod)), max(-36., min(36., side))
                turn[eye] = (nod, 0, side)
                downs.append(nod)
            tr = super().pose(frame, turn=turn, **rest)
            down = sum(downs)/2                         # The lids travel with the eyes.
            for u, amount in ((("closure", .5*down/30) if down > 0 else ("opened-up", .45*-down/24)),):
                for s in ("left", "right"):
                    amounts[f"eye-{s}-{u}"] = amounts.get(f"eye-{s}-{u}", 0)+amount
        for s in ("left", "right"):
            amounts[f"eye-{s}-opened-up"] = amounts.get(f"eye-{s}-opened-up", 0)+self.lids[s]
            key = f"eye-{s}-closure"
            amounts[key] = min(1., max(amounts.get(key, 0), blink, amounts.get(key, 0)*(1-blink)+blink))
            if blink:
                for other in ("opened-up", "slit"):
                    amounts[f"eye-{s}-{other}"] = amounts.get(f"eye-{s}-{other}", 0)*(1-blink)
        self.used |= {u for u, v in amounts.items() if v > 1e-4}
        for unit in sorted(self.used):
            self.sliders[unit].value = min(1.5, amounts.get(unit, 0.))
            if frame is not None:
                self.sliders[unit].keyframe_insert("value", frame=frame)
        return tr

    def _plain(self, pose):
        plain, look = super()._plain(pose), pose.get("look")
        if look is not None:
            look = V(look if pose.get("aim") is None else pose["aim"])
            self._gaze(self.pose_only(plain), turn := dict(plain.get("turn") or {}), look, pose.get("attention", .7))
            plain["turn"] = turn
        return plain

    def _gaze(self, tr, turn, look, attention):
        """Turn the neck and the head toward a point. Eyes alone cover a small glance."""
        nod, side = self._toward(tr, "head", look, (self.joints["eye.L"][1]+self.joints["eye.R"][1])/2)
        for angle, axis, most in ((nod, 0, 40), (side, 2, 75)):
            share = max(-most, min(most, (1 if angle > 0 else -1)*max(0., abs(angle)-7)*.85*attention))
            for bone, part in (("neck", .4), ("head", .6)):
                has = list(turn.get(bone, (0, 0, 0)))
                has[axis] += part*share
                turn[bone] = tuple(has)

    def _toward(self, tr, bone, point, start):
        """Degrees down and sideways from where a bone faces to a point."""
        at, turned = tr[bone]
        way = turned.transposed() @ (point-(at+turned @ (start-self.joints[bone][1])))
        return degrees(-asin(max(-1., min(1., way.normalized().z)))), degrees(atan2(way.x, -way.y))

    def voice(self, path, start=0.):
        """Read the lip movements of a clean voice recording. Returns a function that gives face settings for a moment in seconds.

            talk = who.voice("sound/line.wav", start=1.2)
            who.pose(f, **who.alive(t, face={"happy": .3, **talk(t)}))"""
        file = Path(path).resolve(strict=True)
        raw = subprocess.run([*media.command(), "-i", str(file), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
                             stdout=subprocess.PIPE, check=True).stdout
        sound = np.frombuffer(raw, "<i2")/32768
        if len(sound) < 800:
            raise ValueError(f"{file.name} holds no sound")
        parts = np.lib.stride_tricks.sliding_window_view(np.pad(sound, 200), 400)[::160]*np.hanning(400)
        power = np.abs(np.fft.rfft(parts))[:, 3:120]    # 120 to 4800 Hz
        loud = np.sqrt((power**2).mean(1))
        loud = np.clip(loud/max(1e-6, np.percentile(loud, 95))-.06, 0, 1)**.6
        pitch = np.arange(3, 120)*40.
        bright = np.clip(((power*pitch).sum(1)/np.maximum(power.sum(1), 1e-9)-700)/1300, 0, 1)
        soft = np.hanning(9)/np.hanning(9).sum()        # Lips need about a tenth of a second.
        loud, bright = np.convolve(loud, soft, "same"), np.convolve(bright, soft, "same")

        def talk(seconds):
            i = (seconds-start+.03)*100
            if not 0 <= i < len(loud)-1:
                return {}
            a, b = (np.interp(i, (int(i), int(i)+1), row[int(i):int(i)+2]) for row in (loud, bright))
            return {"mouth-open": round(.5*a, 4), "mouth-retraction": round(.4*a*b, 4), "mouth-pursing": round(.5*a*(1-b), 4)}
        return talk

    def alive(self, seconds, **pose):
        """Breathing and small shifts of weight, and for people also blinks and tiny eye movements."""
        out = super().alive(seconds, **pose)
        now, every = seconds+20*self._vary("time"), 3.6
        n = floor(now/every)
        since = now-(n+.5+.42*self._vary(f"blink {n}"))*every
        out["blink"] = max(pose.get("blink", 0.), rigs.ease(since/.07)*(1-rigs.ease((since-.10)/.17)) if since > 0 else 0.)
        if pose.get("look") is not None:
            step = floor(now/.9)
            look = V(pose["look"])
            far = max(.3, (look-V(pose.get("at", (0, 0, 0)))-self.joints["head"][1]).length)
            out["look"] = look+V([self._vary(f"{axis} {step}") for axis in "xyz"])*.010*far
        return out


    def feel(self, seconds, cues, **pose):
        """Settings for pose() with a face that lives through several feelings. Use it in place of alive().

        cues    [(second, {expression: amount}, look), ...] in order. Look is a world point and can be left out to keep the last one.
                Each cue starts at its second. The eyes jump first, then lids, brows and mouth follow one after the other, the head turns
                last, and everything settles after going a little too far. Strong feelings show in the breath and the parted lips.
        face, look and turn in pose are added, so talking works at the same time."""
        if not cues or any(b[0] < a[0] for a, b in zip(cues, cues[1:])):
            raise ValueError("Give feel() cues in order of time, such as [(0, {'afraid': .3}, (0, -4, 1.5)), (1.5, {'sad': .7})]")
        whole = [self._amounts(cue[1] or {}) for cue in cues]
        face, stirred, heat = {}, 0., [min(1., sum(v for k, v in (cue[1] or {}).items() if k in MOODS and k != "happy")) for cue in cues]

        def move(since, takes):
            """0 to 1, a little beyond, and back to 1."""
            x = since/takes
            return rigs.ease(x)+(.07*sin(pi*(x-1)/1.4) if 1 < x < 2.4 else 0.)
        for unit in sorted({u for some in whole for u in some}):
            part = unit.split("-")[0]
            late, takes = {"eye": (.05, .16), "eyebrows": (.10, .26), "nose": (.16, .32)}.get(part, (.18, .42))
            own = self._vary(unit)
            value = whole[0].get(unit, 0.)
            for (start, *_), some in list(zip(cues, whole))[1:]:
                value += (some.get(unit, 0.)-value)*move(seconds-start-late*(1+.35*own), takes*(1+.2*own))
            if value > 1e-3:                            # No face is the same on both sides, and none holds still.
                face[unit] = max(0., value*(1+.10*own)*(1+.05*sin(2*pi*(seconds/(2.3+.5*own)+own))))
        eyes = head = None
        blink = 0.
        for k, cue in enumerate(cues):
            if k:
                stirred += (heat[k]-stirred)*rigs.ease((seconds-cue[0])/.8)
            else:
                stirred = heat[0]
            if len(cue) > 2 and cue[2] is not None:
                point = V(cue[2])
                if eyes is None:
                    eyes = head = point
                    continue
                since, start = seconds-cue[0], self.joints["head"][1]+V(pose.get("at", (0, 0, 0)))
                far = degrees((eyes-start).angle(point-start, 0))
                if far > 18 and since > 0:              # People blink when their eyes travel far.
                    blink = max(blink, rigs.ease(since/.06)*(1-rigs.ease((since-.08)/.14)))
                eyes = eyes.lerp(point, rigs.ease(since/(.05+.0012*far)))
                head = head.lerp(point, move(since-.09, .35+.005*far))
        calm, quick = (sin(2*pi*(seconds/period+self._vary("breath"))) for period in (3.4, 1.8))
        breath = calm+(quick-calm)*stirred
        if stirred > .15:
            face["mouth-open"] = face.get("mouth-open", 0.)+stirred*(.05+.03*breath)
            for side in ("left", "right"):
                face[f"nose-{side}-dilatation"] = face.get(f"nose-{side}-dilatation", 0.)+.35*stirred*max(0., breath)
        for name, amount in self._amounts(pose.pop("face", None) or {}).items():
            face[name] = face.get(name, 0.)+amount
        turn = dict(pose.pop("turn", None) or {})
        for bone, nod in (("chest", -1.6), ("neck", .8), ("head", .5)):
            a, b, c = turn.get(bone, (0, 0, 0))
            turn[bone] = a+nod*stirred*breath, b, c
        if eyes is not None:
            pose = {"look": eyes, "aim": head, **pose}
        pose["blink"] = max(blink, pose.get("blink", 0.))
        return self.alive(seconds, face={k: min(1.5, v) for k, v in face.items()}, turn=turn, **pose)


def _layers(world, faces, groups, fits, placed, meshes, size, trunk):
    """Tuck each layer of clothing under the next one and leave out what nobody can see. Returns the faces of the skin that remain."""
    normals = np.zeros_like(world)
    for f in faces:
        i = [a for a, _ in f]
        normals[i] += np.cross(world[i[2]]-world[i[0]], world[i[-1]]-world[i[1]])
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    start, reach = .006*size, .13*size

    def under(base, way, tree, start=start):
        """How far out the garment is, seen from each point of the skin. Infinite where it is bare."""
        out = np.full(len(base), np.inf)
        deep = np.broadcast_to(start, len(base))        # Cloth can lie inside the body too, so look from below the skin.
        for i, (b, n) in enumerate(zip(base-way*deep[:, None], way)):
            b, n, gone = V(b), V(n), 0.
            for _ in range(5):                          # Pass linings, which face inward.
                hit = tree.ray_cast(b+n*gone, n, reach+deep[i]-gone)
                if hit[0] is None:
                    break
                gone += hit[3]+1e-5
                if hit[1].dot(n) > 0:
                    out[i] = gone-deep[i]
                    break
        return out

    def shrunk(covered, polys):
        """Take one row off the edge of an area."""
        inside = covered.copy()
        for f in polys:
            if not all(covered[a] for a, _ in f):
                inside[[a for a, _ in f]] = False
        return inside

    def buried(covered, spots, polys):
        """Faces far enough inside the covered area to stay out of sight when a hem rides up."""
        edge = KDTree(int((~covered).sum()) or 1)
        for i in np.flatnonzero(~covered).tolist():
            edge.insert(V(spots[i]), i)
        edge.balance()
        deep = shrunk(shrunk(covered, polys), polys)
        for i in np.flatnonzero(deep).tolist():
            if (edge.find(V(spots[i]))[2] or 1e9) < .05*size:
                deep[i] = False
        return [all(deep[a] for a, _ in f) for f in polys]

    rows = [k for k, (part, _) in enumerate(fits) if part["kind"] in (*people.CLOTHES, "hair") and part["kind"] != "glasses"]
    whole = {k: [[a for a, _ in f] for f in meshes[k][1]] for k in rows}
    trees = {k: BVHTree.FromPolygons(placed[k].tolist(), whole[k]) for k in rows}
    rims = {}
    for k in rows:                                      # The edges of openings. Coarse clothes have faces as large as a hand.
        sides = Counter(tuple(sorted((f[i][0], f[i-1][0]))) for f in meshes[k][1] for i in range(len(f)))
        rims[k] = np.array([side for side, times in sides.items() if times == 1], int).reshape(-1, 2)
    def on_edge(k, spot):
        """How far a spot is from the nearest opening."""
        if not len(rims[k]):
            return 1e9
        a, b = placed[k][rims[k][:, 0]], placed[k][rims[k][:, 1]]
        t = np.clip(((np.array(spot)-a)*(b-a)).sum(1)/np.maximum(((b-a)**2).sum(1), 1e-12), 0, 1)
        return np.linalg.norm(a+t[:, None]*(b-a)-np.array(spot), axis=1).min()

    solid = {k for k in rows if fits[k][0]["kind"] != "hair" and "transparent True" not in (fits[k][1].material.read_text(encoding="utf-8", errors="replace")
                                                                                           if fits[k][1].material else "")}
    base, way, out = {}, {}, {}
    for k in rows:
        fit = fits[k][1]
        base[k], way[k] = fit.carry(world), fit.carry(normals)
        way[k] /= np.maximum(np.linalg.norm(way[k], axis=1, keepdims=True), 1e-9)
        out[k] = ((placed[k]-base[k])*way[k]).sum(1)
    # People wear trousers over shoes but tucked into boots, skirts over boots, and tops over trousers unless they are tucked in.
    order = {"hair": 0, "shoes": 1, "top": 5, "bottom": 3, "full": 3, "gloves": 6, "hat": 7}
    worn = {k: order[part["kind"]] for k, (part, _) in enumerate(fits) if k in rows}
    knee = world[groups_points(faces, groups, "joint-l-knee")][:, 2].mean()
    for k in rows:
        name = fits[k][0]["id"]
        if "tucked" in name:
            worn[k] = 2
        elif "boots" in name and np.ptp(placed[k][:, 2]) > .5*knee:
            worn[k] = 4
        elif any(word in name for word in ("skirt", "dress", "gown", "robe")):
            worn[k] = 4.5
    for n, a in enumerate(rows):
        for b in rows[n+1:]:
            kinds = fits[a][0]["kind"], fits[b][0]["kind"]
            if "hair" in kinds and "hat" not in kinds:
                continue
            for inner, outer in ((a, b), (b, a)):
                if worn[inner] < worn[outer]:
                    break
            away = under(base[inner], way[inner], trees[outer], .018*size)
            both = np.isfinite(away)
            if worn[a] == worn[b]:                      # Two of a kind. The one that sits further out covers the other.
                if both.any() and np.median(out[inner][both]-away[both]) > 0:
                    inner, outer = outer, inner
                    away = under(base[inner], way[inner], trees[outer], .018*size)
                    both = np.isfinite(away)
            if both.sum() < 12:
                continue
            low = np.minimum(out[inner], np.where(both, .7*away-.001*size, np.inf))
            pairs = np.array(sorted({tuple(sorted((f[i][0], f[i-1][0]))) for f in meshes[inner][1] for i in range(len(f))}))
            i, j = np.vstack((pairs, pairs[:, ::-1])).T
            slope = (1.5 if fits[inner][0]["kind"] == "shoes" else .35)*np.linalg.norm(placed[inner][i]-placed[inner][j], axis=1)
            if worn[outer] == 4:                        # Coarse cloth has to dive in before the edge of a boot.
                np.minimum.at(low, i, np.where(both[j], low[j], np.inf))
            for _ in range(20):                         # Past the hem of the outer layer, come back out gently.
                np.minimum.at(low, i, low[j]+slope)
            placed[inner] += way[inner]*(low-out[inner])[:, None]
            out[inner] = low
            if "hat" in kinds:                          # Thick hair may stand far off the scalp below it.
                middle = V(base[inner].mean(0))
                for n, p in enumerate(placed[inner]):
                    line = V(p)-middle
                    hit = trees[outer].ray_cast(middle, line)
                    if hit[0] is not None and hit[3] < line.length+.004*size:
                        placed[inner][n] = middle+line.normalized()*max(.5*hit[3], hit[3]-.006*size)
            trees[inner] = BVHTree.FromPolygons(placed[inner].tolist(), whole[inner])
            if outer in solid and fits[inner][0]["kind"] != "shoes":     # One can look into a trouser leg.
                gone = buried(both, placed[inner], meshes[inner][1])
                meshes[inner] = meshes[inner][0], [f for f, hide in zip(meshes[inner][1], gone) if not hide]
    hidden, covered = np.zeros(len(world), bool), np.zeros(len(world), bool)
    skin = [faces[k] for k in groups["body"]]
    for k in rows:
        if fits[k][0]["kind"] == "hair":
            continue
        # The skin stays well below thick clothes, so that it does not come through when the person moves.
        big = fits[k][0]["kind"] in ("top", "bottom", "full")
        away = under(world[:BODY], normals[:BODY], trees[k], np.where(trunk, .032, .014)*size if big else start)
        for i in np.flatnonzero(~np.isfinite(away)):    # Folds of the skin face all ways. Look for cloth close by.
            at, way_out, _, gap = trees[k].find_nearest(V(world[i]), .02*size)
            if at is not None and (at-V(world[i])).dot(way_out) > 0 and on_edge(k, at) > .012*size:
                away[i] = gap
        both = np.zeros(len(world), bool)
        both[:BODY] = np.isfinite(away)
        if k in solid:
            hidden[fits[k][1].hidden] = True
            covered |= both
        down = np.minimum(0, away-(.0035 if big else .0015)*size)
        world[:BODY] += normals[:BODY]*np.where(both[:BODY], down, 0)[:, None]
    # Skin stays along the outer edge of what is worn, but not where a sweater hangs over the trousers.
    covered = shrunk(shrunk(covered, skin), skin)
    return [f for f in skin if not all(hidden[a] for a, _ in f) and not all(covered[a] for a, _ in f)]


def groups_points(faces, groups, name):
    return sorted({a for k in groups[name] for a, _ in faces[k]})


def _ours(bone):
    for pattern, name in BONES:
        found = re.fullmatch(pattern, bone)
        if found:
            return found.expand(name)
    digit = re.fullmatch(r"finger\d-\d(\..)", bone)
    return f"arm{digit[1]} hand" if digit else "head"   # Everything else is a part of the face.


def draw(film, name, out):
    """One picture with the whole person from three sides, their face, and their expressions."""
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    scene = bpy.context.scene
    who = Person(scene, name, Path(film)/people.FOLDER)
    size, eyes = who.details["height"], (who.joints["eye.L"][1]+who.joints["eye.R"][1])/2
    parts = [who.body, *(ob for ob in scene.objects if ob.type in ("MESH", "CURVES") and ob is not who.body)]
    for ob in (who.body, *who.wears.values()):
        ob.modifiers["Smooth"].levels = 1

    def keep(data, at, scale, turn):
        still = bpy.data.objects.new("Copy", data)
        still.matrix_world = Matrix.Translation(at) @ Matrix.Rotation(radians(turn), 4, "Z") @ Matrix.Scale(scale, 4)
        scene.collection.objects.link(still)

    def copy(at, scale, turn=0., above=None):
        """A still copy, so that one render shows every pose."""
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        for ob in parts:
            if ob.type == "CURVES":
                data, now = ob.data.copy(), ob.evaluated_get(graph).data
                spots = np.empty(3*len(now.points), np.float32)
                now.position_data.foreach_get("vector", spots)
                data.position_data.foreach_set("vector", spots)
                keep(data, at, scale, turn)
                continue
            data = bpy.data.meshes.new_from_object(ob.evaluated_get(graph), depsgraph=graph)
            if above is not None:
                mesh = bmesh.new()
                mesh.from_mesh(data)
                bmesh.ops.bisect_plane(mesh, geom=[*mesh.verts, *mesh.edges, *mesh.faces], plane_co=(0, 0, above), plane_no=(0, 0, 1), clear_inner=True)
                mesh.to_mesh(data)
                mesh.free()
            keep(data, at, scale, turn)

    # The bodies stand in the upper half, 1 high. The heads fill the lower half.
    wide, moods = 3.4, [{m: 1.} for m in MOODS]
    who.pose(1, look=(0, -9, eyes.z), attention=.3)
    for k, turn in enumerate((0, 60, 180)):
        copy(V((-1.4+.52*k, 0, 0)), 1/size, turn)
    copy(V((.95, 0, .58-eyes.z*3.6/size)), 3.6/size, 12, eyes.z-.155*size)
    zoom = 2.8/size
    for k, face in enumerate(moods):
        who.pose(1, look=(0, -9, eyes.z), attention=.3, face=face)
        copy(V((wide*((k % 4+.5)/4-.5), 0, -.32-.62*(k//4)-eyes.z*zoom)), zoom, 12, eyes.z-.11*size)
    for ob in parts:
        ob.hide_render = True
    down = .62*((len(moods)+3)//4)
    for spot, power, reach in (((-3, -5, 3.5), 330, 2), ((4, -4, .5), 90, 4), ((2, 4, 3), 260, 2)):
        light = bpy.data.objects.new("Light", bpy.data.lights.new("Light", "AREA"))
        light.data.energy, light.data.size, light.location = power, reach, spot
        light.rotation_euler = (V((0, 0, 0))-light.location).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(light)
    world = scene.world or bpy.data.worlds.new("World")
    scene.world, world.color = world, (.16, .17, .19)
    if world.node_tree:
        for node in world.node_tree.nodes:
            if node.type == "BACKGROUND":
                node.inputs[0].default_value = (.16, .17, .19, 1)
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.type, cam.data.ortho_scale = "ORTHO", wide
    high = 1.12+down
    cam.location, cam.rotation_euler = (0, -8, 1.06-high/2), (radians(90), 0, 0)
    scene.collection.objects.link(cam)
    scene.camera, render = cam, scene.render
    render.engine, scene.eevee.taa_render_samples = "BLENDER_EEVEE", 12
    render.resolution_x, render.resolution_y, render.resolution_percentage = 1600, round(1600*high/wide), 100
    render.image_settings.file_format, render.filepath = "JPEG", str(out)
    scene.view_settings.view_transform = "AgX"
    looks.engine_for_hair(scene, 20)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    draw(*sys.argv[sys.argv.index("--")+1:][:3])
