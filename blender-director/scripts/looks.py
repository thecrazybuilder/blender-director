"""Blender 5.2 Eevee look presets. Import inside Blender. All colors are scene-linear."""
from math import atan2, cos, degrees, isfinite, radians, sin
import beats
import bpy
import gpu
from mathutils import Matrix, Vector

STYLES = ('cinematic', 'cel', 'clay', 'ink', 'neon', 'realistic')
# Sky horizon, high sky, and area lights (position, watts, color, diameter).
_RIGS = {
    'cinematic': ((.105,.154,.22), (.018,.038,.083), (
        ((-3,-3.5,4), 560, (1,.73,.49), 3.2),
        ((3,-2,.8), 135, (.36,.64,1), 3),
        ((1.5,2.8,2.3), 670, (1,.78,.52), 2))),
    'cel': ((.42,.73,.94), (.095,.36,.78), (
        ((-3,-3,4.7), 555, (1,.97,.86), 1),
        ((3,-2,1.4), 83, (.62,.78,1), 3),
        ((2.7,2.3,2.8), 380, (1,.9,.72), 1.5))),
    'clay': ((.66,.40,.25), (.36,.20,.17), (
        ((-3,-2.6,4.8), 660, (1,.87,.72), 1.1),
        ((3,-2,1.7), 120, (.80,.88,1), 3.8),
        ((1.6,2.4,2.6), 230, (1,.86,.63), 1.8))),
    'ink': ((.91,.84,.69), (.62,.55,.45), (
        ((-4,-2.4,3.8), 630, (1,1,1), 1.9),
        ((2,-1,2), 35, (1,1,1), 3),
        ((1,3,1), 135, (1,1,1), 2))),
    'neon': ((.037,.009,.081), (.002,.003,.021), (
        ((-2,-1,1.5), 290, (.045,.61,1), 2.4),
        ((1.2,-3,1.9), 95, (.82,.61,1), 2.5),
        ((2,1.7,1.1), 560, (1,.012,.29), 2),
        ((-1.5,2,2.4), 390, (.04,.32,1), 1.6))),
    'realistic': ((.23,.26,.30), (.09,.13,.20), (
        ((-3.2,-2.2,4.2), 720, (1,.90,.78), .8),
        ((3,-2,1.6), 45, (.72,.85,1), 3.5),
        ((1.8,2.8,2.6), 210, (.86,.93,1), 1.4))),
}
_TAG = '_anim_look_'
# Share of the visible sky that also lights the scene. A full-strength pale sky washes out clay.
_SKY_LIGHT = {'clay': .55}

def _node(tree, typ, x, y, label=''):
    n = tree.nodes.new('ShaderNode'+typ)
    n.location = (x, y)
    n.label = label
    return n

def _ramp(tree, x, y, source, entries, interp='CONSTANT'):
    n = _node(tree, 'ValToRGB', x, y)
    ramp = n.color_ramp
    ramp.interpolation = interp
    ramp.elements.remove(ramp.elements[-1])
    for i, (stop, color) in enumerate(entries):
        e = ramp.elements.new(stop) if i else ramp.elements[0]
        e.position, e.color = stop, (*color, 1)
    tree.links.new(source, n.inputs[0])
    return n.outputs[0]

def _world(scene, style, sky=None, turn=0., strength=1.):
    w = bpy.data.worlds.new(style.title()+' • Sky')
    w[_TAG+'sky'] = True
    if not w.node_tree:
        w.use_nodes = True
    tree = w.node_tree
    tree.nodes.clear()
    coord = _node(tree,'TexCoord',-950,0)
    if sky:
        spin = _node(tree,'Mapping',-745,0)
        spin.inputs['Rotation'].default_value[2] = radians(turn)
        photo = _node(tree,'TexEnvironment',-545,0)
        photo.image = bpy.data.images.load(str(sky),check_existing=True)
        bg = _node(tree,'Background',0,0)
        bg.inputs['Strength'].default_value = strength
        out = _node(tree,'OutputWorld',235,0)
        tree.links.new(coord.outputs['Generated'],spin.inputs[0])
        tree.links.new(spin.outputs[0],photo.inputs[0])
        tree.links.new(photo.outputs[0],bg.inputs['Color'])
        tree.links.new(bg.outputs[0],out.inputs['Surface'])
        scene.world = w
        return
    split = _node(tree,'SeparateXYZ',-745,0)
    remap = _node(tree,'MapRange',-545,0)
    remap.inputs[1].default_value = -.55
    remap.inputs[2].default_value = .35
    tree.links.new(coord.outputs['Generated'],split.inputs[0])
    tree.links.new(split.outputs['Z'],remap.inputs[0])
    horizon, sky = _RIGS[style][:2]
    col = _ramp(tree,-310,0,remap.outputs[0],[(0,sky),(.72,horizon)],'EASE')
    bg = _node(tree,'Background',0,0)
    out = _node(tree,'OutputWorld',235,0)
    tree.links.new(col,bg.inputs['Color'])
    tree.links.new(bg.outputs[0],out.inputs['Surface'])
    if style in _SKY_LIGHT:
        rays = _node(tree,'LightPath',-545,-300)
        level = _node(tree,'MapRange',-310,-300,'Sky light on the set')
        level.inputs['To Min'].default_value = _SKY_LIGHT[style]
        tree.links.new(rays.outputs['Is Camera Ray'],level.inputs['Value'])
        tree.links.new(level.outputs['Result'],bg.inputs['Strength'])
    scene.world = w

def _light(scene, name, target, scale, spec):
    pos, energy, color, size = spec
    data = bpy.data.lights.new(name, 'AREA')
    data.shape, data.size = 'DISK', size*scale
    data.energy, data.color = energy*scale**2, color
    if hasattr(data, 'use_shadow_jitter'):
        data.use_shadow_jitter = True
    light = bpy.data.objects.new(name, data)
    scene.collection.objects.link(light)
    light[_TAG+'light'] = True
    light.visible_camera = False
    light.location = target + Vector(pos)*scale
    light.rotation_euler = (-Vector(pos)).to_track_quat('-Z','Y').to_euler()
    return light

def _graphic(tree, shader, out, ink):
    # Keep the source shader intact in the copied material.
    base = tuple(shader.inputs['Base Color'].default_value)
    x,y = shader.location
    y -= 1050
    diffuse = _node(tree,'BsdfDiffuse', x-1200,y)
    diffuse.inputs[0].default_value = (1,1,1,1)
    rgb = _node(tree,'ShaderToRGB',x-980,y)
    value = _node(tree,'RGBToBW',x-780,y)
    tree.links.new(diffuse.outputs[0],rgb.inputs[0])
    tree.links.new(rgb.outputs[0],value.inputs[0])
    if ink:
        # Let the palette determine how dark the ink prints.
        tone = max(0, .2126*base[0]+.7152*base[1]+.0722*base[2])**.5
        light = _node(tree,'Math',x-580,y)
        light.operation = 'MULTIPLY_ADD'
        light.inputs[1].default_value = .49
        light.inputs[2].default_value = .23
        light.use_clamp = True
        tree.links.new(value.outputs[0],light.inputs[0])
        mul = _node(tree,'Math',x-411,y)
        mul.operation = 'MULTIPLY'
        mul.inputs[1].default_value = .095 + 1.10*tone
        tree.links.new(light.outputs[0],mul.inputs[0])
        wash = _ramp(tree,x-265,y-40,mul.outputs[0],[
            (0,(.008,.011,.019)),(.215,(.035,.038,.049)),(.305,(.135,.125,.118)),
            (.415,(.52,.485,.42)),(.64,(.86,.79,.66)),(.90,(.96,.9,.76))])
    else:
        levels = _ramp(tree,x-580,y,value.outputs[0],[
            (0,(.18,.16,.34)),(.48,(.48,.55,.76)),(.73,(1.06,.99,.92)),(1.1,(1.42,1.34,1.23))])
        mul = _node(tree,'MixRGB',x-285,y)
        mul.blend_type = 'MULTIPLY'
        mul.inputs[0].default_value = 1
        mul.inputs[1].default_value = base
        tree.links.new(levels, mul.inputs[2])
        wash = mul.outputs[0]
    geom = _node(tree,'NewGeometry',x-940,y-390)
    dot = _node(tree,'VectorMath',x-710,y-390)
    dot.operation = 'DOT_PRODUCT'
    tree.links.new(geom.outputs['Normal'],dot.inputs[0])
    tree.links.new(geom.outputs['Incoming'],dot.inputs[1])
    edge = _ramp(tree,x-445,y-390,dot.outputs['Value'],[
        (.14,(1,1,1)),(.29 if ink else .23,(0,0,0))],'EASE')
    color = _node(tree,'MixRGB',x+5,y)
    color.inputs[2].default_value = (.004,.006,.013,1) if ink else (.012,.009,.028,1)
    tree.links.new(edge,color.inputs[0])
    tree.links.new(wash,color.inputs[1])
    emit = _node(tree,'Emission',x+210,y)
    tree.links.new(color.outputs[0],emit.inputs[0])
    tree.links.new(emit.outputs[0],out.inputs['Surface'])
    out.location = (x+450,y)

def _size(ob):
    """Undeformed size in world units. Generated coordinates times this keep one texture scale on every object."""
    half = getattr(ob.data,'texspace_size',(.5,.5,.5))
    # An object that starts at zero size, such as one that pops in, keeps its own proportions.
    return [2*h*(abs(s) if abs(s) > 1e-4 else 1) for h,s in zip(half,ob.matrix_world.to_scale())]

def _clay(tree, p, scale):
    """Thumb dents, patches of fingerprint ridges and a fine grain. They stay on the surface as it deforms."""
    p.inputs['Metallic'].default_value = 0
    p.inputs['Roughness'].default_value = .62
    p.inputs['Coat Weight'].default_value = .08
    p.inputs['Coat Roughness'].default_value = .5
    x,y = p.location
    link = tree.links.new
    coord = _node(tree,'TexCoord',x-1900,y-130)
    size = _node(tree,'Attribute',x-1900,y-420)
    size.attribute_type, size.attribute_name = 'OBJECT', _TAG+'size'
    real = _node(tree,'VectorMath',x-1690,y-130)
    real.operation = 'MULTIPLY'
    link(coord.outputs['Generated'],real.inputs[0])
    link(size.outputs['Vector'],real.inputs[1])
    info = _node(tree,'ObjectInfo',x-1690,y-420)
    place = _node(tree,'VectorMath',x-1480,y-130,'Different marks on each object')
    place.operation = 'MULTIPLY_ADD'
    place.inputs[1].default_value = (1/scale,)*3
    link(real.outputs[0],place.inputs[0])
    shift = _node(tree,'Math',x-1690,y-620)
    shift.operation = 'MULTIPLY'
    shift.inputs[1].default_value = 37
    link(info.outputs['Random'],shift.inputs[0])
    link(shift.outputs[0],place.inputs[2])
    def noise(label, dy, frequency, detail):
        n = _node(tree,'TexNoise',x-1230,y+dy,label)
        n.inputs['Scale'].default_value, n.inputs['Detail'].default_value = frequency, detail
        link(place.outputs[0],n.inputs['Vector'])
        return n.outputs['Fac']
    def bump(label, dx, height, strength, distance, normal=None):
        n = _node(tree,'Bump',x+dx,y-120,label)
        n.inputs['Strength'].default_value, n.inputs['Distance'].default_value = strength, distance*scale
        link(height,n.inputs['Height'])
        if normal:
            link(normal,n.inputs['Normal'])
        return n.outputs[0]
    def remap(source, dy, low, high, start=0., end=1.):
        n = _node(tree,'MapRange',x-1010,y+dy)
        n.interpolation_type = 'SMOOTHSTEP'
        for name,value in (('From Min',low),('From Max',high),('To Min',start),('To Max',end)):
            n.inputs[name].default_value = value
        link(source,n.inputs['Value'])
        return n.outputs['Result']
    def times(a, b, dx, dy):
        n = _node(tree,'Math',x+dx,y+dy)
        n.operation = 'MULTIPLY'
        link(a,n.inputs[0])
        link(b,n.inputs[1])
        return n.outputs[0]
    dents = noise('Soft dents',0,3.4,1)
    grain = noise('Fine clay grain',-1100,55,2)
    # Each cell is one possible thumbprint, with rings around its center. About a third are pressed in.
    cells = _node(tree,'TexVoronoi',x-1230,y-300,'Thumbprints')
    cells.inputs['Scale'].default_value = 4.2
    oval = _node(tree,'VectorMath',x-1360,y-300)
    oval.operation = 'MULTIPLY'
    oval.inputs[1].default_value = (1,.8,.66)
    link(place.outputs[0],oval.inputs[0])
    link(oval.outputs[0],cells.inputs['Vector'])
    pick = _node(tree,'SeparateColor',x-1010,y-1000)
    link(cells.outputs['Color'],pick.inputs[0])
    spot = times(remap(cells.outputs['Distance'],-300,.18,.46,1,0),remap(pick.outputs[0],-600,.62,.66),-800,-300)
    rings = _node(tree,'Math',x-1010,y-850,'Ridges')
    rings.operation = 'SINE'
    turns = _node(tree,'Math',x-1120,y-850)
    turns.operation = 'MULTIPLY'
    turns.inputs[1].default_value = 105
    link(cells.outputs['Distance'],turns.inputs[0])
    bend = _node(tree,'Math',x-1120,y-1000,'Uneven loops')
    bend.operation = 'MULTIPLY_ADD'
    bend.inputs[1].default_value = 34
    link(dents,bend.inputs[0])
    link(turns.outputs[0],bend.inputs[2])
    link(bend.outputs[0],rings.inputs[0])
    normal = bump('Dents',-720,dents,.42,.075)
    normal = bump('Press',-600,spot,-.14,.02,normal)
    normal = bump('Prints',-430,times(rings.outputs[0],spot,-640,-500),.10,.0016,normal)
    normal = bump('Grain',-260,grain,.22,.005,normal)
    link(normal,p.inputs['Normal'])

def _variant(original, style, scale):
    if style in ('cinematic','neon','realistic') or original.get('keep_look') or not original.node_tree:
        return original
    tree = original.node_tree
    out = next((n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if not out or not out.inputs['Surface'].is_linked or tree.animation_data:
        return original
    p = out.inputs['Surface'].links[0].from_node
    if p.type != 'BSDF_PRINCIPLED' or any(s.is_linked for s in p.inputs):
        return original
    if (p.inputs['Alpha'].default_value < .999 or p.inputs['Transmission Weight'].default_value
            or (p.inputs['Emission Strength'].default_value and any(p.inputs['Emission Color'].default_value[:3]))):
        return original
    m = original.copy()
    m.name = style.title()+' • '+original.name
    m[_TAG+'copy'] = True
    tree = m.node_tree
    p, out = tree.nodes[p.name],tree.nodes[out.name]
    if style == 'clay':
        _clay(tree,p,scale)
    else:
        _graphic(tree,p,out,style=='ink')
    return m

def restore(scene):
    """Release this scene's preset and reinstate source lights, materials, world and view."""
    if _TAG+'engine' not in scene:
        return
    discarded = set()
    for ob in list(scene.objects):
        if not ob.is_editable:
            continue
        if ob.type == 'LIGHT' and ob.get(_TAG+'light') and ob.name in scene.collection.objects:
            data = ob.data
            scene.collection.objects.unlink(ob)
            if not ob.users:
                bpy.data.objects.remove(ob)
                if not data.users:
                    bpy.data.lights.remove(data)
            continue
        if _TAG+'hidden' in ob:
            ob.hide_render = bool(ob[_TAG+'hidden'])
            del ob[_TAG+'hidden']
        if _TAG+'size' in ob:
            del ob[_TAG+'size']
        for i, slot in enumerate(ob.material_slots):
            key = _TAG+'slot'+str(i)
            if key in ob:
                if slot.material and slot.material.get(_TAG+'copy'):
                    discarded.add(slot.material)
                    slot.material = ob[key]
                    slot.link = ob[key+'link']
                del ob[key],ob[key+'link']
    for m in discarded:
        if not m.users:
            bpy.data.materials.remove(m)
    old = scene.world
    scene.world = scene[_TAG+'world'] or None
    del scene[_TAG+'world']
    if old and old.get(_TAG+'sky') and old.users == 0:
        bpy.data.worlds.remove(old)
    scene.render.engine = scene[_TAG+'engine']
    del scene[_TAG+'engine']
    for k in ('view_transform','look','exposure','gamma'):
        setattr(scene.view_settings,k,scene[_TAG+k])
        del scene[_TAG+k]
    if _TAG+'film' in scene:
        old = scene.compositing_node_group
        scene.compositing_node_group = scene[_TAG+'film'] or None
        del scene[_TAG+'film']
        if old and old.get(_TAG+'lens') and not old.users:
            bpy.data.node_groups.remove(old)
        scene.eevee.use_raytracing, scene.render.use_motion_blur = map(bool, scene[_TAG+'real'])
        scene.eevee.taa_render_samples = scene[_TAG+'samples']
        del scene[_TAG+'real'], scene[_TAG+'samples']
    if _TAG+'rays' in scene:
        scene.eevee.shadow_ray_count = scene[_TAG+'rays']
        del scene[_TAG+'rays']

def works_in_cycles(scene):
    """The cel and ink looks draw with light that only Eevee can turn into color."""
    trees = [slot.material.node_tree for ob in scene.objects for slot in ob.material_slots if slot.material and slot.material.node_tree]
    return not any(node.bl_idname == 'ShaderNodeShaderToRGB' for tree in set(trees) for node in tree.nodes)

def without_card():
    """True on a computer that draws without a graphics card."""
    try:
        gpu.init()
        return gpu.platform.device_type_get() == 'SOFTWARE'
    except (SystemError, RuntimeError, AttributeError):
        return False

def engine_for_hair(scene, samples=32):
    """Without a graphics card Eevee needs minutes for one picture with strands of hair. Cycles needs seconds."""
    if scene.render.engine == 'BLENDER_EEVEE' and any(ob.type == 'CURVES' for ob in scene.objects) and works_in_cycles(scene) and without_card():
        engine(scene,'cycles',samples)
        return True
    return False

def engine(scene, name, samples=48):
    """Choose the renderer after the look: 'eevee', or 'cycles', which is often the faster one on a computer without a graphics card
    and has softer, more exact light. Set up for films: cleaned-up noise, few bounces and no caustics."""
    if name not in ('eevee','cycles'):
        raise ValueError("Expected 'eevee' or 'cycles'")
    if name == 'eevee':
        scene.render.engine = 'BLENDER_EEVEE'
        return
    if not works_in_cycles(scene):
        raise ValueError('The cel and ink styles need Eevee. Remove "engine" from film.json or choose another style.')
    scene.render.engine = 'CYCLES'
    c = scene.cycles
    c.samples, c.use_adaptive_sampling, c.adaptive_threshold = samples, True, .03
    c.use_denoising, c.denoiser, c.denoising_input_passes = True, 'OPENIMAGEDENOISE', 'RGB_ALBEDO_NORMAL'
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces, c.transmission_bounces, c.transparent_max_bounces = 6, 2, 2, 4, max(12, c.transparent_max_bounces)
    c.caustics_reflective = c.caustics_refractive = False
    c.sample_clamp_indirect = 4
    scene.render.use_persistent_data = True

def lens(scene, *, distortion=.018, fringe=.006, glow=.12, vignette=.32, noise=.05):
    """Real-camera flaws, added after rendering: bent edges, color fringes, glow, dark corners and film noise.
    The realistic look installs this. Call again to adjust. Zero turns an effect off."""
    amounts = (distortion,fringe,glow,vignette,noise)
    if not all(isfinite(a) and 0 <= a <= 1 for a in amounts):
        raise ValueError('Use lens amounts from 0 to 1')
    old = scene.compositing_node_group
    tree = bpy.data.node_groups.new('Camera lens','CompositorNodeTree')
    tree[_TAG+'lens'] = True
    tree.interface.new_socket('Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    def node(kind, x, y, label=''):
        n = tree.nodes.new(kind)
        n.location, n.label = (x,y), label
        return n
    def math(op, a, b, x, y, c=None, vector=False):
        n = node('ShaderNodeVectorMath' if vector else 'ShaderNodeMath',x,y)
        n.operation = op
        for i, value in enumerate(v for v in (a,b,c) if v is not None):
            if isinstance(value,bpy.types.NodeSocket):
                tree.links.new(value,n.inputs[i])
            else:
                n.inputs[i].default_value = value
        return next(o for o in n.outputs if o.enabled)
    image = node('CompositorNodeRLayers',-1400,0).outputs['Image']
    if glow:
        n = node('CompositorNodeGlare',-1150,0,'Glow')
        n.inputs['Type'].default_value = 'Bloom'
        n.inputs['Strength'].default_value, n.inputs['Threshold'].default_value = glow, 2.
        tree.links.new(image,n.inputs['Image'])
        image = n.outputs['Image']
    if distortion or fringe:
        n = node('CompositorNodeLensdist',-900,0,'Bent edges')
        n.inputs['Distortion'].default_value, n.inputs['Dispersion'].default_value = distortion, fringe
        n.inputs['Fit'].default_value = True
        tree.links.new(image,n.inputs['Image'])
        image = n.outputs['Image']
    where = node('CompositorNodeImageCoordinates',-900,-400)
    tree.links.new(image,where.inputs['Image'])
    if vignette:
        middle = math('SUBTRACT',where.outputs['Normalized'],(.5,.5,.5),-700,-250,vector=True)
        far = node('ShaderNodeSeparateXYZ',-520,-250)
        tree.links.new(middle,far.inputs[0])
        radius = math('ADD',math('MULTIPLY',far.outputs[0],far.outputs[0],-340,-200),
                      math('MULTIPLY',far.outputs[1],far.outputs[1],-340,-350),-160,-250)
        shade = math('SUBTRACT',1.,math('MULTIPLY',radius,2*vignette,0,-250),160,-250)
        image = math('MULTIPLY',image,shade,340,0,vector=True)
    if noise:
        clock = node('CompositorNodeSceneTime',-900,-650)
        grain = node('ShaderNodeTexWhiteNoise',-700,-600,'Film noise')
        grain.noise_dimensions = '4D'
        tree.links.new(where.outputs['Pixel'],grain.inputs['Vector'])
        tree.links.new(clock.outputs['Frame'],grain.inputs['W'])
        speck = math('SUBTRACT',grain.outputs['Value'],.5,-500,-600)
        # Noise follows brightness, with a little left in the shadows.
        lit = math('MULTIPLY',image,math('MULTIPLY_ADD',speck,2.4*noise,-300,-600,1.),520,0,vector=True)
        image = math('ADD',lit,math('MULTIPLY',speck,.05*noise,-300,-800),700,0,vector=True)
    out = node('NodeGroupOutput',900,0)
    tree.links.new(image,out.inputs[0])
    scene.compositing_node_group = tree
    scene.render.use_compositing = True
    if old and old.get(_TAG+'lens') and not old.users:
        bpy.data.node_groups.remove(old)
    return tree

def mist(scene, density=.02, target=(0,0,1), size=(14,14,5), color=(.80,.86,.92), patches=.6):
    """A box of drifting haze that catches light. Keep the camera inside or close to it. Returns the box."""
    if not isfinite(density) or density < 0 or min(size) <= 0 or not 0 <= patches <= 1:
        raise ValueError('Use a density of 0 or more, a positive size and patches from 0 to 1')
    x,y,z = (s/2 for s in size)
    corners = [(a*x,b*y,c*z) for a in (-1,1) for b in (-1,1) for c in (-1,1)]
    mesh = bpy.data.meshes.new('Mist')
    mesh.from_pydata(corners,[],[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)])
    box = bpy.data.objects.new('Mist',mesh)
    scene.collection.objects.link(box)
    box.location, box.display_type, box['keep_look'] = target, 'WIRE', True
    mat = bpy.data.materials.new('Mist')
    if not mat.node_tree:
        mat.use_nodes = True
    tree = mat.node_tree
    tree.nodes.clear()
    out = _node(tree,'OutputMaterial',400,0)
    fog = _node(tree,'VolumePrincipled',150,0)
    fog.inputs['Color'].default_value, fog.inputs['Anisotropy'].default_value = (*color,1), .35
    coord = _node(tree,'TexCoord',-800,0)
    cloud = _node(tree,'TexNoise',-600,0)
    cloud.inputs['Scale'].default_value, cloud.inputs['Detail'].default_value = .45, 3
    level = _node(tree,'MapRange',-350,0)
    for name, value in (('From Min',.35),('From Max',.65),('To Min',density*(1-patches)),('To Max',density*(1+patches))):
        level.inputs[name].default_value = value
    tree.links.new(coord.outputs['Object'],cloud.inputs['Vector'])
    tree.links.new(cloud.outputs[0],level.inputs['Value'])
    tree.links.new(level.outputs[0],fog.inputs['Density'])
    tree.links.new(fog.outputs[0],out.inputs['Volume'])
    mesh.materials.append(mat)
    scene.eevee.volumetric_end = max(scene.eevee.volumetric_end, 2*max(size))
    scene.eevee.use_volumetric_shadows = True
    return box

def handheld(camera, first, last, amount=1., *, seed=0, offset=0, fps=None, hits=()):
    """Layer small camera-operator movement over finished camera keys. Pass offset=shot['offset'] to carry it
    across a cut. An amount of 1 suits a calm operator and 3 suits running. Hits holds (frame, strength) pairs that jolt the camera,
    such as a landing or falling rock. A strength of 1 is a heavy thump close by."""
    if last < first or not isfinite(amount) or amount < 0:
        raise ValueError('Expected first <= last and an amount of 0 or more')
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    fps = fps or scene.render.fps/scene.render.fps_base
    def drift(channel, t):
        # Slow sway, breathing and a faint tremor. Unrelated rates keep it from repeating.
        return sum(size*sin(6.28318*rate*(1+.13*channel)*t + 1.7*channel*(k+1) + 2.399*seed*(k+2))
                   for k,(rate,size) in enumerate(((.21,.55),(.53,.28),(1.27,.13),(3.1,.035))))
    frame, subframe = scene.frame_current, scene.frame_subframe
    try:
        for f in range(first,last+1):
            scene.frame_set(f)
            t = (f-first+offset)/fps
            jolt = [0]*3
            for k,(at,strength) in enumerate(hits):
                since = (f-at)/fps
                if 0 <= since < 1.2:  # Strongest on the frame of the hit, then it rings out.
                    jolt = [j+strength*size*2.718**(-6*since)*cos(6.28318*rate*since+.9*k) for j,size,rate in zip(jolt,(1.5,1.1,.7),(8.5,6.7,7.6))]
            aim = camera.rotation_euler.to_matrix() if camera.rotation_mode!='QUATERNION' else camera.rotation_quaternion.to_matrix()
            shake = Matrix.Rotation(radians(.45*amount*drift(0,t)+jolt[0]),3,'X') @ Matrix.Rotation(radians(.5*amount*drift(1,t)+jolt[1]),3,'Y') \
                @ Matrix.Rotation(radians(.35*amount*drift(2,t)+jolt[2]),3,'Z')
            turn = aim @ shake @ aim.transposed()  # Blender applies the delta outside the keyed rotation.
            if camera.rotation_mode=='QUATERNION':
                camera.delta_rotation_quaternion = turn.to_quaternion()
            else:
                camera.delta_rotation_euler = turn.to_euler(camera.rotation_mode)
            camera.delta_location = [.012*amount*drift(3+i,t)+.02*jolt[i-1] for i in range(3)]
            for path in ('delta_location','delta_rotation_quaternion' if camera.rotation_mode=='QUATERNION' else 'delta_rotation_euler'):
                camera.keyframe_insert(path,frame=f)
    finally:
        scene.frame_set(frame,subframe=subframe)
    return camera

def apply(scene, style, target=(0,0,1), scale=1.0, *, light_stops=None, light_angle=0., sky=None, sky_turn=0., sky_strength=1., lights=True):
    """Install a look on a new or working scene. Reapply to switch. Returns area lights.
    The realistic look accepts sky, a panorama such as polyhaven.sky('id'), which then does most of the lighting."""
    if sky and style != 'realistic':
        raise ValueError('Only the realistic style uses a photographed sky')
    if not isfinite(sky_turn) or not isfinite(sky_strength) or sky_strength < 0:
        raise ValueError('Expected a finite sky_turn in degrees and a sky_strength of 0 or more')
    if style not in STYLES or not isfinite(scale) or scale <= 0:
        raise ValueError(f'Expected one of {STYLES} and positive scale')
    roles = ('key','fill','rim','edge')[:len(_RIGS[style][2])]
    stops = dict(light_stops or {})
    if set(stops).difference(roles) or any(not -12 <= x <= 12 for x in stops.values()):
        raise ValueError(f'Use {roles} with exposure changes between -12 and 12 stops')
    if not isfinite(light_angle):
        raise ValueError('Expected a finite lighting angle in degrees')
    orbit = Matrix.Rotation(radians(light_angle), 3, 'Z')
    target = Vector(target)
    if len(target) != 3 or not all(map(isfinite, target)):
        raise ValueError('Expected a finite 3D light target')
    restore(scene)
    view = scene.view_settings
    for k in ('view_transform','look','exposure','gamma'):
        scene[_TAG+k] = getattr(view,k)
    scene[_TAG+'world'] = scene.world if scene.world else False
    scene[_TAG+'engine'] = scene.render.engine
    scene.render.engine = 'BLENDER_EEVEE'
    graphic = style in ('cel','ink')
    view.view_transform = 'Standard' if graphic else 'AgX'
    view.look = 'None' if graphic else 'AgX - Medium High Contrast'
    view.exposure, view.gamma = (0 if graphic else -.18), 1
    if hasattr(scene.eevee,'shadow_ray_count'):
        scene[_TAG+'rays'] = scene.eevee.shadow_ray_count
        scene.eevee.shadow_ray_count = 2
    if style == 'realistic':
        e = scene.eevee
        scene[_TAG+'film'] = scene.compositing_node_group or False
        scene[_TAG+'real'] = [e.use_raytracing, scene.render.use_motion_blur]
        scene[_TAG+'samples'] = e.taa_render_samples
        e.use_raytracing = scene.render.use_motion_blur = True
        e.taa_render_samples = max(48,e.taa_render_samples)
        lens(scene)
    _world(scene,style,sky,sky_turn,sky_strength)
    for layer in scene.view_layers:  # Objects just added have no world size yet.
        layer.update()
    variants = {}
    for ob in list(scene.objects):
        if not ob.is_editable or ob.get('keep_look'):
            continue
        if ob.type == 'LIGHT':
            ob[_TAG+'hidden'] = ob.hide_render
            ob.hide_render = True
            continue
        for i,slot in enumerate(ob.material_slots):
            key = _TAG+'slot'+str(i)
            src = slot.material
            if not src:
                continue
            if src not in variants:
                variants[src] = _variant(src,style,scale)
            if variants[src] != src:
                ob[key], ob[key+'link'] = src, slot.link
                slot.link = 'OBJECT'
                slot.material = variants[src]
                if style == 'clay':
                    ob[_TAG+'size'] = _size(ob)
    made = []
    for role, (pos, watts, color, size) in zip(roles,_RIGS[style][2] if lights else ()):
        if sky:  # The photographed sky lights the set. These only shape the subject.
            watts *= {'key': .3, 'fill': 0, 'rim': .3}[role]
        spec = (orbit @ Vector(pos), watts * 2**stops.get(role, 0), color, size)
        made.append(_light(scene, style.title()+' • '+role.title(), target, scale, spec))
    return made


def subject_light(scene, subjects, target=None, camera=None, *, side=None, key=1., fill=.12, rim=1., color=None, rim_color=None, scale=1.):
    """Light that falls only on the subject, so the set can stay dark and quiet and the subject still stands out.

    The key comes from one side of the camera in degrees, negative for the left of the picture. The rim comes from behind on the other
    side and draws a bright edge along hair, shoulders and arms. Key, fill and rim are strengths, 1 is normal. Match the colors to the
    lights in the story, for example an orange key beside a fire. Without colors and a side it follows the sun and the sky of land.air():
    a sun behind the subject becomes the rim and the sky the key, a sun in front the key. Call it after apply() or land.air().

    Give people as they are, and leave out the target: the lights then stay with the face of the first one, also in a run. For objects,
    target is the point to light. Returns the three lights."""
    camera = camera or scene.camera
    if not camera:
        raise ValueError('Add a camera first. The light is placed around its view')
    subjects = [subjects] if isinstance(subjects, bpy.types.Object) or hasattr(subjects, 'rig') else list(subjects)
    leader = next((s for s in subjects if hasattr(s, 'where')), None) if target is None else None
    if target is None and not leader:
        raise ValueError('Say which point to light with target')
    subjects = [getattr(s, 'rig', s) for s in subjects]
    way = {f: leader.where('eyes', f) for f in sorted(k for k in leader.posed if k is not None)} if leader else {}
    target = way.get(scene.frame_current) or next(iter(way.values())) if way else leader.where('eyes') if leader else target
    lit = bpy.data.collections.new('Lit subject')
    for ob in {o for s in subjects for o in (s, *s.children_recursive)}:
        lit.objects.link(ob)
    bpy.context.view_layer.update()
    target = Vector(target)
    back = camera.matrix_world.translation-target
    back.z = 0
    back.normalize()
    air, edge = scene.world or {}, None
    if air.get('sun'):
        sun = Vector(air['sun'])
        flat = Vector((sun.x,sun.y,0))
        turn = degrees(atan2(back.x*flat.y-back.y*flat.x,back.dot(flat))) if flat.length > .05 else 90.
        sky = [(a+b)/2 for a,b in zip(air['horizon'],air['zenith'])]
        sky = [.35+.65*c/max(*sky,.01) for c in sky]
        behind = abs(turn) > 95                         # In degrees around the subject, 0 at the camera.
        color = color or (sky if behind else tuple(air['sun_color']))
        rim_color = rim_color or (tuple(air['sun_color']) if behind else sky)
        if side is None:
            side = (-50. if turn > 0 else 50.) if behind else max(-75.,min(75.,turn if abs(turn) > 20 else 35.))
        edge = max(-152.,min(152.,turn)) if behind else None
    side, color, rim_color = -50. if side is None else side, color or (1,.86,.70), rim_color or (.62,.80,1)
    turned = 1 if side > 0 else -1
    lights = []
    for role, angle, up, far, watts, tone, size in (('Key',side,.75,2.6,150*key,color,.5), ('Fill',-side*.8,.15,3.,150*fill,rim_color,2.5),
                                                    ('Rim',edge or -turned*142,.55 if edge else .8,2.4,(900 if edge else 260)*rim,rim_color,.6)):
        place = Matrix.Rotation(radians(angle),3,'Z') @ back*far+Vector((0,0,up*far))
        light = _light(scene, 'Subject • '+role, target, scale, (place, watts, tone, size))
        if role == 'Fill':  # A large light mirrored in the eyes hides where people look. Eevee and Cycles each have a setting.
            light.data.specular_factor, light.visible_glossy = 0, False
        light.light_linking.receiver_collection = light.light_linking.blocker_collection = lit
        lights.append(light)
    if max(((p-target).length for p in way.values()), default=0) > .3*scale:    # Someone who walks takes the light along.
        holder = bpy.data.objects.new('Subject • lights', None)
        scene.collection.objects.link(holder)
        frames = list(way)
        for f in frames:
            near = [way[k] for k in range(f-6, f+7) if k in way]
            holder.location = sum(near, Vector())/len(near)-target
            holder.keyframe_insert('location', frame=f)
        for light in lights:
            light.parent = holder
    return lights


def framing_points(*subjects):
    """Collect world coordinates or evaluated Blender object bounds at the current frame."""
    points = []
    graph = None
    for item in subjects:
        if hasattr(item, 'bound_box'):
            if not item.is_evaluated:
                if graph is None:
                    graph = bpy.context.evaluated_depsgraph_get()
                item = item.evaluated_get(graph)
            if item.bound_box is None or all(tuple(v)==(-1,-1,-1) for v in item.bound_box):
                raise ValueError('Supply explicit world points for '+item.name)
            points.extend(item.matrix_world @ Vector(v) for v in item.bound_box)
        else:
            points.append(Vector(item))
    if not points or any(len(p)!=3 or not all(map(isfinite,p)) for p in points):
        raise ValueError('Expected finite 3D points or objects with bounds')
    return points


def compose(scene, subjects, *, azimuth=15., elevation=8., lens=50., margin=.08,
            anchor=(.5,.5), focus=None, fstop=None, activate=True, name='Composition'):
    """Frame a set of world points across arbitrary depths in a new perspective camera.

    The center of the world bounds projects at anchor (bottom left is zero).
    Include anticipated motion extremes to hold the same camera over the action.
    """
    points = framing_points(*subjects)
    x,y = anchor
    if (not 0 <= margin < min(x,y,1-x,1-y) or not -90 < elevation < 90 or
            not 1 <= lens <= 5000 or not isfinite(azimuth) or
            (fstop is not None and (not isfinite(fstop) or fstop <= 0))):
        raise ValueError('Check framing margin, anchor, angle, focal length and aperture')
    center = Vector(tuple((min(axis)+max(axis))*.5 for axis in zip(*points)))
    if focus is None:
        subject = center
    else:
        targets = framing_points(focus)
        subject = sum(targets, Vector((0,0,0))) / len(targets)
    r = scene.render
    aspect = (r.resolution_x*r.pixel_aspect_x)/(r.resolution_y*r.pixel_aspect_y)
    a,e = radians(azimuth),radians(elevation)
    forward = Vector((-sin(a)*cos(e),cos(a)*cos(e),-sin(e)))
    rotation = forward.to_track_quat('-Z','Y')
    local = [rotation.inverted() @ (p-center) for p in points]
    extent = max(p.length for p in local)
    if extent < 1e-6:
        raise ValueError('Include at least two distinct landmarks to define the shot size')
    # Each point constrains camera distance by both edges of the frame.
    distance = max(p.z + max(
        abs(p.x)*lens/36 / ((1-x if p.x>=0 else x)-margin),
        abs(p.y)*lens/36*aspect / ((1-y if p.y>=0 else y)-margin),
        extent*.01) for p in local)
    position = center - forward * distance
    depth = (subject-position).dot(forward)
    if depth <= 0:
        raise ValueError('Focus point is behind the camera')
    data = bpy.data.cameras.new(name)
    cam = bpy.data.objects.new(name, data)
    scene.collection.objects.link(cam)
    cam.location, cam.rotation_euler = position, rotation.to_euler()
    data.sensor_fit, data.sensor_width, data.lens = 'HORIZONTAL', 36., lens
    data.shift_x, data.shift_y = .5-x, (.5-y)/aspect
    data.clip_start = max(1e-6, min(distance-p.z for p in local)*.05)
    data.clip_end = max(100., distance+extent*20)
    data.dof.focus_distance = depth
    if fstop is not None:
        data.dof.use_dof = True
        data.dof.aperture_fstop = fstop
    if activate:
        scene.camera = cam
    return cam

def _pose(cam,target,scale,azimuth,elevation,lens,height,scene,at,roll,fstop):
    if min(scale,lens,height)<=0 or not -90<elevation<90 or fstop is not None and fstop<=0:
        raise ValueError('Use positive scale, lens, height and fstop, and elevation between -90 and 90 degrees.')
    r = scene.render
    aspect = (r.resolution_x*r.pixel_aspect_x)/(r.resolution_y*r.pixel_aspect_y)
    cam.data.sensor_fit = 'HORIZONTAL'
    cam.data.sensor_width = 36
    cam.data.lens = lens
    a,e = radians(azimuth),radians(elevation)
    offset = Vector((sin(a)*cos(e),-cos(a)*cos(e),sin(e)))
    high = height*scale
    distance = high*aspect*lens/36
    turn = (-offset).to_track_quat('-Z','Y') @ Matrix.Rotation(radians(roll),3,'Z').to_quaternion()
    cam.location = Vector(target) + offset*distance - turn @ Vector(((at[0]-.5)*high*aspect,(at[1]-.5)*high,0))
    cam.rotation_euler = turn.to_euler('XYZ',cam.rotation_euler)
    cam.data.dof.focus_distance = distance
    if fstop is not None:
        cam.data.dof.use_dof, cam.data.dof.aperture_fstop = True, fstop
    cam.data.clip_start,cam.data.clip_end = scale*.01,max(200*scale,distance*3)

def camera(scene,target=(0,0,1),scale=1.0,azimuth=15,elevation=8,lens=50,height=2.5,at=(.5,.5),roll=0.,fstop=None):
    """Create and activate an unparented shot camera. The target appears at `at` in the picture, from (0,0) at the bottom left to (1,1) at
    the top right, and height is how many meters fit into the picture from bottom to top at that distance. A head is .23 m tall, so a face
    that fills 60% of the picture needs height .38. With fstop, everything but the target blurs: 1.4 a lot, 5.6 a little."""
    cam = bpy.data.objects.new('Shot', bpy.data.cameras.new('Shot'))
    scene.collection.objects.link(cam)
    scene.camera = cam
    _pose(cam,target,scale,azimuth,elevation,lens,height,scene,at,roll,fstop)
    return cam

def shot(camera,frame,target=(0,0,1),scale=1.0,azimuth=15,elevation=8,lens=50,height=2.5,at=(.5,.5),roll=0.,fstop=None):
    """Key a camera pose at frame. Key another pose for a move. Takes the same settings as camera()."""
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    _pose(camera,target,scale,azimuth,elevation,lens,height,scene,at,roll,fstop)
    for data, paths in ((camera,('location','rotation_euler')), (camera.data,('lens','dof.focus_distance'))):
        for path in paths:
            data.keyframe_insert(data_path=path,frame=frame)
    return camera

def picture_point(camera, x, y, distance=None, floor=None):
    """The world point seen at a place in the picture, from (0,0) at the bottom left to (1,1) at the top right. Say how far from the
    camera it lies, or give the height of a floor it lies on. Uses the camera as it stands on the current frame."""
    if (distance is None) == (floor is None):
        raise ValueError('Give either a distance or a floor')
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    bpy.context.view_layer.update()
    a, b, c, d = camera.data.view_frame(scene=scene)          # Top right, bottom right, bottom left, top left.
    matrix = camera.matrix_world.normalized()
    ray = (matrix.to_3x3() @ (c + (b-c)*x + (d-c)*y)).normalized()
    if distance is None:
        distance = (floor-matrix.translation.z)/ray.z if abs(ray.z) > 1e-6 else -1
        if distance <= 0:
            raise ValueError('The floor is not visible there. Choose a lower place in the picture.')
    return matrix.translation + ray*distance

def travel(camera, first, path, target, turn=0., smooth=True):
    """Move the camera so that the picture travels like a measured one. Path is the one from study.json, or rows of
    (seconds, right, up, closer) counted from the first row: right and up in picture widths, closer .2 for 20% larger.
    Target is what the picture is measured at, usually the subject. The camera slides. With turn=1 it pans and tilts instead."""
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    rows = [tuple(map(float, row)) for row in path]
    if len(rows) < 2 or any(b[0] <= a[0] for a, b in zip(rows, rows[1:])) or not 0 <= turn <= 1:
        raise ValueError('Expected two or more rows with rising times and turn from 0 to 1')
    scene.frame_set(first)
    start = camera.matrix_world.normalized()
    axes = start.to_3x3()
    distance = (Vector(target)-start.translation).dot(-axes.col[2])
    if distance <= 0:
        raise ValueError('The target lies behind the camera')
    corners = camera.data.view_frame(scene=scene)
    wide = (corners[0].x-corners[3].x)/-corners[0].z            # Width of the picture at a distance of 1.
    fps = scene.render.fps/scene.render.fps_base
    camera.rotation_mode = 'QUATERNION'
    for f in range(first, first+round((rows[-1][0]-rows[0][0])*fps)+1):
        t = min(rows[-1][0], rows[0][0]+(f-first)/fps)
        i = max(k for k in range(len(rows)-1) if rows[k][0] <= t)
        now = beats.curve(t, *(rows if smooth else rows[i:i+2]), rest=False)
        right, up, closer = (a-b for a, b in zip(now, rows[0][1:]))
        near = distance*2.718281828**-closer
        side, rise = right*wide*near*(1-turn), up*wide*near*(1-turn)
        camera.location = start.translation + axes @ Vector((side, rise, near-distance))
        camera.rotation_quaternion = (axes @ Matrix.Rotation(-right*wide*turn, 3, 'Y') @ Matrix.Rotation(up*wide*turn, 3, 'X')).to_quaternion()
        for name in ('location','rotation_quaternion'):
            camera.keyframe_insert(name, frame=f)
        camera.data.dof.focus_distance = near
        camera.data.keyframe_insert('dof.focus_distance', frame=f)
    scene.frame_set(first)
    return camera

def track(camera, subject, first, last, offset=(0,0,0), smooth=4, bone=None, **framing):
    """Bake a follow shot. Subject is an object, or a person, whose eyes are followed. Bone names another part, as in Rig.where(). Smooth
    in frames. Offset is world space. Any setting of shot() may change on the way when given as rows of (frame, value):
    height=[(1, 2.4), (60, .8)], at=[(1, .3, .5), (60, .6, .55)]."""
    if last < first or smooth < 0:
        raise ValueError('Expected first <= last and smooth >= 0')
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    frame, subframe = scene.frame_current, scene.frame_subframe
    moving = {k: v for k, v in framing.items() if isinstance(v, (list, tuple)) and v and isinstance(v[0], (list, tuple))}
    path = []
    try:
        for f in range(first,last+1):
            if hasattr(subject, 'where'):
                path.append(subject.where(bone or 'eyes', f) + Vector(offset))
                continue
            scene.frame_set(f)
            matrix = subject.matrix_world
            if bone:
                matrix = matrix @ subject.pose.bones[bone].matrix
            path.append(matrix.translation + Vector(offset))
        for i,point in enumerate(path):
            total, weight = Vector((0,0,0)), 0
            for j in range(max(0,i-smooth),min(len(path),i+smooth+1)):
                w = smooth + 1 - abs(i-j)
                total += w * path[j]
                weight += w
            shot(camera,i+first,target=total/weight,**framing | {k: beats.curve(i+first, *rows, rest=False) for k, rows in moving.items()})
    finally:
        scene.frame_set(frame,subframe=subframe)
    return camera

def fly(camera, thing, path, spin=(0,0,0)):
    """Move an object along places in the picture, such as a rock that falls past the lens or a bird that crosses the sky. Path is rows of
    (frame, x, y, meters from the camera) with x and y from (0,0) at the bottom left. It turns by spin degrees a second about X, Y and Z
    and is hidden before the first row and after the last. Animate the camera first."""
    scene = next((s for s in camera.users_scene if s.camera==camera), camera.users_scene[0])
    rows, frame, fps = [tuple(map(float, row)) for row in path], scene.frame_current, scene.render.fps/scene.render.fps_base
    if any(len(row) != 4 or row[3] <= 0 for row in rows):
        raise ValueError('Expected rows of (frame, x, y, meters from the camera)')
    first, last, still = round(rows[0][0]), round(rows[-1][0]), Vector(thing.rotation_euler)
    try:
        for f in range(first, last+1):
            scene.frame_set(f)
            x, y, away = beats.curve(f, *rows, rest=False)
            thing.location = picture_point(camera, x, y, away)
            thing.rotation_euler = still+Vector([radians(s)*(f-first)/fps for s in spin])
            thing.keyframe_insert('location', frame=f)
            thing.keyframe_insert('rotation_euler', frame=f)
        for f, away in ((min(first, scene.frame_start)-1, True), (first, False), (last+1, True)):
            thing.hide_render = thing.hide_viewport = away
            for name in ('hide_render', 'hide_viewport'):
                thing.keyframe_insert(name, frame=f)
    finally:
        scene.frame_set(frame)
    return thing
