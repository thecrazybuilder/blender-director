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
    for name in (*sorted(code), *polyhaven.paths(root), *people.paths(root), *moves.paths(root)):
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


def run(args, root):
    film = d.validate(d.load(root / "film.json"))
    inputs = collect(root, film)
    shots = list(d.timeline(film))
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

    current = None
    try:
        builder = d.blender_digest()
        renderer = d.renderer_stamp()
        hashes = []
        sources = inputs.copy()
        for shot in shots:
            current = shot["id"]
            reuse = (d.built(root, film, shot, builder) and
                     d.ready(d.cache(root, film, shot, args.final, args.width), renderer))
            if not reuse:
                if ((args.max_shots and record["new_shots"] >= args.max_shots) or
                        (args.minutes and time.monotonic()-start >= args.minutes*60)):
                    checkpoint("paused", current, reason="batch limit")
                    return
                if shutil.disk_usage(root).free < args.reserve_mib * 1024**2:
                    checkpoint("paused", current, reason="free disk space below reserve")
                    return
                checkpoint("building", current)
                since = time.monotonic()
                d.build(root, film, [shot])
                checkpoint("rendering", current)
                d.render(root, film, [shot], args.final, args.width, not args.keep_frames)
                record["new_shots"] += 1
                record["seconds_rendering"] = round(record["seconds_rendering"] + time.monotonic()-since, 3)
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
    cli.add_argument("--max-shots", type=int, help="Stop before starting another new shot after this count")
    cli.add_argument("--minutes", type=float, help="Soft time limit, checked between shots")
    cli.add_argument("--reserve-mib", type=int, default=512)
    cli.add_argument("--keep-frames", action="store_true")
    cli.add_argument("--no-archive", action="store_true")
    args = cli.parse_args()
    if (args.width < 4 or args.width % 2 or args.reserve_mib < 0 or
            (args.minutes is not None and not args.minutes > 0) or
            (args.max_shots is not None and args.max_shots < 1)):
        cli.error("Use an even width, positive batch limits and nonnegative disk reserve")
    signal.signal(signal.SIGTERM, stop)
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
