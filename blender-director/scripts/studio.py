"""Film production for the MCP server: plan, write stage code, render in the background, report progress.

Every path is checked against the workspace by the caller or here. Rendering runs job.py in its own
process, so it outlives the chat that started it.
"""
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import subprocess
import sys
import time

import director
from job import claim

HERE = Path(__file__).resolve().parent
TEXT = {".py", ".json", ".md", ".txt"}
GENERATED = director.GENERATED
MAX_TEXT = 1024**2
_started = {}


def new_folder(root, name):
    """A new film folder strictly inside the workspace."""
    path = Path(name).expanduser()
    path = (path if path.is_absolute() else root/path).resolve()
    if path == root or not path.is_relative_to(root) or any(p.startswith(".") for p in path.relative_to(root).parts):
        raise ValueError(f"Choose a visible folder inside {root}")
    return path


def film_folder(root, name):
    path = new_folder(root, name)
    path = path.parent if path.name == "film.json" else path
    if path == root or not (path/"film.json").is_file():
        raise ValueError(f"No film.json in {path}. Use create_film or list_films.")
    return path


def films(root, limit=50):
    """Newest first. Skip hidden and generated folders and stop at a practical depth."""
    found = []
    for folder, children, files in os.walk(root):
        here = Path(folder)
        if "film.json" in files:
            found.append(here)
            children.clear()
            continue
        deep = len(here.relative_to(root).parts) >= 4
        children[:] = [] if deep else [c for c in children if not c.startswith(".") and c not in GENERATED | {"node_modules"}]
    found.sort(key=lambda p: (p/"film.json").stat().st_mtime, reverse=True)
    rows = []
    for path in found[:limit]:
        row = dict(film=path.relative_to(root).as_posix())
        try:
            plan = director.validate(director.load(path/"film.json"))
            row.update(title=plan.get("title"), shots=len(plan["shots"]), seconds=round(director.length(plan)/plan["fps"], 3))
        except (OSError, ValueError, KeyError, TypeError) as error:
            row["problem"] = f"Invalid film.json: {error}"
        rows.append(row)
    return dict(films=rows, total=len(found))


def _source(film, name):
    """Resolve an authored text file. Generated folders and hidden files stay off limits."""
    rel = PurePosixPath(name)
    if (not rel.parts or rel.is_absolute() or "\\" in name or ":" in name or ".." in rel.parts
            or any(p.startswith(".") for p in rel.parts) or rel.parts[0] in GENERATED):
        raise ValueError("Use a visible path inside the film, such as stage.py or sets/station.py")
    if rel.suffix.lower() not in TEXT:
        raise ValueError(f"Use one of these text types: {', '.join(sorted(TEXT))}")
    path = film/rel
    if path.resolve() != path:
        raise ValueError("Symlinks are not allowed inside a film")
    return path


def read(film, name):
    path = _source(film, name)
    if not path.is_file():
        raise ValueError(f"{name} does not exist in this film")
    if path.stat().st_size > MAX_TEXT:
        raise ValueError("File is over 1 MiB")
    return dict(name=name, content=path.read_text(encoding="utf-8"))


def write(film, name, content, replace=False):
    path = _source(film, name)
    if len(content.encode()) > MAX_TEXT:
        raise ValueError("Keep each file under 1 MiB")
    # The runner's own modules come first on the import path, so a same-named helper would never load.
    if path.suffix == ".py" and path.parent == film and director.reserved(path.stem):
        raise ValueError(f"{path.name} would clash with a built-in module. Choose another name, such as film_{path.name}")
    if path.exists() and not replace:
        raise ValueError(f"{name} exists. Read it first, then pass replace=true to overwrite it.")
    answer = dict(name=name, saved=str(path))
    if path == film/"film.json":
        plan = json.loads(content)
        try:
            director.validate(plan)
        except KeyError as error:
            raise ValueError(f"film.json needs the field {error}") from None
        frames = sum(s["frames"] for s in plan["shots"])
        answer.update(shots=len(plan["shots"]), frames=frames, seconds=round(director.length(plan)/plan["fps"], 3))
    elif path.suffix == ".py":
        compile(content, name, "exec")  # Report syntax errors now. Nothing runs until start_render.
        plan = director.load(film/"film.json")
        listed = [*plan.get("assets", []), *(a for s in plan["shots"] for a in s.get("assets", []))]
        if name not in listed and name not in {s.get("script", "stage.py") for s in plan["shots"]}:
            answer["note"] = (f"If a stage imports {name}, add it to assets in film.json. "
                              "Otherwise later edits will not rebuild finished shots.")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name+".writing")
    temp.write_text(content, encoding="utf-8", newline="\n")
    temp.replace(path)
    return answer


def _running(film):
    process = _started.get(film)
    if process and process.poll() is None:
        return True
    lock = film/".director.lock"
    if not lock.exists():
        return False
    with lock.open("a") as handle:
        try:
            claim(handle, .2)
            return False
        except OSError:
            return True


def start(film, *, final=False, width=640, max_shots=None, shots=()):
    if _running(film):
        raise ValueError("A render is already running for this film. Use render_status or stop_render.")
    plan = director.validate(director.load(film/"film.json"))
    missing = sorted({name for s in plan["shots"] for name in [s.get("blend") or s.get("script", "stage.py")]
                      if not (film/name).is_file()})
    if missing:
        raise ValueError(f"Write {', '.join(missing[:5])} before rendering")
    progress = film/"progress"
    progress.mkdir(exist_ok=True)
    (progress/"running.json").unlink(missing_ok=True)
    command = [sys.executable, str(HERE/"job.py"), str(film), *(["--final"] if final else ["--width", str(width)])]
    if max_shots:
        command += ["--max-shots", str(max_shots)]
    if shots:
        director.select(plan, ",".join(shots))
        command += ["--ids", ",".join(shots)]
    options = (dict(creationflags=subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt"
               else dict(start_new_session=True))
    with (progress/"render.log").open("wb") as log:
        _started[film] = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                          cwd=film, env=dict(os.environ, PYTHONUTF8="1"), **options)
    return dict(started=True, mode="final" if final else f"draft-{width}",
                frames=sum(s["frames"] for s in plan["shots"]), next="Call render_status with wait_seconds=45.")


def _failure(log):
    """The first traceback names the cause. Later ones only repeat that a child process failed."""
    at = log.find("Traceback (most recent call last)")
    if at < 0:
        found = re.search(r"^.*: error: .*$", log, re.M)
        return found[0] if found else None
    if log.rstrip().rsplit("\n", 1)[-1].startswith("KeyboardInterrupt"):
        return None
    before = [line for line in log[:at].splitlines() if line.strip()][-5:]
    first = log[at:].split("\nTraceback ", 1)[0]
    return "\n".join([*before, first[:300] + "\n...\n" + first[-1800:] if len(first) > 2100 else first]).strip()


def status(film):
    """Combine the live lock, the last checkpoint and the log of the last render."""
    running = _running(film)
    progress = film/"progress"
    log = progress/"render.log"
    records = sorted(progress.glob("*/status.json"), key=lambda p: p.stat().st_mtime)
    answer = dict(running=running, phase="starting" if running else "not started")
    fresh = bool(records)
    if running and records:  # Ignore the previous run's checkpoint until this one writes its own.
        holder = progress/"running.json"
        fresh = holder.exists() and records[-1].stat().st_mtime >= holder.stat().st_mtime
    record = director.load(records[-1]) if fresh else {}
    keep = ("mode", "phase", "shot", "shots", "frames_done", "total_frames", "estimated_remaining_seconds",
            "reason", "updated_utc", "review_flags")
    answer.update({k: record[k] for k in keep if record.get(k) is not None})
    error = None if running or not log.exists() else _failure(log.read_text(encoding="utf-8", errors="replace"))
    if error:
        answer.update(phase="failed", error=error, next="Fix the cause, then call start_render to resume.")
        answer.pop("reason", None)
    if record.get("completed"):
        answer["completed_shots"] = len(record["completed"])
        answer["latest_shots"] = _media(film, record)
    if not error and record.get("delivery"):
        out = film/record["delivery"]
        answer.update(movie=str(out/"film.mp4"), project=str(out/"project.zip"),
                      next="Review the movie with review_frames before calling it finished.")
    return answer


def _media(film, record):
    plan = director.validate(director.load(film/"film.json"))
    final = record["mode"] == "final"
    width = 640 if final else int(record["mode"].removeprefix("draft-"))
    rows = []
    for shot in director.timeline(plan):
        if shot["id"] in record["completed"][-5:]:
            try:
                movie = director.cache(film, plan, shot, final, width)/"movie.mp4"
            except OSError:
                continue
            rows.append(dict(id=shot["id"], scene=str(director.source(film, shot)),
                             movie=str(movie) if movie.is_file() else "changed since this render"))
    return rows


def wait(film, seconds, stopping):
    """Return at the next finished shot, a phase that ends the job, or the time limit."""
    deadline = time.monotonic()+seconds
    first = status(film)
    while first["running"] and time.monotonic() < deadline and not stopping.wait(.5):
        now = status(film)
        if not now["running"] or now.get("frames_done", 0) > first.get("frames_done", 0):
            return now
    return status(film)


def stop(film):
    """Interrupt the job. Finished shots and verified frames stay available to resume."""
    if not _running(film):
        return dict(stopped=False, reason="Nothing is rendering for this film")
    holder = film/"progress"/"running.json"
    process = _started.get(film)
    pid = director.load(holder)["pid"] if holder.exists() else process.pid if process else None
    if pid is None:
        raise ValueError("The render is still starting. Try again in a few seconds.")
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    else:
        # Signal a whole group only when the job leads it, never the user's own terminal group.
        send = os.killpg if os.getpgid(pid) == pid else os.kill
        for sig, patience in ((signal.SIGINT, 10), (signal.SIGTERM, 5)):
            try:
                send(pid, sig)
            except ProcessLookupError:
                break
            deadline = time.monotonic()+patience
            while _running(film) and time.monotonic() < deadline:
                time.sleep(.1)
            if not _running(film):
                break
    return dict(stopped=not _running(film), next="Call start_render with the same mode to resume.")
