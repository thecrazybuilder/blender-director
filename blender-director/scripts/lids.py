"""Bake closed eyelid silhouettes for the Blender Director actor at integer frames."""
import bpy, actors
from math import sin, pi, sqrt

def close(rig, body, scene, threshold=.22):
    """Replace fully compressed eyes with curved eyelid edges. Run once after performance keys."""
    ad=rig.animation_data
    if ad is None or not ad.action:raise ValueError('Key the performance first')
    curves=[]
    for layer in ad.action.layers:
        for strip in layer.strips:
            bag=strip.channelbag(ad.action_slot)
            if bag:
                curves.extend(fc for fc in bag.fcurves if fc.data_path=='pose.bones["eyes"].scale' and fc.array_index==1)
    if len(curves)!=1:raise ValueError('Expected one baked eye-scale channel')
    frames=set(f for f in range(scene.frame_start,scene.frame_end+1) if curves[0].evaluate(f)<threshold)
    if not frames:return []
    if not body.data.shape_keys:body.shape_key_add(name='Basis')
    if 'Act • Close lids' in body.data.shape_keys.key_blocks:raise ValueError('Lids already applied')
    eye_group=body.vertex_groups['eyes'].index
    key=body.shape_key_add(name='Act • Close lids',from_mix=False)
    for v in body.data.vertices:
        if any(link.group==eye_group for link in v.groups):
            key.data[v.index].co.y+=.065
    g=actors.Surface()
    g.use('head')
    for sign in (-1,1):
        path=[];thickness=[]
        for i in range(19):
            t=i/18
            x=sign*(.021+.058*t)
            path.append((x,-.0021-.122*sqrt(1-(x/.118)**2),1.592-.005*sin(t*pi)+.0025*t))
            thickness.append(.00055+.00175*sin(t*pi)**.62)
        g.hose('liner',path,thickness,n=9)
    mesh=bpy.data.meshes.new('Lid curves')
    mesh.from_pydata(g.verts,[],g.faces)
    mesh.update()
    obj=bpy.data.objects.new(rig.name+' • eyelids',mesh)
    body.users_collection[0].objects.link(obj)
    obj.parent=rig
    mesh.materials.append(next(m for m in body.data.materials if m.name.endswith(' | liner')))
    mesh.polygons.foreach_set('use_smooth',[True]*len(mesh.polygons))
    obj.vertex_groups.new(name='head').add(list(range(len(mesh.vertices))),1.0,'REPLACE')
    obj.modifiers.new('Follow head','ARMATURE').object=rig
    obj.shape_key_add(name='Basis')
    open_key=obj.shape_key_add(name='Eyes open',from_mix=False)
    for pt in open_key.data:pt.co.y+=.058
    # Keep the closed contour inside the head on open frames.
    for f in sorted({scene.frame_start,scene.frame_end}|{x+d for x in frames for d in (-1,0,1)}):
        key.value=float(f in frames)
        open_key.value=1-key.value
        for k in (key,open_key):k.keyframe_insert('value',frame=f,group='Blink')
    scene.frame_set(scene.frame_start)
    return sorted(frames)
