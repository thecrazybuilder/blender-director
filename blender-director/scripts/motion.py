"""World-space FK transfer and humanoid landmarks inside Blender. Distances in scene units."""
import bpy, re
from mathutils import Vector, Quaternion, Matrix
from math import radians

def norm(name):
    n=name.split(':')[-1].lower().replace('mixamorig','')
    return re.sub('[^a-z0-9]','',re.sub(r'^(def|org)[-._]','',n))

def bones(rig, overrides=None):
    """Resolve common Blender, Mixamo and BVH names. Caller may override canonical:actual."""
    aliases={'pelvis':['pelvis','hips','hip','root'],'spine':['spine','lowerback'],
             'chest':['chest','spine2','spine.002','spine1','spine.001','upperback'],
             'neck':['neck','spine.004'],'head':['head','spine.006']}
    for s,side in [('L','Left'),('R','Right')]:
        for key,alts in [('upper_arm',['arm','upperarm']),('forearm',['forearm','lowerarm']),
                         ('hand',['hand','wrist']),('thigh',['upleg','upperleg','thigh']),
                         ('shin',['leg','lowerleg','shin','calf']),('foot',['foot','ankle']),
                         ('toe',['toebase','toe']),('shoulder',['shoulder','clavicle'])]:
            made={'upper_arm':'arm.%s upper','forearm':'arm.%s lower','hand':'arm.%s hand','thigh':'leg.%s thigh','shin':'leg.%s shin','foot':'leg.%s foot'}.get(key)
            aliases[key+'.'+s]=[key+'.'+s]+([made%s] if made else [])+[a+b for alt in alts for a,b in [(side,alt),(s,alt),(alt,s),(alt,side)]]
    index={norm(b.name):b.name for b in rig.data.bones}
    found={}
    for key,choices in aliases.items():
        for name in choices:
            if norm(name) in index:
                found[key]=index[norm(name)]
                break
    found.update(overrides or {})
    for n in found.values():
        if n not in rig.data.bones:raise ValueError(f'Missing {n} on {rig.name}')
    return found

def retarget(source, target, first, last, *, source_map=None, target_map=None,
             reference=None, yaw=0, scale=None, start=None, root_motion=True):
    """Bake motion onto an unused FK armature. Source reference is an optional matching rest pose frame.
    Yaw = rotation in radians mapping source facing to target facing. Returns transferred roles."""
    if source==target or source.type!='ARMATURE' or target.type!='ARMATURE' or first>last:
        raise ValueError('Supply separate armatures and a valid source interval')
    if target.animation_data and (target.animation_data.action or len(target.animation_data.nla_tracks)):
        raise ValueError('Choose a fresh target or duplicate and separate its animation first')
    sc=bpy.context.scene
    sm,tm=bones(source,source_map),bones(target,target_map)
    common=sorted(sm.keys() & tm.keys(),key=lambda k:len(target.data.bones[tm[k]].parent_recursive))
    if 'pelvis' not in common or len(common)<4:raise ValueError(f'Insufficient landmarks. Source {sm}, target {tm}')
    if len({tm[k] for k in common})!=len(common):raise ValueError('Each role needs a distinct FK bone')
    active=[tm[k] for k in common if any(not c.mute and c.influence>0 for c in target.pose.bones[tm[k]].constraints)]
    if active:raise ValueError('Use an unconstrained FK target. Constrained bones '+str(active))
    if scale is None:
        legs=next(([x+s for x in ('thigh','shin')] for s in ('.L','.R') if 'thigh'+s in common and 'shin'+s in common),None)
        def size(r,m):
            if not legs:return 1
            return sum((r.matrix_world.to_3x3()@(r.data.bones[m[b]].tail_local-r.data.bones[m[b]].head_local)).length for b in legs)
        scale=size(target,tm)/size(source,sm)
    def sample():
        ev=source.evaluated_get(bpy.context.evaluated_depsgraph_get())
        return {k:ev.matrix_world@ev.pose.bones[sm[k]].matrix for k in common}
    prev=sc.frame_current
    sc.frame_set(first)
    home=sample()['pelvis'].translation
    if reference is None:rest={k:source.matrix_world@source.data.bones[sm[k]].matrix_local for k in common}
    else:
        sc.frame_set(reference)
        rest=sample()
    dst=target.matrix_world.copy()
    facing=Quaternion((0,0,1),yaw)
    corrections={k:rest[k].to_quaternion().inverted()@facing.inverted()@dst.to_quaternion()@target.data.bones[tm[k]].matrix_local.to_quaternion() for k in common}
    keys={}
    target.animation_data_create()
    target.animation_data.action=bpy.data.actions.new('Performance • '+source.name)
    for bone in target.pose.bones:
        if not bone.constraints:bone.matrix_basis=Matrix.Identity(4)  # Constrained helpers keep their setup.
    for f in range(first,last+1):
        sc.frame_set(f)
        data=sample()
        frame=(first if start is None else start)+f-first
        # Construct transforms parent first in armature space. Keep local offsets and limb lengths.
        matrices={}
        def base(b):
            if b.name in matrices:return matrices[b.name]
            if b.parent:
                return base(b.parent)@b.parent.matrix_local.inverted()@b.matrix_local
            return b.matrix_local.copy()
        for k in common:
            bone=target.pose.bones[tm[k]]
            initial=base(bone.bone)
            q=dst.to_quaternion().inverted()@facing@data[k].to_quaternion()@corrections[k]
            local=initial.to_quaternion().inverted()@q
            if k in keys and local.dot(keys[k])<0:local.negate()
            keys[k]=local.copy()
            bone.rotation_mode='QUATERNION'
            bone.rotation_quaternion=local
            bone.keyframe_insert(data_path='rotation_quaternion',frame=frame,group=bone.name)
            if k=='pelvis' and root_motion:
                delta=facing@(data[k].translation-home)*scale
                bone.location=(dst@initial).inverted().to_3x3()@delta
                bone.keyframe_insert(data_path='location',frame=frame,group=bone.name)
            matrices[bone.name]=initial@bone.matrix_basis
    sc.frame_set(prev)
    return common

def plant(rig, side, first, last, *, anchor=None, ground=None, blend=3, mapping=None):
    """Pin a foot over an explicit interval by solving two FK joints per frame. Use on a baked working take."""
    from actors import solve_ik
    roles=bones(rig,mapping)
    upper,lower,ankle=(rig.pose.bones[roles[p+'.'+side]] for p in ('thigh','shin','foot'))
    if lower.parent!=upper or ankle.parent!=lower or any(b.constraints for b in (upper,lower,ankle)):
        raise ValueError('Plant needs direct thigh -> shin -> foot FK bones, with no constraints')
    if last<first or blend<0:raise ValueError('Invalid range')
    sc=bpy.context.scene
    prev=sc.frame_current
    sc.frame_set(first)
    fixed=Vector(anchor) if anchor is not None else rig.matrix_world@ankle.head
    if ground is not None: fixed.z=ground
    misses={}
    poses=[]
    for f in range(max(sc.frame_start,first-blend),min(sc.frame_end,last+blend)+1):
        sc.frame_set(f)
        poses.append((f,rig.matrix_world.inverted()@fixed,upper.matrix.copy(),lower.matrix.copy(),ankle.matrix.copy()))
    for f,goal,a,b,c in poses:
        sc.frame_set(f)
        t=1-max(0,first-f,f-last)/(blend+1)
        wanted=c.translation.lerp(goal,t*t*(3-2*t))
        knee,foot=solve_ik(a.translation,wanted,b.translation-a.translation,upper.length,lower.length)
        if (foot-wanted).length>.001:misses[f]=round((foot-wanted).length,4)
        for ob,m,v in ((upper,a,knee-a.translation),(lower,b,foot-knee),(ankle,c,None)):
            prior=ob.matrix_basis.to_quaternion()
            q=m.to_quaternion()
            if v is not None:q=(q@Vector((0,1,0))).rotation_difference(v.normalized())@q
            ob.rotation_mode='QUATERNION'
            ob.matrix=Matrix.LocRotScale(ob.head.copy(),q,Vector((1,1,1)))
            if ob.rotation_quaternion.dot(prior)<0:ob.rotation_quaternion.negate()
            ob.keyframe_insert(data_path='rotation_quaternion',frame=f,group=ob.name)
            bpy.context.view_layer.update()
    sc.frame_set(prev)
    return misses
