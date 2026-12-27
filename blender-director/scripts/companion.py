"""Blender Director as an MCP server over stdio, for any AI client. Does not drive an open Blender UI.

    companion.py [WORKSPACE] [--produce] [--config]

Read-only by default. --produce adds tools that write stage code and render it, which runs that code on
this computer. --config prints an entry to paste into an MCP client and exits.
Speaks the current stateless protocol and the earlier initialize handshake. Needs only the standard library and FFmpeg.
"""
import base64, json, math, sys, os, shutil, subprocess, tempfile, threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
if sys.platform=='darwin':
    # Desktop launches sometimes omit Homebrew. Prefer explicitly configured tools.
    os.environ['PATH']=os.pathsep.join([os.environ.get('PATH',os.defpath),'/opt/homebrew/bin','/usr/local/bin'])
import director, media, audit, review, rig_check, find_refs, studio, polyhaven, people, moves, studio_cast, study, trial, grade
FLAGS={a for a in sys.argv[1:] if a.startswith('--')}
PLACES=[a for a in sys.argv[1:] if not a.startswith('--')]
if FLAGS-{'--produce','--config'} or len(PLACES)>1:raise SystemExit(__doc__)
PRODUCE='--produce' in FLAGS
ROOT=(Path(PLACES[0]).expanduser() if PLACES else Path.home()/'Documents'/'Codex').resolve()
MODERN='2026-07-28'
LEGACY=('2025-11-25','2025-06-18','2025-03-26','2024-11-05')
VERSION='io.modelcontextprotocol/protocolVersion'
INFO={'name':'blender-director','version':'2.0.0'}
SKILL=Path(__file__).resolve().parent.parent
GUIDES={'start':SKILL/'references'/'mcp.md','direction':SKILL/'SKILL.md','example':SKILL/'scripts'/'example.py',
        **{p.stem:p for p in sorted((SKILL/'references').glob('*.md')) if p.stem!='mcp'}}
INSTRUCTIONS=('Plan, animate, render and review 3D films in Blender on this computer. Call read_guide first. '
    'It explains the workflow and the tools. '+('' if PRODUCE else 'This server is read-only. To make films the user must add --produce to its arguments. ')+
    f'Films live in {ROOT}.')

integer={'type':'integer'}
number={'type':'number'}
text={'type':'string'}
flag={'type':'boolean','default':False}
path_arg={'type':'string','description':'Absolute path under '+str(ROOT)}
film_arg={'type':'string','description':'Film folder, as returned by list_films or create_film'}
name_arg={'type':'string','description':'Path relative to the film folder, for example stage.py'}
tools=[]
def tool(name,description,properties,required,*,external=False,**hints):
    tools.append({'name':name,'title':name.replace('_',' ').capitalize(),'description':description,
        'inputSchema':{'type':'object','properties':properties,'required':required,'additionalProperties':False},
        'annotations':{'readOnlyHint':True,'destructiveHint':False,'openWorldHint':external,**hints}})
tool('read_guide','Read how to make a film with these tools. Start with topic "start". Other topics cover direction, stage code, actors, looks, motion, sound and review.',
    {'topic':{'type':'string','enum':list(GUIDES),'default':'start'}},[])
tool('check_setup','Check that Blender is installed, and show the workspace folder and whether production is enabled.',{},[])
tool('list_films','List film projects in the workspace, most recently planned first.',{'limit':{'type':'integer','minimum':1,'maximum':200,'default':50}},[])
tool('render_status','Report progress, errors, finished shots and the exported movie for a film. Use wait_seconds to pause until the next shot finishes instead of polling.',
    {'film':film_arg,'wait_seconds':{'type':'integer','minimum':0,'maximum':45,'default':0}},['film'])
tool('estimate_film','Estimate shot count, frames, hours of rendering and storage for a Blender film. Use measured render seconds and bytes per frame.',
    {'seconds':number,'fps':integer,'shot_seconds':number,'seconds_per_frame':number,'bytes_per_frame':integer},['seconds'])
tool('film_timeline','Read a Blender Director film.json. Return sequence names, shot positions, lengths and art direction, up to 50 shots per request.',
    {'path':path_arg,'offset':integer,'limit':integer},['path'])
tool('inspect_animation','Inspect a trusted saved Blender shot. Optional checks include reference travel and timing, motion of named landmarks, plant, contact, overlap, in_frame, screen_contact, framing and tangency for characters or objects.',
    {'path':path_arg,'first':integer,'last':integer,'step':integer,'rules':{'type':'object'}},['path'])
tool('check_rig','Test the skeleton of a character in a trusted saved Blender shot. Bends every joint to a hard pose, reports skin that stretches, pinches, follows the wrong bone or comes apart, and returns pictures of the hardest poses. Use it on every new character before animating.',
    {'path':path_arg,'rig':{'type':'string','description':'Skeleton name. The most detailed character by default'}},['path'])
tool('review_frames','View numbered frames from a local rendered animation as a single contact sheet. Use a frame list in playback order. Default first label 1.',
    {'path':path_arg,'frames':{'type':'array','items':integer},'start':integer,'columns':integer,'width':integer},['path','frames'])
tool('video_info','Check picture dimensions, duration, frame rate, frame count and sound streams on a local rendered film.',
    {'path':path_arg},['path'])
tool('find_motion_references','Find local motion studies or use online=true for YouTube. Run the returned web_query with web search and supply matching URLs in urls. Inspect playback before using a reference. Commons is optional. Use only generic public action terms.',
     {'query':{'type':'string','maxLength':250},'path':path_arg,'online':flag,
      'provider':{'type':'string','enum':['youtube','commons'],'default':'youtube'},
      'urls':{'type':'array','items':text,'maxItems':10},
      'limit':{'type':'integer','minimum':1,'maximum':30}},['query'],external=True)
tool('find_assets','Search Poly Haven for free scanned models, surface textures and photographed skies, for realistic sets. Results come from Poly Haven. Use short, generic words such as "wooden chair", not details of a private brief.',
    {'query':{'type':'string','maxLength':120},'kind':{'type':'string','enum':list(polyhaven.KINDS),'default':'model'},
     'limit':{'type':'integer','minimum':1,'maximum':30,'default':10}},['query'],external=True)
tool('find_characters','List finished characters by professional artists: people, children and forest creatures with real expressions, ready to act. Look here first whenever a film needs someone. Build a character only when none of these can play the part.',
    {'query':{'type':'string','maxLength':120,'default':'','description':'Plain words such as "old man". The list shows all of them, the best fits first'}},[])
tool('find_people_parts','Search hair, beards, clothes, skins, eyebrows and body shapes for realistic people. Leave the query empty to see everything of one kind.',
    {'query':{'type':'string','maxLength':120,'default':''},'kind':{'type':'string','enum':[*people.KINDS,'shape']},
     'limit':{'type':'integer','minimum':1,'maximum':160,'default':20}},[])
tool('find_moves','Search about 2,400 recordings of real people moving: walks, runs, fights, sports, dances, falls, sitting, climbing, gestures, moods. Returns the length, the distance and the speed of each. Use plain words such as "run", "sit down on chair" or "scared look around".',
    {'query':{'type':'string','maxLength':120},'seconds':{'type':'number','description':'Only recordings that last at least this long','minimum':0},
     'limit':{'type':'integer','minimum':1,'maximum':40,'default':12}},['query'])
cut_args={'add_cuts':{'type':'array','items':{'type':'integer','minimum':2},'maxItems':100,'description':'Correct the cuts after looking at the pictures: frames where a missed shot begins'},
    'drop_cuts':{'type':'array','items':{'type':'integer','minimum':2},'maxItems':100,'description':'Frames where a found shot does not really begin'}}
tool('study_clip','Find cuts, fades and dissolves, measure light, colors, camera moves, motion and sound per shot, and return up to four contact sheets. '+
    ('Saves plan.json and the study in a new folder beside the clip.' if PRODUCE else 'Returns a film.json plan inline without saving files.'),
    {'path':path_arg,'start':{'type':'number','description':'Seconds into the clip','default':0},'seconds':{'type':'number','description':'Length to study. Everything by default, up to 300'},**cut_args},['path'],readOnlyHint=not PRODUCE)
tool('compare_with_clip','Compare a rendered draft with the clip it should resemble. Returns a likeness from 0 to 100 for each shot, what differs, what to fix first, and pictures with the clip (R) above the draft (D). '+
    ('Saves the comparison in a new folder beside the draft.' if PRODUCE else 'Returns the comparison without saving files.'),
    {'path':{**path_arg,'description':'The clip. '+path_arg['description']},'draft':{**path_arg,'description':'The draft. '+path_arg['description']},
     'start':{'type':'number','description':'Seconds into the clip','default':0},'seconds':{'type':'number'},**cut_args},['path','draft'],readOnlyHint=not PRODUCE)
if PRODUCE:
    tool('add_move','Save a recorded movement from find_moves in a film. Returns the line of stage code that plays it and a picture of its poses with their times in seconds, so you can choose the part you need. Any person from make_person, autorig or rigs can perform it. Read the moves guide.',
        {'film':film_arg,'id':{'type':'string','pattern':'^[0-9]{2,3}_[0-9]{2}$','description':'From find_moves, such as 16_35'}},['film','id'],external=True,readOnlyHint=False,idempotentHint=True)
    tool('add_character','Save a finished character from find_characters in a film. Returns the line of stage code that uses it, the credit its artists need and a picture of it with its expressions. Read the studio-cast guide.',
        {'film':film_arg,'id':{'type':'string','enum':list(studio_cast.catalog())}},['film','id'],external=True,readOnlyHint=False,idempotentHint=True)
    tool('make_person','Create a person with a face, hair and clothes, realistic or in the style of an animated film (cartoon=1), and save them in a film. Returns the line of stage code that uses them and a picture. Everything is CC0. Look up hair and clothes with find_people_parts first. Read the people guide for posing and expressions.',
        {'film':film_arg,'name':{'type':'string','description':'Small letters, such as mira','maxLength':40},'gender':{'type':'string','enum':['woman','man'],'default':'woman'},
         'age':{'type':'number','minimum':1,'maximum':90,'default':30},'looks':{'type':'string','description':"european, african, asian, or a mix such as 'asian=.5 european=.5'",'default':'european'},
         'height':{'type':'number','description':'Meters. Usual for the age by default'},'build':{'type':'number','description':'0 thin to 1 heavy','default':.5},
         'muscle':{'type':'number','description':'0 weak to 1 strong','default':.5},
         'cartoon':{'type':'number','description':'0 a real person to 1 someone from an animated film, with a large head, big eyes and painted skin','default':0},'skin':text,'hair':{'type':'string','description':'Prefer the strand_ haircuts, which are real strands, such as strand_bob'},
         'cut':{'type':'object','description':'Changes to a strand_ haircut: length and fringe in meters or as brow, eyes, cheek, ear, jaw, chin, neck, shoulders, chest, back, waist. fringe_way straight or side. comb part, back, forward or up. tie low, middle or high. part, volume, mess, layers, curl, locks, sides and face from 0 to 1'},
         'hair_color':{'type':'string','description':'Six hex digits, such as 4a2620'},
         'eyes':{'type':'string','enum':people.catalog()['eyes'],'default':'brown'},'brows':{'type':'string','default':'natural_brows'},'beard':text,
         'wear':{'type':'array','items':text,'maxItems':8,'description':'Clothes, each with an optional color, such as leather_boots=5a4030'},
         'shape':{'type':'object','description':"Details from -1 to 1 by name, such as {\"nose-scale-horiz\": -0.4}. Names come from find_people_parts with kind shape"}},
        ['film','name'],external=True,readOnlyHint=False,idempotentHint=True)
    tool('add_asset','Download a Poly Haven asset into a film, checked and with its license details. Returns the line of stage code that uses it. Assets are CC0. Use 1k for most objects and 2k for large or close ones.',
        {'film':film_arg,'id':{'type':'string','description':'An id from find_assets','maxLength':100},
         'resolution':{'type':'string','enum':list(polyhaven.RESOLUTIONS),'default':'1k'}},['film','id'],external=True,readOnlyHint=False,idempotentHint=True)
    tool('create_film','Create a new film folder with a film.json timing plan of evenly spaced shots. Never replaces an existing film. Set example=true for a ready-to-render five-second demonstration.',
        {'folder':{'type':'string','description':'New folder name inside '+str(ROOT)},'seconds':number,'shot_seconds':number,
         'fps':{'type':'integer','minimum':1,'maximum':120,'default':24},'size':{'type':'string','description':'Even pixels, for example 1920x1080','default':'1920x1080'},
         'style':{'type':'string','enum':list(director.STYLES),'default':'cinematic'},'title':text,'example':flag},['folder'],readOnlyHint=False)
    tool('read_project_file','Read a text file from a film, such as film.json or stage.py.',{'film':film_arg,'name':name_arg},['film','name'])
    tool('write_project_file','Save film.json, stage code or notes in a film. Python syntax and the plan are checked before saving. Stage code runs on this computer when rendered. Existing files need replace=true.',
        {'film':film_arg,'name':name_arg,'content':text,'replace':flag},['film','name','content'],readOnlyHint=False,destructiveHint=True,idempotentHint=True)
    tool('try_frames','Render a few frames of a film in seconds and see them as one picture. Use it after every change to stage code, and before start_render. Give at with frame numbers of one shot, or get the first, middle and last frame of each. With beside, the same moments of a clip (R) appear above the film (D). Also lists faults viewers notice first, such as a hidden, blurred or dark face or floating feet, how long the render will take and whether another renderer is faster.',
        {'film':film_arg,'shots':{'type':'array','items':text,'maxItems':16,'description':'Shot ids. All by default'},'at':{'type':'array','items':integer,'maxItems':24},
         'each':{'type':'integer','minimum':1,'maximum':12,'default':3},'width':{'type':'integer','minimum':160,'maximum':1920,'default':480},'final':{**flag,'description':'Final light and quality'},
         'beside':{**path_arg,'description':'A clip with the same timing. '+path_arg['description']},'start':{'type':'number','description':'Seconds into the clip where the film begins','default':0}},
        ['film'],readOnlyHint=False,idempotentHint=True)
    tool('start_render','Build and render a film in the background, then assemble the movie. Runs the film\'s stage code. Finished shots are reused, so call it again after a fix or a stop. Render a draft first and set max_shots=1 to test one shot.',
        {'film':film_arg,'final':flag,'width':{'type':'integer','minimum':64,'maximum':4096,'default':640,'description':'Draft width in even pixels'},
         'max_shots':{'type':'integer','minimum':1,'description':'Stop after this many new shots'},
         'shots':{'type':'array','items':text,'maxItems':200,'description':'Render only these shots, without putting the movie together'}},['film'],readOnlyHint=False)
    tool('grade_like_clip','Give rendered shots the colors and contrast of the same moments in a clip. Stores a grade with each shot in film.json. Call start_render again to put the movie together. Nothing renders again. Use it after framing and light are right.',
        {'film':film_arg,'path':{**path_arg,'description':'The clip. '+path_arg['description']},'start':{'type':'number','description':'Seconds into the clip where the film begins','default':0},
         'shots':{'type':'array','items':text,'maxItems':200,'description':'Shot ids. All by default'},'strength':{'type':'number','minimum':.05,'maximum':1,'default':.8},
         'together':{**flag,'description':'One grade for all chosen shots, for shots of the same place and light'},'final':{**flag,'description':'Measure the final render instead of the draft'},'width':{'type':'integer','minimum':64,'maximum':4096,'default':640,'description':'Width of the draft'}},
        ['film','path'],readOnlyHint=False,idempotentHint=True)
    tool('stop_render','Stop a running render. Finished shots are kept.',{'film':film_arg},['film'],readOnlyHint=False,idempotentHint=True)
SCHEMAS={t['name']:t['inputSchema'] for t in tools}
TYPES={'string':str,'integer':int,'number':(int,float),'boolean':bool,'array':list,'object':dict}

def check(value,schema,name):
    """The schema keywords used above. Messages name the argument so any model can correct itself."""
    kind=schema['type']
    if not isinstance(value,TYPES[kind]) or (kind in ('integer','number') and isinstance(value,bool)):
        raise ValueError(f'{name} must be of type {kind}')
    if 'enum' in schema and value not in schema['enum']:raise ValueError(f'{name} must be one of: '+', '.join(schema['enum']))
    if 'minimum' in schema and value<schema['minimum']:raise ValueError(f"{name} must be at least {schema['minimum']}")
    if 'maximum' in schema and value>schema['maximum']:raise ValueError(f"{name} must be at most {schema['maximum']}")
    if len(value)>schema.get('maxLength',schema.get('maxItems',math.inf)) if kind in ('string','array') else False:
        raise ValueError(f'{name} is too long')
    if kind=='array':
        for item in value:check(item,schema['items'],'Each entry of '+name)

def arguments(name,a):
    if name not in SCHEMAS:
        hidden=name in ('make_person','add_move','add_asset','create_film','read_project_file','write_project_file','try_frames','grade_like_clip','start_render','stop_render')
        raise ValueError(f'{name} needs production mode. Ask the user to add --produce to this server\'s arguments.' if hidden else f'Unknown tool {name}')
    schema=SCHEMAS[name]
    if not isinstance(a,dict):raise ValueError('arguments must be an object')
    for key in schema['required']:
        if key not in a:raise ValueError(f'Missing required argument {key}')
    for key,value in a.items():
        if key not in schema['properties']:raise ValueError(f'Unknown argument {key}. Use: '+', '.join(schema['properties']))
        check(value,schema['properties'][key],key)
    return {**{k:p['default'] for k,p in schema['properties'].items() if 'default' in p},**a}

MOVIES=['.mov','.mp4','.mkv','.m4v','.webm','.ogv','.gif']
def jpeg(data):return {'type':'image','mimeType':'image/jpeg','data':base64.b64encode(data).decode()}

def file(a,suffixes,key='path'):
    p=Path(a[key]).resolve(strict=True)
    if not p.is_relative_to(ROOT) or not p.is_file() or p.suffix.lower() not in suffixes:
        raise ValueError('Use a supported file in '+str(ROOT))
    return p

@contextmanager
def study_folder(movie,suffix):
    """Only production retains files. Reserve a fresh directory even for two clips with the same stem."""
    if not PRODUCE:
        with tempfile.TemporaryDirectory() as folder:
            yield Path(folder)
        return
    folder=movie.with_name(movie.stem+suffix)
    try:folder.mkdir()
    except FileExistsError:
        folder=Path(tempfile.mkdtemp(dir=movie.parent,prefix=folder.name+'-'))
    try:yield folder
    except Exception:
        # Remove only an empty directory left by a failed probe.
        try:folder.rmdir()
        except OSError:pass
        raise

def setup():
    def version(command):
        try:return subprocess.run(command,capture_output=True,text=True,timeout=30).stdout.splitlines()[0]
        except (OSError,IndexError,subprocess.TimeoutExpired):return None
    blender=shutil.which(director.BLENDER)
    found=dict(blender=version([blender,'--version']) if blender else None,
               ffmpeg=version([os.getenv(media.SHARED) or 'ffmpeg','-version']))
    missing=[k for k,v in found.items() if not v]
    return dict(**found,workspace=str(ROOT),production=PRODUCE,ready=not missing,
                **({'fix':' '.join([*(['Install Blender 5.2 or newer from blender.org, then restart this app. If Blender is installed elsewhere, set BLENDER_BIN in this server\'s environment.'] if not found['blender'] else []),*([media.MISSING] if not found['ffmpeg'] else [])])} if missing else {}))
def call(name,a):
    a=arguments(name,a)
    film=studio.film_folder(ROOT,a['film']) if 'film' in a else None
    if name=='read_guide':answer=dict(topic=a['topic'],topics=list(GUIDES),text=GUIDES[a['topic']].read_text(encoding='utf-8'))
    elif name=='check_setup':answer=setup()
    elif name=='list_films':answer=studio.films(ROOT,a['limit'])
    elif name=='render_status':answer=studio.wait(film,a['wait_seconds'],STOPPING)
    elif name=='create_film':
        folder=studio.new_folder(ROOT,a['folder'])
        f=director.create(folder,seconds=a.get('seconds',10),shot=a.get('shot_seconds',10),fps=a['fps'],size=a['size'],
                          style=a['style'],title=a.get('title',folder.name),example=a['example'])
        answer=dict(film=folder.relative_to(ROOT).as_posix(),folder=str(folder),shots=len(f['shots']),
                    frames=sum(s['frames'] for s in f['shots']),fps=f['fps'],
                    next='Call start_render.' if a['example'] else 'Edit film.json to give each shot its action and length, then write stage.py.')
    elif name=='find_assets':answer=polyhaven.search(a['query'],a['kind'],a['limit'])
    elif name=='find_characters':answer=studio_cast.search(a['query'])
    elif name=='add_character':
        answer=studio_cast.add(film,a['id'])
        return [{'type':'text','text':json.dumps(answer,ensure_ascii=False)},*([jpeg(Path(answer['picture']).read_bytes())] if 'picture' in answer else [])]
    elif name=='find_people_parts':answer=people.search(a['query'],a.get('kind'),a['limit'])
    elif name=='find_moves':answer=moves.search(a['query'],a['limit'],a.get('seconds'))
    elif name=='add_move':
        answer=moves.add(film,a['id'])
        return [{'type':'text','text':json.dumps(answer,ensure_ascii=False)},jpeg(Path(answer['picture']).read_bytes())]
    elif name=='make_person':
        answer=people.make(film,**{k:v for k,v in a.items() if k!='film'})
        return [{'type':'text','text':json.dumps(answer,ensure_ascii=False)},*([jpeg(Path(answer['picture']).read_bytes())] if 'picture' in answer else [])]
    elif name in ('study_clip','compare_with_clip'):
        clip=file(a,MOVIES)
        draft=file(a,MOVIES,'draft') if name=='compare_with_clip' else None
        part=dict(start=a['start'],seconds=a.get('seconds'),add=a.get('add_cuts',()),drop=a.get('drop_cuts',()))
        with study_folder(draft or clip,'-compared' if draft else '-study') as folder:
            answer=study.compare(clip,draft,folder,**part) if draft else study.clip(clip,folder,**part)
            images=[jpeg(Path(s).read_bytes()) for s in answer['sheets'][:4]]
            if not PRODUCE:
                # The temporary paths would be unusable by the time the client receives them.
                answer['sheet_count']=len(answer.pop('sheets'))
                if 'plan' in answer:answer['plan']=director.load(Path(answer['plan']))
            return [{'type':'text','text':json.dumps(answer,ensure_ascii=False)},*images]
    elif name=='add_asset':answer=polyhaven.add(film,a['id'],a['resolution'])
    elif name=='read_project_file':answer=studio.read(film,a['name'])
    elif name=='write_project_file':answer=studio.write(film,a['name'],a['content'],a['replace'])
    elif name=='start_render':
        if a['width']%2:raise ValueError('width must be even')
        answer=studio.start(film,final=a['final'],width=a['width'],max_shots=a.get('max_shots'),shots=a.get('shots',()))
    elif name=='try_frames':
        clip=file(a,MOVIES,'beside') if 'beside' in a else None
        answer=trial.trial(film,','.join(a.get('shots',())),a.get('at'),a['each'],a['width'],a['final'],clip,a['start'])
        return [{'type':'text','text':json.dumps(answer,ensure_ascii=False)},jpeg(Path(answer['sheet']).read_bytes())]
    elif name=='grade_like_clip':
        clip=file(a,MOVIES)
        answer=grade.match(film,clip,a['start'],','.join(a.get('shots',())) or None,a['strength'],a['final'],a['width'],a['together'])
    elif name=='stop_render':answer=studio.stop(film)
    elif name=='estimate_film':
        fps=a.get('fps',24)
        t=a['seconds']
        length=a.get('shot_seconds',10)
        if not 1<=fps<=120 or t<=0 or length<=0 or a.get('seconds_per_frame',0)<0 or a.get('bytes_per_frame',0)<0:raise ValueError('Invalid duration, rate, timing or size')
        count=round(t*fps)
        answer=dict(frames=count,shots=math.ceil(count/max(1,round(fps*length))),fps=fps)
        if 'seconds_per_frame' in a:answer['render_hours']=round(count*a['seconds_per_frame']/3600,3)
        if 'bytes_per_frame' in a:answer['frame_storage_gb']=round(count*a['bytes_per_frame']/1e9,3)
    elif name=='find_motion_references':
        roots=[]
        if 'path' in a:
            p=Path(a['path']).resolve(strict=True)
            if p==ROOT or not p.is_relative_to(ROOT) or not p.is_dir():
                raise ValueError('Choose a specific reference folder under '+str(ROOT))
            roots.append(p)
        answer=find_refs.search(a['query'],roots=roots,online=a['online'],limit=a.get('limit',10),
                                provider=a['provider'],urls=a.get('urls',[]))
    elif name=='film_timeline':
        p=file(a,['.json'])
        if p.name!='film.json' or p.stat().st_size>16*1024**2:raise ValueError('Use a film.json under 16 MiB')
        f=director.validate(director.load(p))
        s=list(director.timeline(f));off=max(a.get('offset',0),0)
        answer=dict(fps=f['fps'],total_shots=len(s),total_frames=director.length(f),
            shots=[{k:row[k] for k in ('id','sequence','offset','frames','style','start') if k in row} for row in s[off:off+min(50,max(1,a.get('limit',25)))]])
    elif name=='inspect_animation':
        p=file(a,['.blend'])
        answer=audit.inspect(p,a.get('first'),a.get('last'),a.get('rules'),a.get('step',1),timeout=100)
    elif name=='check_rig':
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'poses.jpg'
            answer=rig_check.inspect(file(a,['.blend']),out,a.get('rig'),timeout=100)
            picture=jpeg(out.read_bytes())
        return [{'type':'text','text':json.dumps(answer,allow_nan=False,ensure_ascii=False)},picture]
    else:
        p=file(a,MOVIES)
        if name=='review_frames':
            img=review.sheet(p,a['frames'],a.get('start',1),a.get('width',320),a.get('columns',3))
            return [jpeg(img)]
        answer=director.probe(p)
    return [{'type':'text','text':json.dumps(answer,allow_nan=False,ensure_ascii=False)}]

class Fault(Exception):
    def __init__(self,code,message,data=None):
        super().__init__(message)
        self.body={'code':code,'message':message,**({'data':data} if data else {})}
def run_tool(params):
    try:return {'content':call(params['name'],params.get('arguments') or {}),'isError':False}
    except KeyError as e:problem=f'Missing field {e}'
    except Exception as e:problem=str(e) or type(e).__name__
    return {'isError':True,'content':[{'type':'text','text':problem[:4000]}]}
def respond(req):
    """Answer one request. Its own _meta decides the era, so both kinds of client can share a process."""
    method,params=req['method'],req.get('params') or {}
    if not isinstance(params,dict):raise Fault(-32602,'params must be an object')
    meta=params.get('_meta') or {}
    modern=method=='server/discover' or VERSION in meta
    if modern and meta.get(VERSION,MODERN)!=MODERN:
        raise Fault(-32022,'Unsupported protocol version',{'supported':[MODERN,*LEGACY],'requested':meta[VERSION]})
    cache={'ttlMs':3600000,'cacheScope':'private'} if modern else {}
    if method=='server/discover':
        result=dict(supportedVersions=[MODERN,*LEGACY],capabilities={'tools':{}},instructions=INSTRUCTIONS,**cache)
    elif method=='initialize' and not modern:
        v=params.get('protocolVersion')
        result=dict(protocolVersion=v if v in LEGACY else LEGACY[0],capabilities={'tools':{'listChanged':False}},
                    serverInfo=INFO,instructions=INSTRUCTIONS)
    elif method=='ping' and not modern:result={}
    elif method=='tools/list':result={'tools':tools,**cache}
    elif method=='tools/call':
        if not isinstance(params.get('name'),str):raise Fault(-32602,'Name a tool to call')
        result=run_tool(params)
    else:raise Fault(-32601,'Method not found')
    if modern:result.update(resultType='complete',_meta={'io.modelcontextprotocol/serverInfo':INFO})
    return result

STOPPING=threading.Event()
def serve():
    # Keep the protocol on private handles. Child processes and stray prints cannot read or corrupt it.
    source=os.fdopen(os.dup(0),encoding='utf-8',errors='replace')
    sink=os.fdopen(os.dup(1),'w',encoding='utf-8',newline='\n')
    empty=os.open(os.devnull,os.O_RDONLY)
    os.dup2(empty,0);os.dup2(2,1)
    guard=threading.Lock()
    pending=[]
    def answer(id,req,ticket=None):
        # A queued call can be cancelled while the worker is busy with another tool.
        if ticket:
            with guard:
                if ticket['cancelled']:
                    pending.remove(ticket)
                    return
        try:body={'result':respond(req)}
        except Fault as fault:body={'error':fault.body}
        except Exception as error:body={'error':{'code':-32603,'message':str(error)}}
        with guard:
            if ticket:
                pending.remove(ticket)
                if ticket['cancelled']:return
            print(json.dumps(dict(jsonrpc='2.0',id=id,**body),separators=(',',':'),ensure_ascii=False),file=sink,flush=True)
    def reject(id,code,message):
        with guard:print(json.dumps(dict(jsonrpc='2.0',id=id,error={'code':code,'message':message})),file=sink,flush=True)
    # Tools run one at a time and in order. Everything else is answered at once, even during a slow tool.
    with ThreadPoolExecutor(1) as worker:
        for line in source:
            if not line.strip():continue
            try:req=json.loads(line)
            except ValueError:
                reject(None,-32700,'Parse error')
                continue
            if not isinstance(req,dict):reject(None,-32600,'Send one request object per line')
            elif 'id' not in req:
                if req.get('method')=='notifications/cancelled':
                    with guard:
                        for ticket in pending:ticket['cancelled']|=ticket['id']==(req.get('params') or {}).get('requestId')
            elif not isinstance(req.get('method'),str):reject(req['id'],-32600,'Request needs a method')
            elif req['method']=='tools/call':
                ticket={'id':req['id'],'cancelled':False,'n':object()}
                with guard:pending.append(ticket)
                worker.submit(answer,req['id'],req,ticket)
            else:answer(req['id'],req)
        STOPPING.set()
def main():
    if '--config' in FLAGS:
        env={'BLENDER_BIN':os.environ['BLENDER_BIN']} if os.getenv('BLENDER_BIN') else {}
        print(json.dumps({'mcpServers':{'blender-director':{'command':sys.executable,
            'args':['-I',str(Path(__file__).resolve()),str(ROOT),*(['--produce'] if PRODUCE else [])],
            **({'env':env} if env else {})}}},indent=2,ensure_ascii=False))
    else:serve()
if __name__=='__main__':main()
