from pathlib import Path
import sys,subprocess,time,re,json
base=Path(__file__).resolve().parent
skill=base.parent.parent/'blender-director'/'scripts'
if not skill.exists():skill=Path.home()/'.codex/skills/blender-director/scripts'
started=time.monotonic()
frames=[]
with subprocess.Popen([sys.executable,str(skill/'preview.py'),str(base/'Until Monday.blend'),'--final','--out',str(base/'render')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
    for line in proc.stdout:
        match=re.match(r'(\d+):(\d+\.\d+)\s+render\s+\| Saved:',line)
        if match:frames.append(60*int(match[1])+float(match[2]))
        print(round(time.monotonic()-started,3),line.rstrip(),flush=True)
    if proc.wait():raise SystemExit(proc.returncode)
elapsed=time.monotonic()-started
print('ELAPSED',elapsed,'FRAME_COUNT',len(frames))
record={'elapsed_seconds':elapsed,'frame_save_times':frames}
if len(frames)==240:
    record.update(first_save=frames[0],last_save=frames[-1],shots=[round(frames[b-1]-(frames[a-2] if a>1 else 0),3) for a,b in ((1,46),(47,89),(90,155),(156,204),(205,240))])
(base/'timing.json').write_text(json.dumps(record,indent=2))
