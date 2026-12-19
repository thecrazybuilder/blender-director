"""Check the five shots, screen directions and acting channels from the saved take."""
from pathlib import Path
import sys, math, json, bpy
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view
p=Path(__file__).resolve().parent
bpy.ops.wm.open_mainfile(filepath=str(p/'Until Monday.blend'),load_ui=False,use_scripts=False)
s=bpy.context.scene
ranges=[1,47,90,156,205]
assert s.frame_end==240 and s.render.fps==24
assert [m.frame for m in sorted(s.timeline_markers,key=lambda m:m.frame)]==ranges
assert len(s.sequence_editor.strips)==1 and s.sequence_editor.strips[0].sound.packed_file
markers=[m.camera for m in sorted(s.timeline_markers,key=lambda m:m.frame)]
report={}
states={}
for name in ('Mira','Rowan'):
    ob=s.objects[name+' • rig']
    body=s.objects[name+' • skin and costume']
    states[name]={'ob':ob,'shape':body.data.shape_keys.key_blocks,'foot':{},'pts':{},'deltas':{},'samples':{}}
def rec(state,key,x):
    state['samples'].setdefault(key,[]).append(x)
for f in range(1,241):
    s.frame_set(f)
    i=sum(f>=k for k in ranges)-1
    assert s.camera==markers[i] and s.camera.location.y<0
    for j,(name,st) in enumerate(states.items()):
        rig=st['ob']
        pose=rig.pose.bones
        W=rig.matrix_world
        face=st['shape']
        closed=float(pose['eyes'].scale.y<.22)
        contours=s.objects[rig.name+' • eyelids'].data.shape_keys.key_blocks
        assert abs(face['Act • Close lids'].value-closed)<.001,(name,f)
        assert abs(contours['Eyes open'].value-(1-closed))<.001,(name,f)
        for side in ('L','R'):
            anchor=W@pose['foot.'+side].head
            initial=st['foot'].setdefault(side,anchor)
            rec(st,'foot '+side+' drift mm',1000*(anchor-initial).length)
            m=pose['chest'].matrix.inverted()@pose['upper_arm.'+side].head
            rec(st,'shoulder '+side+' height mm',1000*m.y)
        head=pose['head']
        for label in ('left','right','frown','jaw','gaze_x','gaze_z'):
            rec(st,label,face['Act • '+label].value)
        rec(st,'blink',1-pose['eyes'].scale.y)
        vec=(W@pose['chest'].matrix@pose['chest'].bone.matrix_local.inverted()).to_3x3()@Vector((0,-1,0))
        rec(st,'chest yaw degrees',math.degrees(math.atan2(vec.x,-vec.y)))
        for part in ('head','chest','hand.L','hand.R','pelvis'):
            pos=W@pose[part].head
            q=(W@pose[part].matrix).to_quaternion()
            if f>1:
                old,prev=st['pts'][part]
                st['deltas'].setdefault(part,[]).append([round((old-pos).length*1000,4),round(math.degrees(2*math.acos(min(1,abs(q.dot(prev))))),4)])
            st['pts'][part]=(pos,q)
        if i==0 or j==(i%2):
            for point in ('eyes','mouth'):
                rest=Vector((0,-.119,1.594 if point=='eyes' else 1.511))
                pos=W@head.matrix@head.bone.matrix_local.inverted()@rest
                ndc=world_to_camera_view(s,s.camera,pos)
                assert ndc.z>0 and .03<ndc.y<.97 and .03<ndc.x<.97,(name,point,f,tuple(ndc))
                if point=='eyes':
                    rec(st,'eyes x',ndc.x)
                    rec(st,'eyes y',ndc.y)
                    if i==0:assert (ndc.x<.5)==(j==0)
        if f in (1,46,47,89,90,155,156,204,205,214,220,234,240):
            st.setdefault('readings',{})[f]={k:round(st['samples'][k][-1],3) for k in ('frown','left','right','jaw','blink','gaze_x','gaze_z')}
for name,st in states.items():
    spans=[(17,44),(101,149)] if name=='Mira' else [(67,84),(174,211)]
    silent=max(v for f,v in enumerate(st['samples']['jaw'],1) if not any(a-2<=f<=b+1 for a,b in spans))
    assert silent<.015
    delta={k:dict(max_at_cuts=[max(v[i-2][j] for i in ranges[1:]) for j in (0,1)],max_any_frame=[max(u[j] for u in v) for j in (0,1)]) for k,v in st['deltas'].items()}
    report[name]=dict(ranges={k:[round(min(v),5),round(max(v),5)] for k,v in st['samples'].items()},
                     max_distance_mm_and_rotation_deg=delta,
                     silent_jaw_peak=silent,
                     jaw_peak_by_line=[round(max(st['samples']['jaw'][a-1:b]),4) for a,b in spans],
                     samples=st['readings'])
    assert max(st['samples']['blink'])>.9
    assert max(st['samples']['foot L drift mm']+st['samples']['foot R drift mm'])<1
    print(name,report[name]['ranges'],delta,flush=True)
(p/'continuity.json').write_text(json.dumps(report,indent=2))
print('PASS • 240 frames, 5 cameras, 2 people, 4 lines',flush=True)
