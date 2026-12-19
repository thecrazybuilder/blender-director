"""Build this original dialogue scene in Blender 5.2 from the supplied voice stems."""
import bpy,sys,os,time
from pathlib import Path
from mathutils import Vector as V
here=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path[:0]=[str(here),str(here.parent.parent/'blender-director'/'scripts'),str(Path.home()/'.codex/skills/blender-director/scripts')]
import actors,acting,performance,station,sound,lids
if (here/'Until Monday.blend').exists():raise FileExistsError('Move your existing take to a safe location before building a fresh one.')
start=time.monotonic()
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.name='Until Monday'
s.frame_start,s.frame_end=1,240
s.render.fps=24
s.render.fps_base=1
s.render.engine='BLENDER_EEVEE'
s.eevee.taa_render_samples=10
s.eevee.shadow_ray_count=3
s.view_settings.exposure=-.42
s.render.resolution_percentage=100;s.render.resolution_x=1024;s.render.resolution_y=576
s.render.filepath='//Until-Monday-'
s.render.use_motion_blur=False
s.view_settings.view_transform='AgX'
s.view_settings.look='AgX - Medium High Contrast'
s.world=bpy.data.worlds.new('After the train')
s.world.color=(.085,.134,.245)
station.build(s)
a,b=performance.perform(s)
for actor in (a,b):
    lids.close(actor.rig,actor.body,s)
def area(name,pos,target,power,tint,size):
    lamp=bpy.data.lights.new(name,'AREA')
    lamp.energy=power*.83
    lamp.shape='DISK';lamp.size=size;lamp.color=tint
    o=bpy.data.objects.new(name,lamp)
    s.collection.objects.link(o)
    o.location=pos;o.rotation_euler=(V(target)-V(pos)).to_track_quat('-Z','Y').to_euler()
    return o
area('Brass pendant',(-.26,-1.30,3.12),(0,0,1.33),188,(1,.69,.43),2.1)
area('Cool evening sky',(-.4,-3.5,1.75),(0,0,1.52),76,(.45,.69,1),3.8)
area('Mountainside',(.43,1.2,2.97),(.10,0,1.46),274,(.39,.67,1),2.3)
area('Clock bounce',(.21,-.76,1.52),(-.4,.26,1.45),26,(1,.78,.59),1.2)
area('Lantern L',(-1.96,.32,2),(-.7,.05,1.48),74,(1,.49,.21),1.33)
area('Lantern R',(1.98,.39,2),(.78,.04,1.39),66,(1,.51,.21),1.28)
train=area('Passing windows',(-.5,-2,1.6),(.0,0,1.45),80,(1.,.64,.36),1.6)
for f,power in [(1,80),(4,42),(7,55),(13,12),(17,24),(24,0)]:
    train.data.energy=power;train.data.keyframe_insert('energy',frame=f)
def shot(i,name,f,end,pos,aim,lens,push=0,vertical=0):
    c=bpy.data.cameras.new(name); cam=bpy.data.objects.new(str(i)+'  '+name,c);s.collection.objects.link(cam)
    c.lens=lens
    c.dof.use_dof=True
    c.dof.aperture_fstop=4.6 if i>1 else 6
    c.dof.aperture_blades=8
    for fr,k in [(f,0),(end,1)]:
        target=V(aim)+V((0,0,k*vertical))
        cam.location=V(pos).lerp(V(aim),k*push)
        cam.rotation_euler=(target-cam.location).to_track_quat('-Z','Y').to_euler()
        c.dof.focus_distance=(target-cam.location).length-.095
        cam.keyframe_insert('location',frame=fr)
        cam.keyframe_insert('rotation_euler',frame=fr)
        c.dof.keyframe_insert('focus_distance',frame=fr)
    s.timeline_markers.new(name,frame=f).camera=cam
    return cam
s.camera=shot(1,'The last train',1,46,(0,-4.8,1.54),(0,0,1.26),45,.028)
shot(2,'I know',47,89,(-1.13,-1.47,1.69),(.639,0,1.584),56,.035,.008)
shot(3,'Until Monday',90,155,(1.12,-1.40,1.595),(-.634,-.05,1.487),46,.041,.005)
shot(4,'Counting on it',156,204,(-1.09,-1.49,1.66),(.666,-.06,1.643),74,.042,-.012)
shot(5,'She understands',205,240,(1.08,-1.49,1.61),(-.658,-.078,1.573),72,.044,-.012)
sound.cue(s,here/'dialogue.wav',1)
s['Scene']='Two friends on the platform after the last train. Original 10-second dialogue test.'
s['Speech']='Mira • Samantha | Rowan • Daniel. Local synthetic scratch voices, manual vowel shapes over vocal amplitude.'
s['Edit']='Five cameras, one performance. All motion, shape keys, gaze and audio continue through camera cuts.'
for scr in bpy.data.screens:
    for ar in scr.areas:
        if ar.type=='VIEW_3D':
            sp=ar.spaces.active;sp.region_3d.view_perspective='CAMERA';sp.overlay.show_overlays=False;sp.shading.color_type='MATERIAL'
s.frame_set(1)
path=here/'Until Monday.blend'
bpy.context.preferences.filepaths.save_version=0
bpy.ops.wm.save_as_mainfile(filepath=str(path),compress=True)
print('BUILD_SECONDS',time.monotonic()-start,flush=True)
if '--' in sys.argv:
    s.render.resolution_percentage=70;s.eevee.taa_render_samples=4
    s.render.use_sequencer=False
    for f in sys.argv[sys.argv.index('--')+1:]:
        s.frame_set(int(f));print('CAM',f,s.camera.name,flush=True)
        s.render.filepath=str(here/(f+'.png'))
        bpy.ops.render.render(write_still=True)
