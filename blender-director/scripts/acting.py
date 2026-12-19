"""Editable dialogue and expression shapes for the actors.Human mesh. Import in Blender."""
import array
import math
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import bpy
from mathutils import Vector
import actors

# Each tuple controls jaw opening, rounded lips and horizontal spread.
MOUTHS = {'REST': (0,0,0), 'M': (0,.12,0), 'A': (.94,0,.09),
          'E': (.43,0,.91), 'O': (.84,.83,0), 'U': (.37,1,0)}
CONTROLS = ('jaw', 'round', 'wide', 'left', 'right', 'furrow', 'frown', 'gaze_x', 'gaze_z')
_PREFIX = 'Act • '

class _Regions(actors.Surface):
    """Record the actual semantic sections emitted by the bundled actor generator."""
    def __init__(self):
        super().__init__()
        self.lines, self.eyes = {}, []
        self.chin = None

    def lathe(self, mat, center, profile, *args, **kwargs):
        start = len(self.verts)
        super().lathe(mat,center,profile,*args,**kwargs)
        if start == 0 and self.joint == 'head' and mat == 'skin':
            self.chin = range(len(self.verts))
        elif self.joint == 'eyes' and mat in ('iris','pupil','glint'):
            self.eyes.extend(range(start,len(self.verts)))

    def line(self, mat, p1, p2, p3, r, n=12):
        start = len(self.verts)
        super().line(mat,p1,p2,p3,r,n)
        if self.joint == 'head' and mat in ('hair','liner','lip'):
            role = ('left' if p1[0]>0 else 'right') if mat=='hair' else mat
            count = len(self.verts)-start
            n += 1  # Both endpoints are included.
            if count % n:
                raise ValueError('Incompatible facial rings')
            self.lines[role] = [range(a,a+count//n) for a in range(start,start+count,count//n)]

def _regions(body):
    model = _Regions()
    actors._head(model)
    mesh = body.data
    basis = mesh.shape_keys.reference_key.data if mesh.shape_keys else mesh.vertices
    if (set(model.lines) != {'left','right','liner','lip'} or not model.chin or not model.eyes
            or len(basis)<len(model.verts) or any((basis[i].co-co).length>1e-5
                                                 for i,co in enumerate(model.verts))):
        raise ValueError('Use an unmodified actors.Human head. The facial topology does not match.')
    return model

def _sculpt(keys, model):
    def move(key,i,dx=0,dy=0,dz=0):
        keys[key].data[i].co += Vector((dx,dy,dz))

    for i in model.chin:
        _,y,z = model.verts[i]
        lower = max(0,min(1,(1.525-z)/.047))
        front = max(0,min(1,(.020-y)/.104))
        move('jaw',i,dy=.002*front*lower,dz=-.009*lower*front)
    for role,rings in model.lines.items():
        for k,ring in enumerate(rings):
            t = k/(len(rings)-1)
            center = sum((model.verts[i] for i in ring),Vector((0,0,0))) / len(ring)
            radius = max(abs(model.verts[i].z-center.z) for i in ring)
            for i in ring:
                if role in ('left','right'):
                    sign = 1 if role=='left' else -1
                    move(role,i,dz=.013*(1-.42*t))
                    move('furrow',i,dx=-sign*.005*(1-t),dy=-.0015*(1-t),dz=-.012+.017*t)
                    continue
                u = 2*t-1
                width = max(0,1-u*u)
                vertical = (model.verts[i].z-center.z)/max(1e-7,radius)
                if role=='liner':
                    # Expand the dark inner line into an oval, preserving the upper edge.
                    move('jaw',i,dy=.0013*width*(1-vertical),
                         dz=width**.78*(.0105*vertical-.006)-.004*u*u)
                else:
                    move('jaw',i,dy=.0035*width,dz=-.016*width**.78-.004*u*u)
                move('round',i,dx=-.50*center.x,dy=-.003-.006*u*u,dz=-.010*u*u)
                move('wide',i,dx=.17*center.x,dy=.0018*u*u,dz=.001*u*u)
                move('frown',i,dy=-.001*width,dz=.003*width-.019*u*u)
    for i in model.eyes:
        side = 1 if model.verts[i].x>0 else -1
        move('gaze_x',i,dx=.006,dy=.0022*side)
        move('gaze_z',i,dz=.004)

def _pcm(path):
    """Read 16-bit PCM WAV directly. Use local ffmpeg for other audio encodings."""
    path = Path(bpy.path.abspath(str(path))).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    samples = array.array('h')
    try:
        with wave.open(str(path),'rb') as w:
            if w.getsampwidth()!=2:
                raise wave.Error('Need standard PCM or FFmpeg')
            rate,channels = w.getframerate(),w.getnchannels()
            samples.frombytes(w.readframes(w.getnframes()))
    except (wave.Error,EOFError):
        ffmpeg = shutil.which('ffmpeg') or next((f for f in ('/opt/homebrew/bin/ffmpeg','/usr/local/bin/ffmpeg')
                                               if Path(f).is_file()),None)
        if not ffmpeg:
            raise RuntimeError('Supply 16-bit PCM WAV or install FFmpeg to decode this voice file.')
        rate,channels = 12000,1
        samples.frombytes(subprocess.check_output([ffmpeg,'-v','error','-nostdin','-i',str(path),
                           '-vn','-ar',str(rate),'-ac','1','-f','s16le','pipe:1']))
    if sys.byteorder!='little':
        samples.byteswap()
    if not samples:
        raise ValueError('Empty voice recording')
    return samples,rate,channels

class Face:
    """Instantiate on a new Human or its matching restored body object."""
    def __init__(self, actor):
        body = self.body = getattr(actor, 'body', actor)
        self.scene = getattr(actor, 'scene', bpy.context.scene)
        if (getattr(body,'type',None)!='MESH' or not body.is_editable or not body.data.is_editable
                or body.data.users!=1 or body.mode!='OBJECT'):
            raise ValueError('Expected an editable, single-user Human body in Object mode')
        shape = body.data.shape_keys
        if shape and not shape.use_relative:
            raise ValueError('Face controls require relative shape keys')
        model = _regions(body)
        if shape and any(_PREFIX+k in shape.key_blocks for k in CONTROLS):
            if not all(_PREFIX+k in shape.key_blocks for k in CONTROLS):
                raise ValueError('Partial existing facial controls. Restore the complete rig.')
            self.keys = {k:shape.key_blocks[_PREFIX+k] for k in CONTROLS}
            return
        if not shape:
            body.shape_key_add(name='Basis',from_mix=False)
        self.keys = {k:body.shape_key_add(name=_PREFIX+k,from_mix=False) for k in CONTROLS}
        # Blender may create new relative shape keys at full weight. Leave
        # existing performances untouched by initializing only this new set.
        for key in self.keys.values():
            key.value = 0.0
        for k in ('left','right','gaze_x','gaze_z'):
            self.keys[k].slider_min = -1
        _sculpt(self.keys,model)
        body.data.update()

    def key(self, frame, **controls):
        """Set only named controls, optionally without recording by giving frame=None."""
        for name,v in controls.items():
            if name not in self.keys or not math.isfinite(v) or not self.keys[name].slider_min <= v <= 1:
                raise ValueError(f'Invalid facial control {name} = {v}')
        for name,v in controls.items():
            key=self.keys[name]
            key.value = v
            if frame is not None:
                key.keyframe_insert(data_path='value',frame=frame,group='Acting')
        return self

    def mouth(self, frame, sound, intensity=1):
        """Set the three speech controls from a broad mouth cue."""
        sound=sound.upper()
        if sound not in MOUTHS or not 0<=intensity<=1:
            raise ValueError(f'Choose a cue from {tuple(MOUTHS)} and intensity in 0..1')
        jaw, rounded, wide = MOUTHS[sound]
        return self.key(frame,jaw=jaw*intensity,round=rounded*intensity,wide=wide*intensity)

    def dialogue(self, path, start=1, strength=.85):
        """Bake an isolated vocal track's energy into jaw keys. Return inclusive audio frame span."""
        if not 0<=strength<=1:
            raise ValueError('Use strength in 0..1')
        samples,rate,channels=_pcm(path)
        fps = self.scene.render.fps/self.scene.render.fps_base
        samples_per_frame=rate/fps
        rms=[]
        for i in range(math.ceil(len(samples)/channels/samples_per_frame)):
            window=samples[round(i*samples_per_frame)*channels:round((i+1)*samples_per_frame)*channels]
            rms.append((sum(x*x for x in window)/max(1,len(window)))**.5)
        peak=max(32, sorted(rms)[int(.96*len(rms))])
        value=0
        self.key(start-1,jaw=0)
        for i,power in enumerate(rms):
            target = strength * min(1,max(0,(power/peak-.045)/.955))**.68
            tau=.020 if target>value else .042
            value += (target-value)*(1-math.exp(-1/(fps*tau)))
            self.key(start+i,jaw=value if value>.018 else 0)
        self.key(start+len(rms),jaw=0)
        return start,start+len(rms)-1
