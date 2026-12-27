"""Shot planner, selective builds and restartable film assembly. Python 3.10+."""
from pathlib import Path
import argparse, ast, math, subprocess, json, os, sys, tempfile, shutil, re, hashlib, platform
from functools import lru_cache

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import grade, media
GENERATED = {'scenes','cache','progress','deliveries'}
STYLES = ('cinematic','cel','clay','ink','neon','realistic','custom')
def add_homebrew():
    """Desktop apps on macOS often start without Homebrew's folders on PATH."""
    if sys.platform!='darwin':return
    path=os.environ.get('PATH','').split(os.pathsep)
    os.environ['PATH']=os.pathsep.join([*filter(None,path),*(p for p in ('/opt/homebrew/bin','/usr/local/bin') if p not in path)])

def blender_binary():
    custom=os.getenv('BLENDER_BIN')
    if custom:return os.path.expanduser(custom)
    found=shutil.which('blender')
    if found:return found
    if sys.platform=='darwin':return '/Applications/Blender.app/Contents/MacOS/Blender'
    if sys.platform=='win32':  # The Windows installer does not add Blender to PATH.
        installed=Path(os.getenv('ProgramFiles',r'C:\Program Files')).glob('Blender Foundation/Blender */blender.exe')
        newest=max(installed,key=lambda p:[int(n) for n in re.findall(r'\d+',p.parent.name)],default=None)
        if newest:return str(newest)
    return 'blender'

add_homebrew()
BLENDER=blender_binary()
media.share()

def require_blender():
    binary=shutil.which(BLENDER)
    if not binary:
        raise FileNotFoundError(f'Blender 5.2+ unavailable at {BLENDER!r}. Install Blender on PATH or set BLENDER_BIN to the executable.')
    return binary

def run(*args, **kw):
    return subprocess.run([str(a) for a in args],check=True,**kw)

def save(path, obj):
    tmp=path.with_suffix('.writing')
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    tmp.replace(path)

def load(path):
    return json.loads(path.read_text(encoding='utf-8'))

def hashobj(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

@lru_cache(maxsize=1024)
def _digest(path,size,mtime,ctime,inode,device):
    h=hashlib.sha256()
    with path.open('rb') as fp:
        for buf in iter(lambda:fp.read(2**20),b''):h.update(buf)
    return h.hexdigest()

def digest(path):
    st=path.stat()
    return _digest(path,st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_ino,st.st_dev)

def blender_digest():
    """Stamp the executable, once per process. Assembly hosts can omit Blender."""
    binary=shutil.which(BLENDER)
    return digest(Path(binary)) if binary else None

def render_profile():
    """Only non-secret values that can change pixels. Keep paths out of worker identities."""
    keys=('BLENDER_DIRECTOR_RENDER_ID','LIBGL_ALWAYS_SOFTWARE','GALLIUM_DRIVER',
          'MESA_LOADER_DRIVER_OVERRIDE','MESA_GL_VERSION_OVERRIDE','MESA_GLSL_VERSION_OVERRIDE')
    return [sys.platform, platform.machine(), {k:os.environ[k] for k in keys if k in os.environ}]

def renderer_stamp():
    binary=blender_digest()
    return hashobj([binary,render_profile()]) if binary else None

def newfilm(seconds, shot, fps, size, style, title):
    w,h=map(int,size.lower().split('x'))
    total=round(seconds*fps)
    length=round(shot*fps)
    if not 1<=fps<=120 or min(length,total)<1 or total>fps*86400:raise ValueError('Use 1–120 fps and a positive length up to 24 hours')
    film=dict(title=title, fps=fps,width=w,height=h, style=style, continuity={}, assets=[], shots=[])
    for n,k in enumerate(range(0,total,length)):
        film['shots'].append(dict(id=f's{n+1:04d}',sequence=f'seq{k//(fps*60)+1:03d}',frames=min(length,total-k),action=''))
    validate(film)
    return film

def create(root,*,seconds=10,shot=10,fps=24,size='1920x1080',style='cinematic',title='Untitled',example=False):
    """Write the timing plan for a new film. Never replaces an existing plan or stage."""
    file=root/'film.json'
    if file.exists() or (example and (root/'stage.py').exists()):raise ValueError('That film already exists. Choose an unused project folder')
    if example:fps,seconds,shot=24,5,5
    f=newfilm(seconds,shot,fps,size,style,title)
    root.mkdir(parents=True,exist_ok=True)
    if example:
        f['shots'][0]['action']='Walk into the light, turn and wave'
        shutil.copyfile(HERE/'example.py',root/'stage.py')
    save(file,f)
    return f

def _project_paths(row,keys):
    """Film paths use slashes even when the source was authored on Windows."""
    for key in keys:
        if row.get(key):row[key]=row[key].replace('\\','/')
    if 'assets' in row:
        row['assets']=[p.replace('\\','/') for p in row['assets']]

def fades(shot,fps):
    """FFmpeg filters for "fade": [seconds in from black, seconds out to black]."""
    long,fade=shot['frames']/fps,shot.get('fade') or (0,0)
    if not (isinstance(fade,(list,tuple)) and len(fade)==2 and all(type(t) in (int,float) and t>=0 for t in fade) and sum(fade)<=long):
        raise ValueError(f"fade in {shot['id']} takes two numbers, the seconds to come in from black and to go out, no longer together than the shot")
    return ','.join(f'fade=t={way}:st={at:.4f}:d={t:.4f}' for way,at,t in (('in',0,fade[0]),('out',long-fade[1],fade[1])) if t)

def overlap(shot,fps):
    """Frames that a shot shares with the one before it. "dissolve": seconds in which the picture and the sound change over."""
    return round(shot.get('dissolve',0)*fps)

def validate(f):
    shots=f['shots']
    _project_paths(f,('mix','score'))
    if not shots or type(f['fps'])!=int or not 1<=f['fps']<=120:raise ValueError('Specify integer fps, 1–120, and at least one shot')
    if any(type(f[k])!=int or f[k]%2 or f[k]<16 for k in ('width','height')):raise ValueError('Even pixel dimensions required')
    if f.get('engine') not in (None,'eevee','cycles'):raise ValueError('Set engine in film.json to "eevee" or "cycles", or leave it out')
    if f.get('grade'):grade.check(f['grade'])
    seen=set()
    for s in shots:
        if s.get('grade'):grade.check(s['grade'])
        fades(s,f['fps'])
        _project_paths(s,('script','blend','audio'))
        key=s['id']
        if not re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{0,63}',key) or key.lower() in seen:raise ValueError('Invalid or duplicate shot id '+key)
        seen.add(key.lower())
        if type(s['frames'])!=int or s['frames']<1:raise ValueError('Invalid frame count for '+key)
        if s.get('style',f['style']) not in STYLES:raise ValueError('Unknown style in '+key)
        if type(s.get('start',1))!=int:raise ValueError('Invalid start frame')
        if type(s.get('dissolve',0)) not in (int,float) or s.get('dissolve',0)<0:raise ValueError(f"dissolve in {key} is the time in seconds in which the shot before it turns into this one")
    if overlap(shots[0],f['fps']):raise ValueError(f"{shots[0]['id']} is the first shot, so nothing can dissolve into it. Use fade to bring it in from black")
    for s,after in zip(shots,shots[1:]+[{}]):
        if overlap(s,f['fps'])+overlap(after,f['fps'])>s['frames']:raise ValueError(f"The dissolves at both ends of {s['id']} take longer than the shot")
    return f

def length(f):
    """Frames of the finished film. Dissolves overlap two shots, so it can be shorter than all shots together."""
    return sum(s['frames']-overlap(s,f['fps']) for s in f['shots'])

def timeline(f):
    offset=0
    for s in f['shots']:
        offset-=overlap(s,f['fps'])
        yield {**s,'start':s.get('start',1),'style':s.get('style',f['style']),'offset':offset}
        offset+=s['frames']

def select(f, ids=None, seq=None):
    chosen=set(ids.split(',')) if ids else set()
    if chosen-{s['id'] for s in f['shots']}:raise ValueError('Unknown shot ID')
    result=[s for s in timeline(f) if (not chosen or s['id'] in chosen) and (not seq or s.get('sequence')==seq)]
    if not result:raise ValueError('No shots match selection')
    return result

def project(path):
    path=Path(path).resolve()
    return path.parent if path.name=='film.json' else path

def source(root,s):
    return (root/s['blend']).resolve() if s.get('blend') else root/'scenes'/(s['id']+'.blend')

@lru_cache(maxsize=4096)
def _code(path,size,mtime,ctime):
    """Film-wide values that a Python file mentions, the modules it imports and every name that could lead to another file."""
    text=path.read_text(encoding='utf-8',errors='replace')
    # Any bare or quoted mention counts. A method such as style.title() does not.
    uses=frozenset(re.findall(r'(?<![.\w])(offset|title)\b',text))
    try:nodes=list(ast.walk(ast.parse(text)))
    except (SyntaxError,ValueError):nodes=[]  # Blender reports the error when it runs the file.
    modules={a.name.split('.')[0] for n in nodes if isinstance(n,ast.Import) for a in n.names}
    modules|={n.module.split('.')[0] for n in nodes if isinstance(n,ast.ImportFrom) and n.module and not n.level}
    names={part for n in nodes if isinstance(n,(ast.Import,ast.ImportFrom)) for a in n.names for part in a.name.split('.')}
    names|={part for n in nodes if isinstance(n,ast.ImportFrom) and n.module for part in n.module.split('.')}
    texts=[n.value for n in nodes if isinstance(n,ast.Constant) and isinstance(n.value,str)]
    names|={Path(t).stem for t in texts if t.endswith('.py')}
    if re.search(r'\b(importlib|__import__)\b',text):names|={part for t in texts if len(t)<200 for part in re.findall(r'\w+',t)}
    return uses,frozenset(modules),frozenset(names)

def _stage_code(root,f,s):
    """This shot's stage and every helper it leads to, declared or not. A file that nothing imports does not count."""
    files={root/s.get('script','stage.py'),*(root/x for x in f.get('assets',[])+s.get('assets',[]) if x.endswith('.py'))}
    others={}
    for folder,children,names in os.walk(root):
        children[:]=[c for c in children if not c.startswith('.') and c not in GENERATED|{'__pycache__','node_modules','venv'}]
        others.update((Path(folder)/n,Path(folder).name if n=='__init__.py' else n[:-3]) for n in names if n.endswith('.py'))
    def read(p):
        st=p.stat()
        return _code(p,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    code={p:read(p) for p in files if p.is_file()}
    while True:  # A helper can import another one.
        wanted=set().union(*(names for _,_,names in code.values()))
        more={p for p,name in others.items() if p not in code and name in wanted}
        if not more:return code
        code.update((p,read(p)) for p in more)

def stage_inputs(root,f,s):
    """The shot and film values a stage receives. Position and title are left out when no stage code uses
    them, so moving a shot or renaming the film keeps finished work. A use missed here fails with a
    KeyError rather than leaving a stale scene."""
    uses=set() if s.get('blend') else set().union(*(u for u,_,_ in _stage_code(root,f,s).values()))
    return ({k:v for k,v in s.items() if k not in ('grade','fade','dissolve') and (k!='offset' or 'offset' in uses)},
            {k:v for k,v in f.items() if k not in ('shots','grade') and (k!='title' or 'title' in uses)})

def reserved(name):
    """Tool and Blender modules load before a film's own helpers of the same name."""
    return name in ('bpy','mathutils') or (HERE/(name+'.py')).is_file()

def check_helpers(root,f,s):
    for path,(_,modules,_) in _stage_code(root,f,s).items():
        for name in sorted(modules):
            if reserved(name) and ((root/(name+'.py')).is_file() or (root/name).is_dir()):
                raise ValueError(f"{path.name} imports {name}, but your {name}.py has the same name as a built-in module and would be ignored. "
                                 f"To fix it, rename yours, for example to film_{name}.py.")

def downloads(root,f,s):
    """Saved Poly Haven assets, characters, people and movements that this shot mentions, so adding one leaves other finished shots alone."""
    notes={('polyhaven/'+p.parent.name):p for p in sorted((root/'assets'/'polyhaven').glob('[!.]*/asset.json'))}
    notes|={(kind+'/'+p.stem):p for kind in ('people','moves','cast') for p in sorted((root/'assets'/kind).glob('[!.]*.json'))}
    if not notes:return []
    text=json.dumps([s,f.get('continuity')])+''.join(p.read_text(encoding='utf-8',errors='replace') for p in _stage_code(root,f,s))
    return [(key,digest(p)) for key,p in notes.items() if key.split('/')[1] in text]

def recipe(root,f,s):
    # Absolute checkout paths and filesystem timestamps differ across fresh workers.
    # Keep each declared name in the recipe, and hash the bytes that name resolves to.
    deps=[('asset/'+x,digest(root/x)) for x in f.get('assets',[])+s.get('assets',[])]
    if not s.get('blend'):
        stage=s.get('script','stage.py')
        deps.append(('stage/'+stage,digest(root/stage)))
        known={root/x for x in (stage,*f.get('assets',[]),*s.get('assets',[]))}
        deps.extend(('code/'+p.relative_to(root).as_posix(),digest(p)) for p in sorted(_stage_code(root,f,s)) if p not in known)
        modules=('stage_runner.py','actors.py','looks.py','motion.py','acting.py','sound.py',
                 'beats.py','lids.py','acting_detail.py','performance.py','composition.py','reference_motion.py','polyhaven.py','land.py','plants.py','effects.py','strands.py','fur.py','anatomy.py','cartoon.py','rigs.py','kept.py','faces.py','settle.py','climb.py','toon.py','touch.py','fabric.py','autorig.py','hand.json','people.py','people_rig.py','people.json','moves.py','studio_cast.py','studio_cast_rig.py','studio_cast.json')
        deps.extend(('tool/'+x,digest(HERE/x)) for x in modules if (HERE/x).exists())
        deps.extend(downloads(root,f,s))
    shot,film=stage_inputs(root,f,s)
    return hashobj([shot,{k:v for k,v in film.items() if k not in ('mix','score')},deps])

def built(root,f,s,builder=None):
    src=source(root,s)
    if not src.is_file():return False
    if s.get('blend'):return True
    path=src.with_suffix('.json')
    if not path.exists():return False
    record=load(path)
    return (record.get('recipe')==recipe(root,f,s) and record.get('sha256')==digest(src)
            and (builder is None or record.get('builder')==builder))

def build(root,f,shots,force=False):
    builder=blender_digest()
    todo=[s for s in shots if not s.get('blend') and (force or not built(root,f,s,builder))]
    if not todo:return
    out=root/'scenes'
    out.mkdir(exist_ok=True)
    for s in todo:
        check_helpers(root,f,s)
        path=source(root,s)
        if path.exists() and (not path.with_suffix('.json').exists() or digest(path)!=load(path.with_suffix('.json'))['sha256']):
            raise ValueError(f'{path} edited outside Director. Keep your changes by setting this shot’s blend field to that file or move it before rebuilding.')
    for s in todo:
        # A fresh process per shot. Helpers may keep materials or meshes in globals, which die with the scene.
        shot,film=stage_inputs(root,f,s)
        with tempfile.TemporaryDirectory(dir=root) as td:
            p=Path(td)/'jobs.json'
            save(p,dict(film=film,jobs=[dict(shot=shot,recipe=recipe(root,f,s))],root=str(root),builder=builder))
            run(require_blender(),'-b','--quiet','--factory-startup','--disable-autoexec','--python-exit-code',1,'-P',HERE/'stage_runner.py','--',p)

def cache(root,f,s,final,width):
    src=source(root,s)
    h=hashobj([recipe(root,f,s),digest(src),digest(HERE/'preview.py'),None if final else width,os.getenv('BLENDER_DIRECTOR_RENDER_ID'),
               digest(root/s['audio']) if s.get('audio') else None,s.get('mute',False)])
    return root/'cache'/('final' if final else 'draft')/s['id']/h[:20]

def probe(p):
    keep=('codec_type','codec_name','width','height','avg_frame_rate','nb_frames','duration','channels','time_base','sample_rate')
    return [{k:s[k] for k in keep if k in s} for s in media.probe(p)['streams']]

def verify(p,n,fps,decode=False):
    from fractions import Fraction
    streams=probe(p)
    v=next(t for t in streams if t['codec_type']=='video')
    if int(v.get('nb_frames',0))!=n or abs(float(v['duration'])-n/fps)>.51/fps or abs(float(Fraction(v['avg_frame_rate']))-fps)>.01 or v['codec_name']!='h264':
        raise ValueError(f'Unexpected video length, rate or codec in {p}: {v}')
    if decode:run(*media.command('-i',p,'-f','null','-'))
    return v

def ready(d,renderer=None):
    seal=d/'verified.json'
    if not seal.exists():return False
    rec=load(seal)
    if renderer is not None and rec.get('renderer')!=renderer:return False
    for name in ('movie.mp4','mix.wav'):
        fp=d/name
        if rec.get(name)!=(digest(fp) if fp.is_file() else None):return False
    return bool(rec.get('movie.mp4'))

def status(root,f,final,width):
    states={}
    builder=blender_digest()
    renderer=renderer_stamp()
    for s in timeline(f):
        try:
            state='unbuilt' if not built(root,f,s,builder) else 'ready' if ready(cache(root,f,s,final,width),renderer) else 'to_render'
        except (OSError,ValueError):state='stale'
        states.setdefault(state,[]).append(s['id'])
    total=sum(s['frames'] for s in f['shots'])
    return dict(shots=len(f['shots']),frames=total,seconds=length(f)/f['fps'],fps=f['fps'],styling=f['style'],styles=sorted({s['style'] for s in timeline(f)}),draft_width=None if final else width,
        mode='final' if final else 'draft',counts={k:len(v) for k,v in states.items()},next={k:v[:12] for k,v in states.items()})

def render(root,f,shots,final,width,purge):
    reused=0
    renderer=renderer_stamp()
    for i,s in enumerate(shots,1):
        if not built(root,f,s):raise ValueError(f"Build {s['id']} first or supply an existing blend")
        src=source(root,s)
        d=cache(root,f,s,final,width)
        if ready(d,renderer):
            reused+=1
            continue
        if (d/'verified.json').exists() and not ready(d):
            raise ValueError(f'Cached media changed. Move {d} out of cache and retry.')
        a,b=s['start'],s['start']+s['frames']-1
        print(f"{i}/{len(shots)} {s['id']} {d}",flush=True)
        flags=['--final'] if final else ['--width',width]
        if s.get('mute'):flags+=['--mute']
        elif s.get('audio'):flags+=['--audio',root/s['audio']]
        if purge:flags+=['--purge-frames']
        run(sys.executable,HERE/'preview.py',src,'--out',d,'--range',a,b,*flags)
        v=verify(d/'movie.mp4',s['frames'],f['fps'])
        if final and (v['width'],v['height'])!=(f['width'],f['height']):raise ValueError('Final render dimensions differ from film.json')
        if d!=cache(root,f,s,final,width):raise ValueError(f"A script or asset that {s['id']} uses changed while it rendered. Run the command again. "
            "List a file that only some shots use in the assets of those shots, not of the film, so that changing it leaves the others alone.")
        record={name:digest(d/name) for name in ('movie.mp4','mix.wav') if (d/name).is_file()}
        save(d/'verified.json',dict(record,renderer=renderer))
    print(f"Shot summary — {reused} already verified, {len(shots)-reused} rendered or resumed, {len(shots)} total.",flush=True)

def _quoted(path):
    return path.as_posix().replace("'","'\\''")

def _crossfade(a,b):
    """The end of one 24-bit sound turns into the start of the next with even loudness."""
    out,count=bytearray(),len(a)//6
    for i in range(0,len(a),3):
        t=(i//6+.5)/count*math.pi/2
        x,y=(int.from_bytes(s[i:i+3],'little',signed=True) for s in (a,b))
        out+=max(-8388608,min(8388607,round(x*math.cos(t)+y*math.sin(t)))).to_bytes(3,'little',signed=True)
    return bytes(out)

def assemble(root,f,final,width,dest):
    import wave
    fps=f['fps']
    frames=length(f)
    dims=None
    with_audio=set()
    if dest.exists():raise FileExistsError(f'Choose a new export name. {dest} already exists.')
    if dest.suffix.lower()!='.mp4':raise ValueError('Expected MP4 destination')
    paths=[]
    for s in timeline(f):
        if not built(root,f,s):raise ValueError('Unbuilt shot '+s['id'])
        d=cache(root,f,s,final,width)
        if not ready(d):raise ValueError(f"{s['id']} missing or modified. Run render first.")
        p=d/'movie.mp4'
        v=verify(p,s['frames'],fps)
        info=(v['width'],v['height'],v['time_base'])
        dims=dims or info
        if info!=dims:raise ValueError(f"Incompatible dimensions or video timebase for {p}")
        if (p.parent/'mix.wav').is_file():with_audio.add(s['id'])
        paths.append((s,p))
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        td=Path(td)
        listing=td/'concat.txt'
        audio=[]
        looks={s['id']:','.join(filter(None,(grade.filters(grade.of(f,s)),fades(s,fps)))) for s,_ in paths}
        shared=[overlap(s,fps) for s,_ in paths]+[0]
        shortest=min(n for (s,_),into,after in zip(paths,shared,shared[1:]) for n in (into,s['frames']-into-after) if n)
        encode=('-c:v','libx264','-pix_fmt','yuv420p','-fps_mode','cfr','-crf',15 if final else 18,'-preset','medium' if final else 'veryfast','-movflags','+faststart')
        whole=None  # The shot before this one, colored and uncut.
        with listing.open('w') as out:
            for i,(s,p) in enumerate(paths):
                if '\n' in str(p) or '\r' in str(p):raise ValueError('Cannot use newline in media path')
                # Keep the streams homogeneous when some clips have dialogue and others are silent.
                if looks[s['id']]:  # The same encoder settings as preview.py, so that all parts join without another pass.
                    colored=td/(s['id']+'.graded.mp4')
                    run(*media.command('-i',p,'-map','0:v:0','-an','-vf',looks[s['id']]+',format=yuv420p',*encode,colored))
                    p=colored
                into,after=shared[i:i+2]
                if into:                            # The end of the last shot turns into the start of this one.
                    joint=td/(s['id']+'.dissolve.mp4')
                    even=f'setpts=PTS-STARTPTS,fps={fps},format=yuv420p,settb=1/{fps*1000}'
                    run(*media.command('-i',whole,'-i',p,'-filter_complex',f"[0:v]trim=start_frame={paths[i-1][0]['frames']-into},{even}[a];[1:v]trim=end_frame={into},{even}[b];"
                                       f'[a][b]xfade=transition=fade:duration={into/fps:.6f}:offset=0,trim=end_frame={into}[v]','-map','[v]','-an','-r',fps,*encode,joint))
                    out.write(f"file '{_quoted(joint)}'\nduration {into/fps:.9f}\n")
                whole=p
                if into or after:
                    if s['frames']==into+after:continue
                    middle=td/(s['id']+'.middle.mp4')
                    run(*media.command('-i',p,'-map','0:v:0','-an','-vf',f"trim=start_frame={into}:end_frame={s['frames']-after},setpts=PTS-STARTPTS",'-r',fps,*encode,middle))
                    p=middle
                elif (len(with_audio)!=len(paths) or any(looks.values()) or any(shared)) and s['id'] in with_audio:
                    pure=td/(s['id']+'.video.mp4')
                    run(*media.command('-i',p,'-map','0:v:0','-an','-c:v','copy',pure))
                    p=pure
                # Local, generated cache paths only. Force exact shot length, ignoring audio padding.
                out.write(f"file '{_quoted(p)}'\nduration {(s['frames']-into-after)/fps:.9f}\n")
        if f.get('mix'):audio.append(root/f['mix'])
        elif any((p.parent/'mix.wav').is_file() for s,p in paths):
            # One PCM timeline avoids introducing an AAC delay at every cut.
            path=td/'sound.wav'
            if frames/fps*48000*6>=2**32-128:raise ValueError('Use an external mix for PCM sources over 4 GB')
            with wave.open(str(path),'wb') as w:
                w.setparams((2,3,48000,0,'NONE',''))
                tail=b''
                for (s,p),into,after in zip(paths,shared,shared[1:]):
                    n=round((s['offset']+s['frames'])*48000/fps)-round(s['offset']*48000/fps)
                    wav=p.parent/'mix.wav'
                    if wav.exists():
                        data=subprocess.check_output(media.command('-i',wav,'-ar','48000','-ac','2','-f','s24le','-'))
                        if abs(len(data)//6-n)>2:raise ValueError(f'Audio duration mismatch in {wav}')
                        data=data[:n*6].ljust(n*6,b'\0')
                    if into or after:
                        data=data if wav.exists() else bytes(n*6)
                        data=_crossfade(tail,data[:len(tail)])+data[len(tail):]
                        cut=n-round((s['offset']+s['frames'])*48000/fps)+round((s['offset']+s['frames']-after)*48000/fps)
                        data,tail=data[:cut*6],data[cut*6:]
                        w.writeframesraw(data)
                    elif wav.exists():w.writeframesraw(data)
                    else:
                        while n>0:
                            size=min(n,48000)
                            w.writeframesraw(bytes(size*6))
                            n-=size
            audio.append(path)
        if f.get('score'):audio.append(root/f['score'])
        args=[*media.command(),'-f','concat','-safe','0','-i',listing]
        for p in audio:args+=['-i',p]
        # One or two frames are too short to be joined without another pass. Their packets would come out of order.
        args+=['-map','0:v:0',*(encode+('-r',fps) if shortest<3 else ('-c:v','copy')),'-video_track_timescale',fps*1000]
        if audio:
            count=round(frames*48000/fps)
            chain=''.join(f'[{i}:a:0]aresample=48000,asetpts=N/SR/TB,apad,atrim=end_sample={count}[a{i}];' for i in range(1,len(audio)+1))
            chain+=('[a1][a2]amix=inputs=2:normalize=0,alimiter=limit=0.95:level=0:latency=1[a]' if len(audio)==2 else '[a1]anull[a]')
            args+=['-filter_complex',chain,'-map','[a]','-c:a','aac','-b:a','256k','-ar','48000','-ac','2']
        else:args+=['-an']
        export=td/'master.mp4'
        run(*args,'-movflags','+faststart',export)
        verify(export,frames,fps,decode=True)
        if audio:
            track=next(t for t in probe(export) if t['codec_type']=='audio')
            if abs(float(track['duration'])-frames/fps)>.035:raise ValueError('Master audio length mismatch')
        if dest.exists():raise FileExistsError(dest)
        export.rename(dest)
    print(json.dumps(dict(output=str(dest),frames=frames,seconds=frames/fps,audio=bool(audio))))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    subs=ap.add_subparsers(dest='op',required=True)
    for op in ['init','status','build','render','assemble','run']:
        p=subs.add_parser(op)
        p.add_argument('project',type=project)
        if op=='init':
            p.add_argument('--seconds',type=float,default=10)
            p.add_argument('--shot',type=float,default=10)
            p.add_argument('--fps',type=int,default=24)
            p.add_argument('--size',default='1920x1080')
            p.add_argument('--style',choices=STYLES,default='cinematic')
            p.add_argument('--title',default='Untitled')
            p.add_argument('--example',action='store_true',help='5-second human demonstration')
        if op in ('build','render'):
            p.add_argument('--ids',help='shots, separated by commas, such as s010,s020')
            p.add_argument('--sequence',help='all shots of one sequence')
        if op in ('run','build'):p.add_argument('--force',action='store_true')
        if op in ('run','render'):p.add_argument('--purge-frames',action='store_true')
        if op in ('run','assemble'):p.add_argument('--output',type=Path,required=True)
        if op in ('run','render','status','assemble'):
            p.add_argument('--final',action='store_true')
            p.add_argument('--width',type=int,default=640)
    a=ap.parse_args()
    root=a.project
    file=root/'film.json'
    if a.op=='init':
        f=create(root,seconds=a.seconds,shot=a.shot,fps=a.fps,size=a.size,style=a.style,title=a.title,example=a.example)
        print(file,len(f['shots']),'shots',sum(s['frames'] for s in f['shots']),'frames')
        return
    f=validate(load(file))
    shots=select(f,getattr(a,'ids',None),getattr(a,'sequence',None))
    if a.op=='status':print(json.dumps(status(root,f,a.final,a.width),indent=2))
    if a.op in ('build','run'):build(root,f,shots,a.force)
    if a.op in ('render','run'):render(root,f,shots,a.final,a.width,a.purge_frames)
    if a.op in ('assemble','run'):assemble(root,f,a.final,a.width,a.output.resolve())

if __name__=='__main__':main()
