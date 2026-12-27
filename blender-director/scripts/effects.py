"""Dust, flying pieces and hits, for stage code inside Blender. They make a movement feel heavy."""
from math import cos, pi, sin

import bpy
import numpy as np
from mathutils import Vector as V

import land


def dust(scene, at, first, size=1.2, seconds=2.4, color=(.42, .37, .31), dense=.6, way=(0, 0, 0), puffs=16, flat=.45, seed=1):
    """A cloud of dust that bursts out at a point, slows down, grows and thins out: a landing, a falling rock, a kick, a car that stops.

    size      how far it spreads in meters
    seconds   until it is gone. Heavy things raise dust that hangs for longer
    dense     0 to 1. Dry ground .8, a footstep .3
    way       extra speed in m/s, such as the direction of a skid or the wind
    flat      0 is a ball, 1 stays on the ground
    Returns the puffs."""
    if size <= 0 or seconds <= 0 or puffs < 1:
        raise ValueError("Use a size, seconds and puffs above 0")
    chance, fps = np.random.default_rng(seed+int(first)), scene.render.fps/scene.render.fps_base
    material, mesh = _smoke(color), _ball()
    at, way, out, long = V(at), V(way), [], max(4, round(seconds*fps))
    for k in range(puffs):
        turn, up = chance.uniform(0, 2*pi), chance.random()**1.5*(1-.75*flat)
        far = size*chance.uniform(.25, 1.)
        aim = V((cos(turn)*(1-up*.6)*far, sin(turn)*(1-up*.6)*far, (.12+.9*up)*far))
        ob = bpy.data.objects.new("Dust", mesh)
        ob.data.materials.append(material) if not mesh.materials else None
        scene.collection.objects.link(ob)
        begin, life = first+int(chance.integers(0, 3)), long*chance.uniform(.55, 1.)
        wide, spin = size*chance.uniform(.22, .48), chance.uniform(-.7, .7)
        ob.rotation_euler = chance.uniform(0, 6, 3)
        ob.visible_shadow = False
        for f in sorted({*range(begin, begin+8), *range(begin+8, begin+int(life)+1, 3), begin+int(life)+1}):
            t, u = (f-begin)/fps, min(1., (f-begin)/life)
            gone = 1-np.exp(-5.5*t/max(.5, seconds*.35))        # Air stops dust within a moment. Then it only drifts.
            ob.location = at+aim*float(gone)+way*float((1-np.exp(-1.6*t))/1.6)+V((0, 0, .05*size*t+.10*wide))
            ob.scale = (float(wide*(.18+.62*gone+.45*u)),)*3
            ob.rotation_euler.z += spin*.05
            ob.color = 1, 1, 1, float(dense*chance.uniform(.92, 1.)*(1-u)**1.4*min(1., .35+t*fps/3))
            for path in ("location", "scale", "rotation_euler", "color"):
                ob.keyframe_insert(path, frame=f)
        _only(ob, begin, begin+int(life)+1, scene)
        out.append(ob)
    if scene.cycles.transparent_max_bounces < 64:
        scene.cycles.transparent_max_bounces = 64               # So many layers lie behind each other.
    return out


def burst(scene, at, first, count=40, size=(.012, .09), speed=4., way=(0, 0, 1), spread=.8, ground=0., material=None, seed=1):
    """Chips and splinters that fly off a point, bounce and stay on the ground. Way is the main direction, spread 0 a jet and 1.5 all around.
    Ground is a height or an object. Pass the material of the thing that breaks. Returns the pieces."""
    chance = np.random.default_rng(seed+int(first))
    material = material or land._material(scene, None, "rock")
    shapes, out, way = [], [], V(way).normalized()
    for k in range(5):
        points, faces, shade = land._boulder((1, chance.uniform(.45, .8), chance.uniform(.3, .6)), seed*70+k, 0., 2)
        thing = land._mesh(scene, "Chip", points, faces, material, shade, False)
        shapes.append(thing.data)
        bpy.data.objects.remove(thing)
    for _ in range(count):
        ob = bpy.data.objects.new("Chip", shapes[int(chance.integers(len(shapes)))])
        ob.scale = (size[0]*(size[1]/size[0])**(chance.random()**2.4),)*3
        ob.location = V(at)+V(chance.normal(size=3))*size[1]*.6
        ob.rotation_euler = chance.uniform(0, 6, 3)
        scene.collection.objects.link(ob)
        out.append(ob)

    def push(ob):                                               # Small pieces are the fast ones.
        small = 1-(ob.scale.x-size[0])/max(size[1]-size[0], 1e-6)
        return (way+V(chance.normal(size=3))*spread*.6)*float(speed*chance.uniform(.25, 1.)*(.55+.6*small))
    land.fall(scene, out, first, ground, .04, push, bounce=.3, spin=14, seed=seed)
    for ob in out:
        _only(ob, first, None, scene)
    return out


def hit(scene, at, first, strength=1., ground=0., color=(.42, .37, .31), material=None, way=(0, 0, 0), chips=True, seed=1):
    """A heavy thing strikes: dust that bursts out low and hangs, and chips that jump. Strength 1 is a rock as large as a head, 3 a boulder,
    .3 a hard landing on two feet. Add looks.handheld(hits=[(first, strength/3)]) and a thud on the same frame."""
    out = dust(scene, at, first, .75*strength**.6, 1.4+.9*strength**.5, color, min(.85, .45+.13*strength), way, int(10+4*strength), .7, seed)
    if chips:
        out += burst(scene, V(at)+V((0, 0, .03)), first, int(10+12*strength), (.008, .022+.022*strength**.6), 1.6+1.1*strength**.5, (0, 0, 1), 1., ground, material, seed)
    return out


def steps(scene, who, ground=0., size=.35, dense=.5, color=(.42, .37, .31), seed=1):
    """A little dust under every step of a posed person or animal, more when they run or land from a jump. Call it after the last pose.
    Returns (frame, limb, speed) for each step, for the sound of the feet."""
    frames, fps, out = sorted(f for f in who.posed if f is not None), scene.render.fps/scene.render.fps_base, []
    body = [who.where(who.root, f) for f in frames]
    for limb in [n for n, spec in who.limbs.items() if spec["planted"]]:
        at = [who.where(limb, f) for f in frames]
        low = at[0].z if len(at) < 3 else sorted(p.z for p in at)[len(at)//12]
        down, since = False, -99
        for k in range(1, len(at)-1):
            fell, still = (at[k-1].z-at[k].z)*fps, (at[k+1]-at[k]).length*fps < .55*max((at[k]-at[k-1]).length*fps, .3)
            on = at[k].z < low+.06
            if on and not down and still and k-since > .15*fps:
                near = body[max(0, k-3)], body[min(len(body)-1, k+3)]
                speed = ((near[1]-near[0])*V((1, 1, 0))).length*fps/(min(len(body)-1, k+3)-max(0, k-3))
                if speed > .3 or fell > 1.2:
                    spot = V((at[k].x, at[k].y, land.height(ground, at[k].x, at[k].y, at[k].z+.3) or 0.))
                    force = min(1.6, .15+.3*speed+.25*max(0., fell-1.))
                    dust(scene, spot, frames[k], size*force, .7+.5*force, color, min(.9, dense*force), puffs=7, flat=.8, seed=seed)
                    out.append((frames[k], limb, round(speed, 2)))
                    since = k
                down = True
            elif not on:
                down = False
    return sorted(out)


def _only(ob, begin, end, scene):
    """Show an object on some frames alone."""
    for f, hidden in ((min(begin, scene.frame_start)-1, True), (begin, False), (end, True)):
        if f is not None:
            ob.hide_render = ob.hide_viewport = hidden
            ob.keyframe_insert("hide_render", frame=f)
            ob.keyframe_insert("hide_viewport", frame=f)


def _ball():
    mesh = bpy.data.meshes.get("Dust puff")
    if not mesh:
        points, faces, _ = land._boulder((2, 2, 2), 5, 1., 3)
        points /= np.linalg.norm(points, axis=1, keepdims=True)
        mesh = bpy.data.meshes.new("Dust puff")
        mesh.from_pydata(points.tolist(), [], faces.tolist())
        mesh.polygons.foreach_set("use_smooth", [True]*len(mesh.polygons))
    return mesh


def _smoke(color):
    """A ball that is thick in the middle and has no edge, broken up by noise. The object's own alpha thins it out."""
    mat = land._nodes(bpy.data.materials.new("Dust"))
    tree = mat.node_tree
    tree.nodes.clear()
    new, put = (lambda kind: tree.nodes.new("ShaderNode"+kind)), tree.links.new

    def math(op, a, b):
        node = new("Math")
        node.operation, node.use_clamp = op, op != "POWER"
        for socket, value in zip(node.inputs, (a, b)):
            put(value, socket) if hasattr(value, "links") else setattr(socket, "default_value", value)
        return node.outputs[0]
    face, own, place, cloud, look = (new(kind) for kind in ("LayerWeight", "ObjectInfo", "TexCoord", "TexNoise", "MapRange"))
    face.inputs[0].default_value = .5
    cloud.inputs["Scale"].default_value, cloud.inputs["Detail"].default_value, cloud.inputs["Roughness"].default_value = 1.7, 5, .62
    look.inputs[1].default_value, look.inputs[2].default_value = .36, .66
    put(place.outputs["Object"], cloud.inputs["Vector"])
    put(cloud.outputs[0], look.inputs[0])
    middle = math("POWER", math("SUBTRACT", 1., face.outputs["Facing"]), 1.7)
    cover = math("MULTIPLY", math("MULTIPLY", middle, look.outputs[0]), own.outputs["Alpha"])
    front, through, both, clear, mix, out = (new(kind) for kind in ("BsdfDiffuse", "BsdfTranslucent", "MixShader", "BsdfTransparent", "MixShader", "OutputMaterial"))
    front.inputs[0].default_value = through.inputs[0].default_value = (*color, 1)
    both.inputs[0].default_value = .5
    put(front.outputs[0], both.inputs[1])
    put(through.outputs[0], both.inputs[2])
    put(cover, mix.inputs[0])
    put(clear.outputs[0], mix.inputs[1])
    put(both.outputs[0], mix.inputs[2])
    put(mix.outputs[0], out.inputs[0])
    out["air"] = True                                           # Haze would draw the edge of every ball.
    mat.surface_render_method = "BLENDED"
    return mat
