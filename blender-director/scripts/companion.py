"""Read-only Blender Director tools over MCP stdio. Does not drive an open Blender UI."""
import base64, json, math, sys, os
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
if sys.platform=='darwin':
    # Desktop launches sometimes omit Homebrew. Prefer explicitly configured tools.
    os.environ['PATH']=os.pathsep.join([os.environ.get('PATH',os.defpath),'/opt/homebrew/bin','/usr/local/bin'])
import director, audit, review, find_refs
ROOT=(Path(sys.argv[1]) if len(sys.argv)>1 else Path.home()/'Documents'/'Codex').resolve()
integer={'type':'integer'}
number={'type':'number'}
path_arg={'type':'string','description':'Absolute path under '+str(ROOT)}
array={'type':'array','items':integer}
tools=[]
def tool(name,description,properties,required,*,external=False):
    tools.append({'name':name,'description':description,
        'inputSchema':{'type':'object','properties':properties,'required':required,'additionalProperties':False},
        'annotations':{'readOnlyHint':True,'destructiveHint':False,'openWorldHint':external}})
tool('estimate_film','Estimate shot count, frames, hours of rendering and storage for a Blender film. Use measured render seconds and bytes per frame.',
    {'seconds':number,'fps':integer,'shot_seconds':number,'seconds_per_frame':number,'bytes_per_frame':integer},['seconds'])
tool('film_timeline','Read a Blender Director film.json. Return sequence names, shot positions, lengths and art direction, up to 50 shots per request.',
    {'path':path_arg,'offset':integer,'limit':integer},['path'])
tool('inspect_animation','Inspect a trusted saved Blender shot. Optional checks include reference travel and timing, motion of named landmarks, plant, contact, overlap, in_frame, screen_contact, framing and tangency for characters or objects.',
    {'path':path_arg,'first':integer,'last':integer,'step':integer,'rules':{'type':'object'}},['path'])
tool('review_frames','View numbered frames from a local rendered animation as a single contact sheet. Use a frame list in playback order. Default first label 1.',
    {'path':path_arg,'frames':array,'start':integer,'columns':integer,'width':integer},['path','frames'])
tool('video_info','Check picture dimensions, duration, frame rate, frame count and sound streams on a local rendered film.',
    {'path':path_arg},['path'])
tool('find_motion_references','Find local motion studies or use online=true for YouTube. Run the returned web_query with web search and supply matching URLs in urls. Inspect playback before using a reference. Commons is optional. Use only generic public action terms.',
     {'query':{'type':'string','maxLength':250},'path':path_arg,'online':{'type':'boolean','default':False},
      'provider':{'type':'string','enum':['youtube','commons'],'default':'youtube'},
      'urls':{'type':'array','items':{'type':'string'},'maxItems':10},
      'limit':{'type':'integer','minimum':1,'maximum':30}},['query'],external=True)
def file(a,suffixes):
    p=Path(a['path']).resolve(strict=True)
    if not p.is_relative_to(ROOT) or not p.is_file() or p.suffix.lower() not in suffixes:
        raise ValueError('Use a supported file in '+str(ROOT))
    return p
def call(name,a):
    if name=='estimate_film':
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
        answer=find_refs.search(a['query'],roots=roots,online=a.get('online',False),limit=a.get('limit',10),
                                provider=a.get('provider','youtube'),urls=a.get('urls',[]))
    elif name=='film_timeline':
        p=file(a,['.json'])
        if p.name!='film.json' or p.stat().st_size>16*1024**2:raise ValueError('Use a film.json under 16 MiB')
        f=director.validate(director.load(p))
        s=list(director.timeline(f));off=max(a.get('offset',0),0)
        answer=dict(fps=f['fps'],total_shots=len(s),total_frames=sum(row['frames'] for row in s),
            shots=[{k:row[k] for k in ('id','sequence','offset','frames','style','start') if k in row} for row in s[off:off+min(50,max(1,a.get('limit',25)))]])
    elif name=='inspect_animation':
        p=file(a,['.blend'])
        answer=audit.inspect(p,a.get('first'),a.get('last'),a.get('rules'),a.get('step',1),timeout=100)
    elif name in ('review_frames','video_info'):
        p=file(a,['.mov','.mp4','.mkv','.m4v','.webm','.ogv','.gif'])
        if name=='review_frames':
            img=review.sheet(p,a['frames'],a.get('start',1),a.get('width',320),a.get('columns',3))
            return [{'type':'image','mimeType':'image/jpeg','data':base64.b64encode(img).decode()}]
        answer=director.probe(p)
    else:raise ValueError('Unknown tool')
    return [{'type':'text','text':json.dumps(answer,allow_nan=False)}]
def main():
    for line in sys.stdin:
        req={}
        try:
            req=json.loads(line)
            if 'id' not in req:continue
            method=req['method'];params=req.get('params',{})
            if method=='initialize':
                v=params.get('protocolVersion')
                if v not in ('2024-11-05','2025-03-26','2025-06-18','2025-11-25'):v='2025-11-25'
                result=dict(protocolVersion=v,capabilities={'tools':{'listChanged':False}},serverInfo={'name':'blender-director','version':'1.1.0'})
            elif method=='ping':result={}
            elif method=='tools/list':result={'tools':tools}
            elif method=='tools/call':
                try:result={'content':call(params['name'],params.get('arguments',{}))}
                except Exception as e:result={'isError':True,'content':[{'type':'text','text':str(e)[:2400]}]}
            else:raise LookupError('Method not found')
            response=dict(jsonrpc='2.0',id=req['id'],result=result)
        except Exception as exc:
            response=dict(jsonrpc='2.0',id=req.get('id') if isinstance(req,dict) else None,error={'code':-32601 if isinstance(exc,LookupError) else -32600,'message':str(exc)})
        print(json.dumps(response,separators=(',',':')),flush=True)
if __name__=='__main__':main()
