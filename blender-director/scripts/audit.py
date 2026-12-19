"""Evaluate a saved shot in background Blender. Never saves the .blend."""
from pathlib import Path
import sys, json, argparse, subprocess, tempfile, math, os
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from director import require_blender

def inspect(blend, first=None, last=None, rules=None, step=1, timeout=None):
    with tempfile.TemporaryDirectory() as tmp:
        report=Path(tmp)/'result.json'
        params=dict(blend=str(Path(blend).resolve()),first=first,last=last,rules=rules or {},step=step,report=str(report))
        p=Path(tmp)/'params.json'
        p.write_text(json.dumps(params))
        res=subprocess.run([require_blender(),'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',str(Path(__file__).resolve()),'--',str(p)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=timeout)
        if res.returncode or not report.exists():raise RuntimeError('Blender inspection failed\n'+res.stdout[-2500:])
        return json.loads(report.read_text())

def evaluate(blend, first,last,rules,step,report):
    import bpy, motion, composition, performance, reference_motion
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from bpy_extras.object_utils import world_to_camera_view
    bpy.ops.wm.open_mainfile(filepath=blend,load_ui=False,use_scripts=False)
    sc=bpy.context.scene
    first=sc.frame_start if first is None else first
    last=sc.frame_end if last is None else last
    if not sc.frame_start<=first<=last<=sc.frame_end or step<1:raise ValueError('Check the frame range')
    fps=sc.render.fps/sc.render.fps_base
    rigs=[o for o in sc.objects if o.type=='ARMATURE' and not o.hide_render]
    mapped={o.name:motion.bones(o,rules.get('mapping',{}).get(o.name)) for o in rigs}
    out=dict(scene=sc.name,start=first,end=last,fps=fps,step=step,camera=sc.camera.name if sc.camera else None,
             rig_count=len(rigs),rigs=mapped,objects=len(sc.objects),markers=[(m.frame,m.name) for m in sc.timeline_markers],
             missing=[str(p) for p in bpy.utils.blend_paths(absolute=True,packed=False) if p and not Path(p).exists()][:30],
             scripts_disabled=bool(bpy.app.autoexec_fail),peaks={},checks=[],warnings=[])
    peaks=out['peaks']
    def high(name,value,frame):
        if name not in peaks or peaks[name][0]<value:peaks[name]=(round(value,6),frame)
    def trigger(key,val,limit,fr):
        high(key,val,fr)
        if val>limit:
            rec=alerts.setdefault(key,dict(measure=key,limit=limit,count=0,first=fr,last=fr))
            rec.update(last=fr,count=rec['count']+1)
    checks=rules.get('checks',[])
    screen={}
    travel={}
    guides={}
    endpoints=set()
    for i,c in enumerate(checks):
        if c['type'] in composition.TYPES:
            cuts=list(rules.get('cuts',[]))+[marker.frame for marker in sc.timeline_markers if marker.camera]
            screen[i]=composition.Check(c,cuts)
        elif c['type'] in ('motion','reference'):
            if not isinstance(c.get('landmarks'),dict) or not c['landmarks']:
                raise ValueError('A motion check needs named landmarks')
            travel[i]=[]
            lo,hi=c.get('range',[first,last])
            endpoints.update((lo,hi))
            if c['type']=='reference':
                opts={k:c[k] for k in ('speed','axes','mirror','stabilize') if k in c}
                guides[i]=reference_motion.Guide(c['track'],fps=fps,start=lo,scale=c['scale'],**opts)
                if lo>=hi or hi>guides[i].end+1e-6:
                    raise ValueError('Choose at least two frames within the reference duration')
        elif c['type'] not in ('contact','plant','overlap','in_frame'):
            raise ValueError('Unknown test '+str(c['type']))
        lo,hi=c.get('range',[first,last])
        if lo>hi or lo<first or hi>last:raise ValueError('Rule range must be inside the inspected interval')
        out['checks'].append(dict(type=c['type'],sampled=0,worst=None,frame=None,failed=0))
    old={};alerts={};pins={}
    m=sc.unit_settings.scale_length or 1
    frames=sorted(set(range(first,last+1,step)) | endpoints | {last})
    for fr in frames:
        sc.frame_set(fr)
        dg=bpy.context.evaluated_depsgraph_get()
        memo={};meshes={};views={}
        def obj(n):
            if n not in memo:memo[n]=sc.objects[n].evaluated_get(dg)
            return memo[n]
        def point(d):
            if isinstance(d,list):return Vector(d)
            ob=obj(d['object'])
            M=ob.matrix_world
            if 'bone' in d:
                b=ob.pose.bones[d['bone']]
                M=M@b.matrix
                v=Vector((0,b.length if d.get('tip') else 0,0))
            else:v=Vector((0,0,0))
            return M@(v+Vector(d.get('offset',(0,0,0))))
        def points(spec):
            if isinstance(spec,dict) and spec.get('bounds'):
                if set(spec)!={'object','bounds'}:
                    raise ValueError('Use bounds with an object name alone')
                ob=obj(spec['object'])
                corners=ob.bound_box
                if corners is None or all(tuple(p)==(-1,-1,-1) for p in corners):
                    raise ValueError('No usable bounds on '+ob.name)
                return [ob.matrix_world@Vector(p) for p in corners]
            if isinstance(spec,dict) and 'offsets' in spec:
                if 'offset' in spec:raise ValueError('Choose offset or offsets')
                return [point(dict(spec,offset=p)) for p in spec['offsets']]
            if isinstance(spec,list) and spec and isinstance(spec[0],(list,dict)):
                return [point(p) for p in spec]
            return [point(spec)]
        def bvh(name):
            if name not in meshes:
                ob=obj(name)
                if ob.type!='MESH':raise ValueError('Need meshes for overlap')
                mesh=ob.data
                meshes[name]=BVHTree.FromPolygons([ob.matrix_world@v.co for v in mesh.vertices],[p.vertices[:] for p in mesh.polygons])
            return meshes[name]
        for rig in rigs:
            ro=obj(rig.name)
            for role,name in mapped[rig.name].items():
                bone=ro.pose.bones[name]
                mat=ro.matrix_world@bone.matrix
                key=f'{rig.name}/{role}'
                if not all(math.isfinite(v) for row in mat for v in row):raise ValueError(f'Nonfinite transform {fr} {key}')
                q=mat.to_quaternion()
                p=mat.translation
                if key in old:
                    prev,pp,pq=old[key]
                    dt=(fr-prev)/fps
                    speed=(p-pp).length*m/dt
                    omega=math.degrees(2*math.acos(min(1,abs(q.normalized().dot(pq.normalized())))))/dt
                    high(key+' m/s',speed,fr)
                    trigger(key+' deg/s',omega,rules.get('max_dps',1200),fr)
                    if role.startswith('foot') and 'Sole height' in rig:
                        sole=rig['Sole height']
                        floor=rules.get('floor',0)
                        if abs(pp.z-sole-floor)*m<.006 and abs(p.z-sole-floor)*m<.006:
                            trigger(key+' grounded horizontal m/s',(pp.xy-p.xy).length*m/dt,rules.get('slide_mps',.12),fr)
                        trigger(key+' ankle below rest m',max(0,sole+floor-p.z)*m,.012,fr)
                old[key]=(fr,p.copy(),q.copy())
                if role.startswith(('forearm','shin')) and bone.parent:
                    a=ro.matrix_world.to_3x3()@bone.parent.vector
                    b=ro.matrix_world.to_3x3()@bone.vector
                    trigger(key+' flexion deg',math.degrees(a.angle(b,0)),165,fr)
        for i,c in enumerate(checks):
            lo,hi=c.get('range',[first,last])
            if fr<lo or fr>hi:continue
            typ=c['type']
            if i in travel:
                travel[i].append((fr, {name:tuple(point(spec)*m)
                                       for name,spec in c['landmarks'].items()}))
                continue
            if i in screen:
                name=c.get('camera') or (sc.camera.name if sc.camera else None)
                if not name:raise ValueError('Camera required for '+typ)
                if name not in views:
                    views[name]=composition.blender_view(sc,obj(name))
                a=points(c['a'])
                b=points(c['b']) if typ!='framing' else None
                screen[i].sample(fr,name,views[name],a,b)
                continue
            if typ=='overlap':v=len(bvh(c['a']).overlap(bvh(c['b'])))
            elif typ=='contact':v=(point(c['a'])-point(c['b'])).length*m
            elif typ=='plant':
                pt=point(c['a'])
                v=(pt-pins.setdefault(i,pt)).length*m
            else:
                if not sc.camera:raise ValueError('Camera required for in_frame')
                x,y,z=world_to_camera_view(sc,sc.camera,point(c['a']))
                v=1 if z<=0 or min(x,y,1-x,1-y)<c.get('margin',.03) else 0
            rec=out['checks'][i]
            rec['sampled']+=1
            if rec['worst'] is None or v>rec['worst']:rec.update(worst=round(v,6),frame=fr)
            if v>c.get('limit',.015 if typ in ('contact','plant') else 0):rec['failed']+=1
    for i,check in screen.items():out['checks'][i]=check.result()
    for i,samples in travel.items():
        rule=checks[i]
        if i in guides:
            result=guides[i].compare(samples,tolerance=rule['tolerance'],gains=rule.get('gains'))
            worst=max(result['landmarks'].values(),key=lambda r:r['worst_m'])
            out['checks'][i].update(sampled=len(samples),failed=len(result['failed']),
                                     worst=worst['worst_m'],frame=worst['frame'],reference=result)
            continue
        opts={k:rule[k] for k in ('direction','min_travel','measure') if k in rule}
        result=performance.review_motion(samples,**opts)
        # Count failed landmarks rather than frames. These rules compare a whole interval.
        out['checks'][i].update(sampled=len(samples), failed=len(result['failed']), motion=result)
    if any(c['sampled']==0 for c in out['checks']):raise ValueError('No samples inside a requested rule interval. Reduce step.')
    out['warnings']=list(alerts.values())
    out['samples']=len(frames)
    Path(report).write_text(json.dumps(out,allow_nan=False))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('blend')
    p.add_argument('--range',nargs=2,type=int)
    p.add_argument('--step',type=int,default=1)
    p.add_argument('--rules',type=Path)
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    out=inspect(a.blend,*(a.range or [None,None]),rules=json.loads(a.rules.read_text()) if a.rules else {},step=a.step)
    if a.out:
        with a.out.open('x') as fp:json.dump(out,fp,indent=2)
    print(json.dumps({k:v for k,v in out.items() if not a.out or k not in ('peaks','markers','rigs')},indent=2))
    if any(c['failed'] for c in out['checks']):raise SystemExit(1)
if __name__=='__main__':
    if 'bpy' in sys.modules and '--' in sys.argv:evaluate(**json.loads(Path(sys.argv[sys.argv.index('--')+1]).read_text()))
    else:main()
