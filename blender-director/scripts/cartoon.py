"""A whole cartoon character in one call: body, hands, feet, head, ears, tail, face, bones and fur. Runs inside Blender.

    hare = cartoon.character(scene, "Hare", "rabbit", height=1.3, coat=(.45, .42, .38), belly=1.1)
    for f in range(1, frames+1):
        hare.pose(f, **hare.walk((-2, 0, 0), (0, 0, 0), min(1, f/60)), look=camera_spot, face={"happy": .6})
    hare.finish()

A start, not a finished design. Change its build, colors and head until the silhouette is its own, or take the parts from anatomy.py one by one."""
from __future__ import annotations

from math import cos, pi, sin

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector as V

import anatomy
import faces
import fur as hair
import rigs

# Shares of the height from the ground to the top of the skull, without the ears.
# head: height of the skull, legs: up to the hips, arms: shoulder to fingertips, broad: from the middle to a shoulder, limbs: how thick, back: height of the
# back on four legs, long: length against that height, tail: length, radii from root to tip, and "up", "back" or "hang".
BODIES = {
    "cat": dict(legs=4, head=.33, leg=.27, arms=.33, broad=.100, belly=.25, limbs=1., foot=.14, fingers=3, toes=4, back=.66, long=1.30, tail=(.60, (.030, .032, .028, .018), "up")),
    "fox": dict(legs=4, head=.31, leg=.30, arms=.33, broad=.100, belly=.10, limbs=.9, foot=.14, fingers=3, toes=4, back=.66, long=1.35, tail=(.62, (.026, .060, .085, .070, .012), "back")),
    "dog": dict(legs=4, head=.31, leg=.29, arms=.34, broad=.110, belly=.20, limbs=1.1, foot=.14, fingers=3, toes=4, back=.68, long=1.20, tail=(.36, (.032, .026, .012), "up")),
    "rabbit": dict(legs=2, head=.28, leg=.23, arms=.37, broad=.145, belly=1.05, limbs=1.55, foot=.22, fingers=3, toes=3, back=.60, long=1.15, tail=(.045, (.05, .055), "back")),
    "squirrel": dict(legs=2, head=.35, leg=.21, arms=.32, broad=.108, belly=.85, limbs=1.2, foot=.18, fingers=3, toes=3, back=.58, long=1.25, tail=(.85, (.028, .070, .100, .105, .060), "up")),
    "mouse": dict(legs=2, head=.37, leg=.21, arms=.31, broad=.105, belly=.90, limbs=1.05, foot=.18, fingers=3, toes=3, back=.52, long=1.40, tail=(.75, (.016, .012, .008, .004), "back")),
    "bear": dict(legs=2, head=.25, leg=.23, arms=.39, broad=.180, belly=1.2, limbs=1.85, foot=.17, fingers=4, toes=4, back=.76, long=1.25, tail=(.035, (.035, .03), "back")),
    "horse": dict(legs=4, head=.23, leg=.36, arms=.38, broad=.110, belly=.15, limbs=1., foot=.13, fingers=2, toes=0, back=.64, long=1.15, tail=(.50, (.022, .045, .050, .015), "hang")),
    "monster": dict(legs=2, head=.36, leg=.21, arms=.42, broad=.175, belly=.85, limbs=1.6, foot=.17, fingers=3, toes=3, back=.70, long=1.10, tail=None)}
# Coat, pale parts, inside of the ears and iris.
COLORS = {"cat": ((.17, .15, .14), (.74, .70, .66), (.50, .26, .23), (.30, .42, .06)),
          "fox": ((.52, .15, .03), (.80, .74, .66), (.09, .045, .035), (.42, .20, .03)), "dog": ((.38, .22, .10), (.72, .60, .45), (.38, .20, .14), (.16, .07, .02)),
          "rabbit": ((.44, .40, .35), (.76, .72, .67), (.56, .30, .26), (.26, .13, .04)), "squirrel": ((.30, .10, .03), (.72, .56, .40), (.42, .18, .11), (.10, .05, .02)),
          "mouse": ((.29, .26, .25), (.58, .52, .49), (.60, .33, .30), (.06, .03, .02)), "bear": ((.17, .085, .04), (.44, .28, .16), (.21, .11, .06), (.12, .05, .02)),
          "horse": ((.24, .11, .05), (.13, .085, .07), (.12, .065, .045), (.10, .05, .02)), "monster": ((.05, .20, .18), (.62, .56, .38), (.32, .13, .16), (.50, .28, .03))}


def coat(name, color, soft=.5):
    """A material with the soft light edge of fine hair, for characters with and without fur."""
    mat = bpy.data.materials.new(name)
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    base = nodes["Principled BSDF"]
    spots, tint = nodes.new("ShaderNodeTexNoise"), nodes.new("ShaderNodeMix")
    place = nodes.new("ShaderNodeAttribute")
    place.attribute_name = "rest_position"
    spots.inputs["Scale"].default_value, spots.inputs["Detail"].default_value = 9., 4.
    tint.data_type = "RGBA"
    tint.inputs[6].default_value, tint.inputs[7].default_value = ((*[c*k for c in color], 1) for k in (.82, 1.12))
    link(place.outputs["Vector"], spots.inputs["Vector"])
    link(spots.outputs[0], tint.inputs[0])
    link(tint.outputs[2], base.inputs["Base Color"])
    mat.diffuse_color = (*color, 1)
    base.inputs["Roughness"].default_value, base.inputs["Specular IOR Level"].default_value = .75, .25
    base.inputs["Sheen Weight"].default_value, base.inputs["Sheen Roughness"].default_value = soft, .45
    base.inputs["Sheen Tint"].default_value = (*[min(1., .35+1.2*c) for c in color], 1)
    return mat


def character(scene, name, kind="rabbit", height=1., *, legs=None, coat=None, pale=None, inner=None, iris=None, build=1., belly=None, fur="short", brows=None,
              head=None, features=None, detail=None, **body):
    """A character that stands at the origin, looks along -Y and is ready for walk(), wave(), perform(), hands(), pose() and face=. Returns a faces.Creature.

    kind      cat, fox, dog, rabbit, squirrel, mouse, bear, horse or monster
    height    in meters from the ground to the top of the skull, without the ears
    legs      2 to stand upright with arms and hands, 4 to go on all fours. None is the usual way of this kind
    coat, pale, inner, iris   colors as (r, g, b): the body, muzzle and belly, inside of the ears, eyes. pale=coat gives one color for all
    build     .7 thin, 1 usual, 1.5 stout. belly: 0 flat to 1.5 round
    fur       "short", "fluffy", a length in meters, or None for a soft surface without hairs, which draws much faster
    brows     a color for eyebrows, or None
    head      the height of the skull as a share of the height. Large heads look young
    features  changes to the head, see anatomy.head(): {"muzzle": .3, "ears": "flop", "brow": .8, "eyes": .15}
    detail    size of the finest shape in meters. None is height/85
    body      any other value of cartoon.BODIES[kind], such as arms=.45, tail=None or fingers=4"""
    if kind not in BODIES:
        raise ValueError(f"kind is one of {', '.join(BODIES)}. People with clothes and hair come from people.py")
    o = {**BODIES[kind], **{k: v for k, v in dict(legs=legs, head=head, belly=belly).items() if v is not None}, **body}
    if unknown := set(o)-set(BODIES[kind]):
        raise ValueError(f"No setting called {', '.join(sorted(unknown))}. Use {', '.join(BODIES[kind])}")
    if o["legs"] not in (2, 4):
        raise ValueError("legs is 2 or 4")
    if not .02 < height < 60:
        raise ValueError("height is in meters")
    usual = COLORS[kind]
    first = globals()["coat"]
    color = coat or usual[0]
    main = first(f"{name} coat", color)
    light = pale or (usual[1] if coat is None or kind != "horse" else None)
    light = first(f"{name} pale", light) if light and tuple(light) != tuple(color) else None
    inside = first(f"{name} inner ear", inner or usual[2] or [.8*c for c in color], .2)
    plan = _upright(height, o) if o["legs"] == 2 else _fours(height, o)
    skull = anatomy.head(plan, main, kind, pale=light, inner=inside, size=o["head"]*height, **(features or {}))
    parts, thick = [*skull], o["limbs"]*build**.6
    for limb, spec in plan.limbs.items():
        arm = not spec["planted"]
        radius = None if o["legs"] == 4 else thick*height*(.030 if arm else .052)
        parts += anatomy.limb(plan, limb, main, radius, 1. if o["legs"] == 4 else .75)
        if arm:
            parts += anatomy.hand(plan, limb, main, fingers=o["fingers"], thick=1.25 if o["fingers"] < 4 else 1., wide=1.1)
        else:
            parts += anatomy.foot(plan, limb, main, toes=o["toes"], thick=1.1 if o["legs"] == 2 else 1.5, wide=1.1 if o["legs"] == 2 else 1.45)
    slim = o["legs"] == 2 and max(.42*o["broad"], .21*o["head"])*height*build**.5
    trunk = anatomy.trunk(plan, main, neck=.078*height if kind == "horse" else slim or None, wide=.92*build**.7*(1+.16*o["belly"]), deep=build**.7*(1+.12*o["belly"]), belly=o["belly"] if o["legs"] == 2 else .5*o["belly"])
    if light and kind != "horse":
        points = [v.co for ob in trunk for v in ob.data.vertices]
        out = max(p.x for p in points)
        low, high = min(p.z for p in points), plan["chest"][2].z
        if o["legs"] == 2:
            anatomy.paint(trunk, light, lambda p, n: n.y < -.15 and (p.x/(.66*out))**2+((p.z-.5*(low+high))/(.54*(high-low)))**2 < 1)
        else:
            back = plan["chest"][2].z
            anatomy.paint(trunk, light, lambda p, n: n.z < -.35 and p.z < .92*back)
    parts += trunk
    if kind == "horse":                                 # Hooves, a mane and a tail of dark hair.
        dark = first(f"{name} mane", [.25*c for c in color], .2)
        anatomy.paint([ob for ob in parts if ob not in skull and ob not in trunk], dark, lambda p, n: p.z < .055*height)
        low_, top_ = plan["chest"][2], plan["head"][1]
        parts += _mane(low_+V((0, .03*height, .035*height)), top_+V((0, .22*o["head"]*height, .44*o["head"]*height)), height, dark)
    if o["tail"]:
        long, radii, _ = o["tail"]
        _tail(plan, parts, height, o["tail"], build**.4)
        tail = anatomy.chain(plan, "tail", dark if kind == "horse" else main, [r*height*build**.4 for r in radii])
        if kind == "fox" and light:
            tip = plan[plan.chains["tail"][-1]][1]
            root = plan[plan.chains["tail"][0]][1]
            anatomy.paint(tail, light, lambda p, n: (p-tip).dot((tip-root).normalized()) > 0)
        parts += tail
    fur = "short" if fur is True else fur or None       # True is not one meter.
    if fur and (fur not in ("short", "fluffy") if isinstance(fur, str) else not 0 < fur <= .4*height):
        raise ValueError(f'fur is "short", "fluffy", a length up to {.4*height:.2g} meters for this height, or None')
    size = {"short": .012, "fluffy": .034}[fur]*height if isinstance(fur, str) else fur
    skin = rigs.fuse(scene, name, parts, detail or height/85)
    who = faces.Creature(name, scene, plan, [skin, *skull.hard], hard=dict.fromkeys(skull.hard, "head"), mouth=skull.mouth,
                         eyes={**skull.eyes, "iris": iris or usual[3], "iris_size": .66, "open": .76, **({"pupil": "slit"} if kind == "cat" else {})}, brows={"color": brows, "thick": .25, "off": .35*(size or 0)} if brows else None)
    if fur:
        fluffy = fur == "fluffy"
        bushy = o["tail"] and max(o["tail"][1]) > .05
        who.fur = hair.grow(who, size, mess=.4 if fluffy else .15, clumps=.35 if fluffy else .05, lie=.42 if fluffy else .72, plush="long" if fluffy else True, face=.45,
                           feet=.5, ears=.45, tail=4.6 if bushy else 1., crown=1.7 if fluffy else 1.)
    return who


def _upright(h, o):
    """Bones of somebody on two legs, with the arms half lowered."""
    plan, skull, hip = rigs.Plan(), o["head"]*h, o["leg"]*h
    throat = h-skull
    tall = throat-hip
    at = lambda t, y=0.: (0, y*tall, hip+t*tall)
    plan.bone("pelvis", None, at(.04, .02), at(.24, .03)).bone("spine", "pelvis", at(.24, .03), at(.56, .01)).bone("chest", "spine", at(.56, .01), at(.90, .03))
    plan.bone("neck", "chest", at(.90, .03), (0, .01*tall, throat+.04*skull)).bone("head", "neck", (0, .01*tall, throat+.04*skull), (0, 0, h))
    out, side, arm = .84*o["broad"]*h, .58*o["broad"]*h, o["arms"]*h    # Shaped like a pear: the shoulders are low and narrower than the belly.
    top = hip+.69*tall
    for s, end in rigs.SIDES:
        x = s*side
        plan.leg("leg"+end, "pelvis", (x, 0, hip), (1.03*x, -.012*h, .54*hip), (1.03*x, .012*h, .042*h), (1.12*x, .012*h-.74*o["foot"]*h, .012*h))
        plan.bone("shoulder"+end, "chest", (.22*s*out, 0, top+.02*h), (s*out, 0, top))
        spot, spots = V((s*out, 0, top)), []
        for share, drop, ahead in ((.40, .85, .06), (.36, .95, -.12), (.24, .95, -.12)):
            spot = spot+V((s, ahead, -drop)).normalized()*share*arm
            spots.append(spot)
        plan.arm("arm"+end, "shoulder"+end, (s*out, 0, top), *spots, human=True)
    return plan


def _fours(h, o):
    """Bones of an animal on four legs."""
    back = o["back"]*h
    long = o["long"]*back
    plan = rigs.animal(long, back, .30*back, 0, .3*h)
    chest = plan["chest"][2]
    skull = o["head"]*h
    base = V((0, chest.y-.13*long-.10*(h-back), h-.60*skull))          # The skull reaches h.
    plan["neck"] = plan["neck"][0], chest, base
    plan["head"] = plan["head"][0], base, base+V((0, -.95*skull, -.04*skull))
    return plan


def _mane(low, top, h, mat):
    """A crest of overlapping tufts from the shoulders to the forehead."""
    bm = bmesh.new()
    for i in range(9):
        t = i/8
        spot = low.lerp(top, t)+V((0, .035*h*sin(pi*t), 0))
        bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=12, radius=1., matrix=Matrix.Translation(spot) @ Matrix.Rotation(-.7, 4, "X") @ Matrix.Diagonal((.022*h, .045*h, (.050+.012*(i % 2))*h, 1)))
    return [anatomy._finish(bm, "Mane", mat)]


def _tail(plan, body, h, tail, build=1.):
    """A row of bones for a tail that stands up in an S, runs back in a low curve, or hangs. It begins just under the skin of the back."""
    long, radii, way = tail
    long *= h
    a, b = (plan[n][1] for n in ("pelvis", "spine"))
    inside = a.lerp(b, .3) if abs(b.z-a.z) > abs(b.y-a.y) else a+V((0, 0, -.02*h))
    skin = max((hit[1] for hit in (ob.ray_cast(inside+V((0, 9*h, 0)), V((0, -1, 0))) for ob in body) if hit[0]), key=lambda p: p.y, default=inside)
    links = 5 if long > .2*h else 1                      # A stub sits on the outside, so that it does not pull the whole back along.
    root = skin-V((0, (1.1 if links > 1 else .35)*radii[0]*build*h, 0))
    points, spot = [root], root.copy()
    for i in range(links):
        t = (i+.5)/links
        if way == "up" and max(radii) > .05:            # A bushy tail keeps off the back and the head.
            angle = float(np.interp(t, (0, .1, .3, .5, .8, 1), (0, .1, .75, 1.45, 1.5, 1.)))
        else:
            angle = {"up": (.35+1.25*sin(pi*min(1., 1.15*t))-.1*t), "back": -.30+.55*t, "hang": -.7-.8*t}[way] if links > 1 else .3
        spot = spot+V((0, cos(angle), sin(angle)))*long/links
        points.append(spot)
    plan.chain("tail", "pelvis", points)
