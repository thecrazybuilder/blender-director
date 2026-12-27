"""Build films shot by shot in a persistent workspace and resume after an interruption."""
import argparse
from contextlib import contextmanager
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from zipfile import ZipFile, ZIP_DEFLATED

import studio_cast
import director as d
import faults
import moves
import people
import polyhaven
from preview import lock_output
import review


def project_inputs(film):
    """Only the explicit production inputs, never a recursive copy of the workspace."""
    names = {"film.json", *film.get("assets", [])}
    names.update(film[k] for k in ("mix", "score") if film.get(k))
    for shot in film["shots"]:
        names.update(shot.get("assets", []))
        names.add(shot.get("blend") or shot.get("script", "stage.py"))
        if shot.get("audio"):
            names.add(shot["audio"])
    return sorted(names)


def local_file(root, name):
    rel = Path(name)
    if (not rel.parts or rel.is_absolute() or ":" in name or "\\" in name or
            any(c.startswith(".") or c == "__pycache__" for c in rel.parts) or
            rel.suffix.lower() in {".key", ".pem", ".p12", ".pfx", ".env"}):
        raise ValueError(f"Use a project-relative production file for {name!r}")
    src = root / rel
    if not src.is_file() or src.resolve() != src:
        raise ValueError(f"Missing input or symlink, copy it into the project: {name}")
    return src


def collect(root, plan):
    # Validate all files before starting expensive work. Imported Python helpers are found.
    # Other files, such as textures, must be explicitly declared in the plan's assets.
    files = {}
    for name in project_inputs(plan):
        src = local_file(root, name)
        files[src.relative_to(root).as_posix()] = d.digest(src)
    code = {p.relative_to(root).as_posix() for s in plan["shots"] if not s.get("blend") for p in d._stage_code(root, plan, s)}
    cast = studio_cast.paths(root)
    if cast and (root / "CREDITS.txt").is_file():
        cast.append("CREDITS.txt")   # An input to the combined credits and the delivery revision.
    for name in (*sorted(code), *polyhaven.paths(root), *people.paths(root), *moves.paths(root), *cast):
        files[name] = d.digest(local_file(root, name))
    return files


def archive(root, files, dest):
    """Create a new source archive. Never replace an existing delivery."""
    if dest.exists():
        raise FileExistsError(dest)
    tmp = dest.with_suffix(".partial")
    with ZipFile(tmp, "w", compression=ZIP_DEFLATED, compresslevel=3) as zf:
        for name, sha in sorted(files.items()):
            src = local_file(root, name)
            if d.digest(src) != sha:
                raise ValueError(f"Source changed during packaging: {name}")
            zf.write(src, "film/" + name)
        zf.writestr("files.json", json.dumps(files, indent=2))
    tmp.replace(dest)


def together(asked=None):
    """How many shots to make at once. Part of the work on every frame uses a single core, and each Blender needs a few gigabytes."""
    if asked:
        return asked
    try:
        memory = os.sysconf("SC_PHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")/1e9
    except (AttributeError, ValueError, OSError):       # Windows does not tell.
        return 1
    return max(1, min(3, (os.cpu_count() or 1)//2, int(memory/7.5)))


class Crew:
    """Makes several shots at once, each in a process of its own."""

    def __init__(self, args, root):
        self.running = {}
        self.command = [sys.executable, str(Path(__file__).resolve()), str(root), *(["--final"] if args.final else ["--width", str(args.width)]),
                        *(["--keep-frames"] if args.keep_frames else []), "--only"]

    def start(self, name):
        self.running[name] = subprocess.Popen([*self.command, name])

    def finished(self):
        """The shots that have ended since the last call. Raises for one that failed."""
        ended = [name for name, child in self.running.items() if child.poll() is not None]
        for name in ended:
            code = self.running.pop(name).returncode
            if code:
                raise RuntimeError(f"Shot {name} failed. The first error above says why." if code > 0 else f"Shot {name} was stopped by the system, most likely because "
                                   "memory ran out. Run the command again with --at-once 1.")
        return ended

    def stop(self):
        for child in self.running.values():
            child.terminate()
        for child in self.running.values():
            child.wait()


def one(args, root):
    """Build and render a single shot. Called by a Crew."""
    film = d.validate(d.load(root / "film.json"))
    shot = d.select(film, args.only)
    d.build(root, film, shot)
    d.render(root, film, shot, args.final, args.width, not args.keep_frames)


def run(args, root):
    film = d.validate(d.load(root / "film.json"))
    inputs = collect(root, film)
    shots = list(d.timeline(film))
    chosen = {s["id"] for s in d.select(film, args.ids)}
    total = sum(s["frames"] for s in shots)
    style = "final" if args.final else f"draft-{args.width}"
    state = root / "progress" / style
    state.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    record = dict(mode=style, total_frames=total, shots=len(shots), completed=[],
                  frames_done=0, new_shots=0, seconds_rendering=0, new_frames=0)

    def checkpoint(phase, shot=None, **extra):
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        left = total - record["frames_done"]
        avg = record["seconds_rendering"] / record["new_frames"] if record["new_frames"] else None
        info = dict(record, phase=phase, shot=shot, updated_utc=now,
                    free_bytes=shutil.disk_usage(root).free,
                    elapsed_seconds=round(time.monotonic()-start, 2),
                    estimated_remaining_seconds=round(avg*left) if avg else None, **extra)
        d.save(state / "status.json", info)
        print(f'{phase} {shot or ""} | {info["frames_done"]}/{total} frames', flush=True)

    current, crew = None, Crew(args, root)
    try:
        builder = d.blender_digest()
        renderer = d.renderer_stamp()
        hashes = []
        sources = inputs.copy()
        made = {s["id"] for s in shots if d.built(root, film, s, builder) and d.ready(d.cache(root, film, s, args.final, args.width), renderer)}
        fresh = [s["id"] for s in shots if s["id"] in chosen-made]
        many, begun, since = min(together(args.at_once), len(fresh)), 0, time.monotonic()

        def limit():
            """Why no other shot should start, if that is so."""
            if (args.max_shots and begun >= args.max_shots) or (args.minutes and time.monotonic()-start >= args.minutes*60):
                return "batch limit"
            return "free disk space below reserve" if shutil.disk_usage(root).free < args.reserve_mib * 1024**2 else None
        for shot in shots:
            current = shot["id"]
            if current not in chosen:
                continue
            reuse = current in made
            if not reuse and many > 1:
                while current not in made:
                    before = begun
                    while fresh and len(crew.running) < many and not limit():
                        crew.start(fresh.pop(0))
                        begun += 1
                    if not crew.running:
                        checkpoint("paused", current, reason=limit())
                        return
                    if begun > before:
                        checkpoint("rendering" if record["new_shots"] else "building", ", ".join(crew.running))
                    time.sleep(.2)
                    made.update(crew.finished())
            elif not reuse:
                if limit():
                    checkpoint("paused", current, reason=limit())
                    return
                begun += 1
                checkpoint("building", current)
                d.build(root, film, [shot])
                checkpoint("rendering", current)
                d.render(root, film, [shot], args.final, args.width, not args.keep_frames)
            if not reuse:
                record["new_shots"] += 1
                record["seconds_rendering"] = round(time.monotonic()-since, 3)
                record["new_frames"] += shot["frames"]
            directory = d.cache(root, film, shot, args.final, args.width)
            if not d.ready(directory, renderer):
                raise ValueError(f"Missing or changed media for {current}")
            src = d.source(root, shot)
            sources[src.relative_to(root).as_posix()] = d.digest(src)
            if not shot.get("blend"):
                meta = src.with_suffix(".json")
                sources[meta.relative_to(root).as_posix()] = d.digest(meta)
            hashes.append(d.digest(directory / "verified.json"))
            record["completed"].append(current)
            record["frames_done"] += shot["frames"]
            checkpoint("reused" if reuse else "saved", current)
        current = None
        if len(chosen) < len(shots):
            checkpoint("paused", reason="only the chosen shots were wanted")
            return
        if collect(root, film) != inputs:
            raise ValueError("Project inputs changed. Resume to refresh affected shots.")
        version = d.hashobj([sources, hashes, style, d.digest(Path(d.__file__)), d.digest(Path(d.grade.__file__))])[:20]
        out = root / "deliveries" / f"{style}-{version}"
        out.mkdir(parents=True, exist_ok=True)
        movie = out / "film.mp4"
        checkpoint("assembling")
        receipt = out / "export.json"
        if not movie.exists():
            d.assemble(root, film, args.final, args.width, movie)
            d.save(receipt, {"sha256": d.digest(movie)})
        elif not receipt.exists() or d.load(receipt)["sha256"] != d.digest(movie):
            raise ValueError(f"Preserving an unrecognized movie at {movie}. Move it before resuming.")
        checkpoint("reviewing")
        cuts = [s["offset"]+1 for s in shots]
        report = review.scan(movie, cuts)
        if report["frames"] != d.length(film):
            raise ValueError("Decoded length differs from the plan")
        report["movie"] = movie.name
        try:
            report["faults"] = faults.film(root, movie=movie)
        except (RuntimeError, OSError, ValueError) as error:
            report["faults"] = [dict(fault="The scenes could not be checked", **{"try": str(error)})]
        d.save(out / "review.json", report)
        credits = studio_cast.export_credits(root, out)
        if credits:
            print(f"CREDIT the artists wherever this film is shown. The lines are in {credits.name} beside it.", flush=True)
        frames = sorted({1+round((report["frames"]-1)*i/11) for i in range(12)})
        (out / "overview.jpg").write_bytes(review.sheet(movie, frames))
        if not args.no_archive:
            source_zip = out / "project.zip"
            if not source_zip.exists():
                archive(root, sources, source_zip)
        warnings = {k:v for k,v in report["totals"].items() if v and k != "marked_cuts"}
        if report["faults"]:
            warnings["faults"] = report["faults"]
        for flaw in report["faults"]:
            print(f'LOOK AT {flaw.get("shot", "")} {flaw["fault"]}. {flaw["try"]}.', flush=True)
        checkpoint("exported", delivery=str(out.relative_to(root)), review_flags=warnings)
        print(out, flush=True)
    except (Exception, KeyboardInterrupt) as error:
        crew.stop()
        checkpoint("interrupted", current, reason=str(error) or type(error).__name__)
        raise


def claim(lock, patience):
    """Take a film's lock. A status check holds it for an instant and a render until it ends, so retry briefly."""
    deadline = time.monotonic()+patience
    while True:
        try:
            return lock_output(lock)
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.02)


@contextmanager
def awake():
    """Keep a Mac or Windows computer from sleeping by itself. The screen may still turn off.

    Both systems drop the request when this process ends, even after a crash. A failure here never stops a render."""
    helper = windows = None
    try:
        if sys.platform == "darwin":
            helper = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())], stdin=subprocess.DEVNULL,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif sys.platform == "win32":
            import ctypes
            windows = ctypes.windll.kernel32.SetThreadExecutionState
            windows(0x80000001)  # Continuous, system required.
    except OSError as error:
        print(f"Could not keep the computer awake: {error}", flush=True)
    try:
        yield
    finally:
        if helper:
            helper.terminate()
            helper.wait()
        if windows:
            windows(0x80000000)


def stop(*_):
    """Leave as after Ctrl+C, so that Blender stops too and the checkpoint is saved."""
    raise KeyboardInterrupt("Stopped")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=d.project)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--final", action="store_true")
    mode.add_argument("--width", type=int, default=640)
    cli.add_argument("--ids", help="Make only these shots, separated by commas, without putting the movie together")
    cli.add_argument("--at-once", type=int, help="Shots to make at the same time. By default as many as the memory and the processor allow, up to 3")
    cli.add_argument("--only", help=argparse.SUPPRESS)
    cli.add_argument("--max-shots", type=int, help="Stop before starting another new shot after this count")
    cli.add_argument("--minutes", type=float, help="Soft time limit, checked between shots")
    cli.add_argument("--reserve-mib", type=int, default=512)
    cli.add_argument("--keep-frames", action="store_true")
    cli.add_argument("--no-archive", action="store_true")
    args = cli.parse_args()
    if (args.width < 4 or args.width % 2 or args.reserve_mib < 0 or
            (args.minutes is not None and not args.minutes > 0) or
            (args.max_shots is not None and args.max_shots < 1) or (args.at_once is not None and args.at_once < 1)):
        cli.error("Use an even width, positive batch limits and nonnegative disk reserve")
    signal.signal(signal.SIGTERM, stop)
    if args.only:                                       # Part of a job that holds the lock.
        try:
            return one(args, args.project)
        except KeyboardInterrupt:
            sys.exit(130)
    os.environ["BLENDER_DIRECTOR_JOB"] = str(os.getpid())           # Blender stops when this process is gone. See preview.py.
    root = args.project
    if not (root / "film.json").is_file():
        cli.error("Expected a film project containing film.json")
    with (root / ".director.lock").open("a") as lock:
        try:
            claim(lock, 2)
        except OSError:
            cli.error("Another production is active in this folder")
        # Lets another process find the lock holder. Only meaningful while the lock is held.
        holder = root / "progress" / "running.json"
        holder.parent.mkdir(exist_ok=True)
        d.save(holder, {"pid": os.getpid()})
        try:
            with awake():
                run(args, root)
        except KeyboardInterrupt:
            print("Stopped. Finished shots and frames are kept. Run the same command again to go on.", flush=True)
            sys.exit(130)
        finally:
            holder.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
