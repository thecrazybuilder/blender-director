"""Run inside Blender on locally authored stage scripts. Each shot starts clean."""
import bpy, sys, json, runpy, os
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from director import load, save, digest
cfg=load(Path(sys.argv[sys.argv.index('--')+1]))
root=Path(cfg['root'])
sys.path.append(str(root))
os.environ['BLENDER_DIRECTOR_KEPT']=str(root/'cache'/'kept')     # Characters are calculated once per film. See kept.py.
for job in cfg['jobs']:
    shot=job['shot']
    film=json.loads(json.dumps(cfg['film']))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version=0
    scene=bpy.context.scene
    scene.name=shot['id']
    r=scene.render
    r.resolution_x,r.resolution_y=film['width'],film['height']
    r.resolution_percentage=100
    scene.frame_start=shot['start']
    scene.frame_end=shot['start']+shot['frames']-1
    r.fps,r.fps_base=film['fps'],1
    r.engine='BLENDER_EEVEE'
    scene.eevee.taa_render_samples=16
    r.filepath='//'+shot['id']+'-'
    scene['Shot']=shot['id']
    if 'offset' in shot:scene['Cut in']=shot['offset']/r.fps
    scene['Direction']=shot.get('action','')
    scene['Art direction']=shot['style']
    scene.timeline_markers.new('Cut '+shot['id'],frame=scene.frame_start)
    os.chdir(root)
    stage=runpy.run_path(str(root/shot.get('script','stage.py')))
    stage['build'](scene,shot,film)
    if film.get('engine'):
        import looks
        # Quality that the stage has chosen for this renderer stays. Blender's own default would take minutes per frame.
        if not (film['engine']=='cycles'==r.engine.lower() and scene.cycles.samples!=4096):looks.engine(scene,film['engine'])
    elif any(ob.type=='CURVES' for ob in scene.objects):
        import looks
        if looks.engine_for_hair(scene):print('Rendering',shot['id'],'with Cycles, because Eevee is slow for hair without a graphics card.')
    if bpy.context.scene!=scene or not scene.camera:raise ValueError('Stage must leave the current scene active and set a camera.')
    if (scene.frame_start,scene.frame_end,r.fps,r.fps_base)!=(shot['start'],shot['start']+shot['frames']-1,film['fps'],1):raise ValueError('Stage changed shot timebase.')
    scene.frame_set(scene.frame_start)
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                space=area.spaces.active
                space.region_3d.view_perspective='CAMERA'
                space.overlay.show_overlays=False
                space.shading.color_type='MATERIAL'
    # Keep pictures inside the film linked by relative path, so the project can move to another folder or computer.
    for image in bpy.data.images:
        path=Path(image.filepath)
        if not image.library and not image.packed_file and path.is_absolute() and path.is_relative_to(root):
            image.filepath='//../'+path.relative_to(root).as_posix()
    out=root/'scenes'/(shot['id']+'.blend')
    tmp=Path(sys.argv[sys.argv.index('--')+1]).parent/out.name
    # Save into same depth to preserve // relative paths when moving to scenes.
    if 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(tmp),compress=True):raise RuntimeError('Blender save failed')
    tmp.replace(out)
    save(out.with_suffix('.json'),dict(recipe=job['recipe'],sha256=digest(out),builder=cfg['builder']))
    print('BUILT',out,flush=True)
