#!/usr/bin/env python3
"""Render a Blender movie or inclusive frame range. Requires Blender 5.2+ and FFmpeg."""
import argparse
import hashlib
import json
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from director import require_blender, render_profile
import media

RATE = 48000
ID = "blender-director-preview-v1"
MAX_REPAIRS = 2


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blend", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="Dedicated folder for movie.mp4, preview.json, optional mix.wav and cache")
    parser.add_argument("--range", type=int, nargs=2, metavar=("FIRST", "LAST"), help="Native frames, inclusive. Default is the full scene")
    parser.add_argument("--width", type=int, help="Even output width in pixels. Defaults to 640 for drafts or scene width for finals")
    parser.add_argument("--final", action="store_true", help="Keep scene quality and use a higher bitrate encode")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--audio", type=Path, help="Replacement full-scene audio aligned to scene.frame_start")
    group.add_argument("--mute", action="store_true", help="Produce a video-only MP4")
    parser.add_argument("--purge-frames", action="store_true", help="Remove this render's cached frames after a successful full decode")
    args = parser.parse_args(argv)
    if args.width is not None and (args.width < 4 or args.width % 2):
        parser.error("--width must be an even number of at least 4")
    if args.range and args.range[0] > args.range[1]:
        parser.error("--range FIRST must be <= LAST")
    for name in ["blend", "audio", "out"]:
        p = getattr(args, name)
        if p:
            setattr(args, name, p.expanduser().resolve())
    if not args.blend.is_file() or args.blend.suffix.lower() != ".blend":
        parser.error("Pass an existing .blend file")
    if args.audio and not args.audio.is_file():
        parser.error("External mix does not exist")
    return args


def digest(path):
    with path.open("rb") as fd:
        if hasattr(hashlib, "file_digest"):
            return hashlib.file_digest(fd, "sha256").hexdigest()
        h = hashlib.sha256()
        for block in iter(lambda: fd.read(2**20), b""):
            h.update(block)
        return h.hexdigest()


def dependency_fingerprints(source, filenames):
    """Relocating a whole shot preserves progress. Replacing linked content must not."""
    deps = []
    for filename in set(filenames):
        p = Path(filename)
        if not p.is_file():
            continue
        try:
            name = Path(os.path.relpath(p, source.parent))
        except ValueError:  # External file lives on another Windows volume.
            name = p
        deps.append([name.as_posix(), digest(p)])
    return sorted(deps)


def lock_output(lock):
    # Both locks are released on close, including when the process terminates.
    if os.name == "nt":
        import msvcrt
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def frame_path(cache, f):
    return cache / f"{f:08d}.png"


def read_log(cache):
    journal = cache / "frames.log"
    checksums = {}
    if journal.is_file():
        for line in journal.read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].removeprefix("-").isdecimal() and len(parts[1]) == 64:
                checksums[int(parts[0])] = parts[1]
    return checksums


def frame_digest(path, width, height):
    """Check Blender's PNG header and end marker before trusting even a logged digest."""
    if path.is_symlink():
        raise ValueError(f"Refusing a symlinked frame: {path}")
    try:
        if not stat.S_ISREG(path.stat().st_mode):
            raise ValueError(f"Expected a regular frame file: {path}")
        with path.open("rb") as src:
            header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height)
            if src.read(24) != header:
                return None
            src.seek(-12, os.SEEK_END)
            if src.read(12) != b"\x00\x00\x00\x00IEND\xaeB`\x82":
                return None
            src.seek(0)
            if hasattr(hashlib, "file_digest"):
                return hashlib.file_digest(src, "sha256").hexdigest()
            return digest(path)
    except FileNotFoundError:
        return None


def failed_frames(cache, cfg):
    """Check the full inclusive range, including holes at either end of the sequence."""
    if cache.is_symlink() or (cache / "frames.log").is_symlink():
        raise ValueError("Refusing a symlinked cache")
    known = read_log(cache)
    bad = []
    for frame in range(cfg["start"], cfg["end"] + 1):
        actual = frame_digest(frame_path(cache, frame), cfg["width"], cfg["height"])
        if not actual or actual != known.get(frame):
            bad.append(frame)
    return bad


def mix_scene(bpy, s, first, last, samples, target):
    # Blender 5.2 runs mixdown asynchronously, sometimes appending a partial audio block.
    if samples * 8 > 2**32 - 4096:
        raise ValueError("Mix this audio in shorter shot ranges or pass an external full-scene WAV")
    s.render.ffmpeg.audio_mixrate = RATE
    s.frame_start, s.frame_end = first, last
    s.frame_set(first)
    result = bpy.ops.sound.mixdown("EXEC_DEFAULT", filepath=str(target), check_existing=False,
                                  container="WAV", codec="PCM", channels="STEREO", format="F32",
                                  mixrate=RATE, accuracy=1024)
    if "FINISHED" not in result:
        raise RuntimeError(f"Mixdown failed: {result}")
    deadline = time.monotonic() + max(45, samples / RATE)
    while time.monotonic() < deadline:
        if target.exists() and target.stat().st_size >= (samples - 2) * 8:
            with target.open("rb") as f:
                header = f.read(512)
            i = header.find(b"data")
            if i >= 0 and int.from_bytes(header[i + 4:i + 8], "little") >= (samples - 2) * 8:
                return
        time.sleep(.1)
    raise RuntimeError("Blender did not finish mixing audio. Check linked files or supply --audio with a full-scene WAV.")


def check_repair_cache(temp, cache):
    expected = temp / "expected-cache"
    if expected.exists() and expected.read_text() != cache.name:
        raise RuntimeError("Render inputs changed during recovery. Start a new run.")


def draft(s):
    """Fewer samples and no motion blur, for a quick look."""
    s.render.use_motion_blur = False
    if s.render.engine == "BLENDER_EEVEE":
        s.eevee.taa_render_samples = min(4, s.eevee.taa_render_samples)
    elif s.render.engine == "CYCLES":
        s.cycles.samples = min(8, s.cycles.samples)


def deserted(parent):
    """Whoever started this render is gone, so nobody will use it. Windows has no cheap way to tell."""
    if os.name == "nt":
        return False
    if os.getppid() != parent:
        return True
    try:
        os.kill(int(os.environ.get("BLENDER_DIRECTOR_JOB") or parent), 0)
    except ProcessLookupError:
        return True
    except OSError:
        pass
    return False


def render(args, temp):
    import bpy
    import fabric
    bpy.ops.wm.open_mainfile(filepath=str(args.blend), load_ui=False, use_scripts=False)
    if bpy.app.autoexec_fail:
        raise RuntimeError("Scene relies on disabled scripts or drivers. Use a baked copy.")
    s = bpy.context.scene
    r = s.render
    start, end = s.frame_start, s.frame_end
    first, last = args.range or (start, end)
    if not start <= first <= last <= end:
        raise ValueError(f"Use an inclusive frame interval within {start} to {end}")
    # Keep the nominal rational rate, including 24000/1001 etc.
    fps = Fraction(r.fps, 1) / Fraction(round(r.fps_base, 6)).limit_denominator(1000000)
    offset = round((first - start) * RATE / fps)
    samples = round((last + 1 - start) * RATE / fps) - offset
    if r.use_multiview or (r.use_border and r.use_crop_to_border):
        raise ValueError("Use a single view without a cropped render border")
    # File Output nodes can otherwise write to locations specified inside the source project.
    for tree in bpy.data.node_groups:
        for node in tree.nodes:
            if node.type == "OUTPUT_FILE":
                node.mute = True
                if not node.mute:
                    raise RuntimeError("Unable to disable a file output node")
    ratio = r.resolution_y / r.resolution_x
    w = args.width or (r.resolution_x * r.resolution_percentage // 100 if args.final else 640)
    w = max(4, w + w % 2)
    h = max(4, 2 * round(w * ratio / 2))
    r.resolution_percentage, r.resolution_x, r.resolution_y = 100, w, h
    if not args.final:
        draft(s)
    ed = s.sequence_editor
    strips = list(ed.strips_all) if ed and r.use_sequencer else []
    has_audio = any(ob.type == "SPEAKER" and ob.data.sound for ob in s.objects)
    for strip in strips:
        if strip.mute:
            continue
        if strip.type == "SOUND":
            has_audio = True
            sound = strip.sound
            if not args.mute and not args.audio and (not sound or (
                    not sound.packed_file and not Path(bpy.path.abspath(sound.filepath, library=sound.library)).is_file())):
                raise FileNotFoundError(f"Missing audio on strip {strip.name}. Relink it or pass --audio.")
        elif strip.type == "SCENE" and strip.scene and strip.scene.sequence_editor:
            has_audio = True
    sound = "mute" if args.mute else ("external" if args.audio else ("scene" if has_audio else "none"))
    if sound == "scene":
        mix_scene(bpy, s, first, last, samples, temp / "source.wav")
        s.frame_start, s.frame_end = start, end
    if strips and all(strip.type == "SOUND" for strip in strips):
        # A sound-only sequence has already been mixed. Render directly from the camera.
        r.use_sequencer = False
    # Include visual dependencies exposed by Blender, without reading unrelated directories.
    deps = dependency_fingerprints(args.blend, bpy.utils.blend_paths(absolute=True, packed=False))
    key = [digest(args.blend), digest(Path(__file__)), bpy.app.version_string, str(bpy.app.build_hash), render_profile(),
           s.name, first, last, w, h, args.final, r.engine, deps]
    token = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]
    cache = args.out / (".frames-" + token)
    check_repair_cache(temp, cache)
    if cache.is_symlink() or (cache / "frames.log").is_symlink():
        raise ValueError("Refusing a symlinked cache")
    cache.mkdir(exist_ok=True)
    settings = dict(generator=ID, source=str(args.blend), source_sha256=key[0], cache=cache.name, scene=s.name,
                    start=first, end=last, scene_start=start, scene_end=end, frames=last-first+1, fps=float(fps),
                    rate=str(fps), width=w, height=h, pixel_aspect=r.pixel_aspect_x / r.pixel_aspect_y,
                    final=args.final, engine=r.engine, blender=bpy.app.version_string,
                    audio=sound, audio_offset=offset, audio_samples=samples)
    print("Preview settings", json.dumps(settings), flush=True)
    r.image_settings.media_type = "IMAGE"
    r.use_persistent_data = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_depth = "8"
    r.image_settings.color_mode = "RGB"
    r.image_settings.compression = 15
    checksums = read_log(cache)
    reused, parent, soft, ready = 0, os.getppid(), any(ob.get("fabric") for ob in s.objects), 0

    def wanted():
        if deserted(parent):
            raise SystemExit("Stopped, because the program that asked for this render has ended. Finished frames are kept.")
    with (cache / "frames.log").open("a", buffering=1) as log:
        log.write("\n")
        for frame in range(first, last + 1):
            target = frame_path(cache, frame)
            actual = frame_digest(target, w, h)
            if actual and actual == checksums.get(frame):
                reused += 1
                continue
            wanted()
            if soft and not ready:                      # Always from the start of the shot, so that folds match when a render is resumed.
                print("Working out the cloth", flush=True)
                ready = fabric.settle(s, s.frame_start, last, wanted)
            s.frame_set(frame)
            tmp = frame_path(temp, frame)
            r.filepath = str(tmp)
            result = bpy.ops.render.render(write_still=True, scene=s.name)
            if "FINISHED" not in result:
                raise RuntimeError(f"Render failed at {frame}")
            checksum = frame_digest(tmp, w, h)
            if checksum:
                # Publish the file before journaling it. A crash between these two
                # writes leaves an unverified frame that can safely be regenerated.
                try:
                    tmp.replace(target)
                except FileNotFoundError:
                    continue
                log.write(f"{frame} {checksum}\n")
            if frame == first or frame == last or frame % 48 == 0:
                print(f"Rendered frame {frame} of {last}", flush=True)
    settings["reused_frames"] = reused
    (temp / "settings.json").write_text(json.dumps(settings))


def ffmpeg(*arguments):
    subprocess.run(media.command(*arguments), check=True)


def probe(path):
    return media.probe(path)["streams"]


def export(args, temp, cfg):
    cache = args.out / cfg["cache"]
    if digest(args.blend) != cfg["source_sha256"]:
        raise RuntimeError("Source changed during rendering. Run the command again.")
    mix, movie = temp / "mix.wav", temp / "movie.mp4"
    video_args = ["-framerate", cfg["rate"], "-start_number", cfg["start"], "-start_number_range", 1,
                  "-i", str(cache / "%08d.png")]
    if cfg["audio"] in ("scene", "external"):
        start = cfg["audio_offset"] if args.audio else 0
        samples = cfg["audio_samples"]
        src = args.audio or (temp / "source.wav")
        stream = next(st for st in probe(src) if st["codec_type"] == "audio")
        if float(stream.get("duration", 0)) * RATE < start + samples - 2:
            raise ValueError("Audio ends early. Supply a full-scene mix aligned to the first frame of the scene.")
        trim = f"aresample={RATE},atrim=start_sample={start}:end_sample={start+samples},asetpts=PTS-STARTPTS,apad=whole_len={samples}"
        ffmpeg("-i", src, "-map", "0:a:0", "-af", trim, "-ac", "2", "-c:a", "pcm_s24le", mix)
        if int(probe(mix)[0]["duration_ts"]) != samples:
            raise RuntimeError("Trimmed WAV length is incorrect")
        video_args += ["-i", mix, "-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "256k"]
    else:
        video_args += ["-an"]
    ffmpeg(*video_args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-fps_mode", "cfr",
           "-vf", f"setsar={cfg['pixel_aspect']}", "-crf", 15 if args.final else 18,
           "-preset", "medium" if args.final else "veryfast", "-movflags", "+faststart", movie)
    streams = probe(movie)
    v = streams[0]
    if (v.get("codec_name") != "h264" or v["width"] != cfg["width"] or v["height"] != cfg["height"]
            or int(v["nb_frames"]) != cfg["frames"] or abs(float(Fraction(v["avg_frame_rate"])) - cfg["fps"]) > .0001):
        raise RuntimeError("Unexpected encoded video format, frame count or rate")
    if mix.exists():
        a = streams[1]
        if a["channels"] != 2 or int(a["sample_rate"]) != RATE or abs(float(a["duration"]) - cfg["audio_samples"] / RATE) > .002:
            raise RuntimeError("Encoded audio format or duration differs from the mix")
    ffmpeg("-i", movie, "-f", "null", "-")
    if failed_frames(cache, cfg):
        raise RuntimeError("The image sequence changed during encoding.")
    if digest(args.blend) != cfg["source_sha256"]:
        raise RuntimeError("Source changed during encoding. Run the command again.")
    cfg["movie_sha256"] = digest(movie)
    cfg["mix_sha256"] = digest(mix) if mix.exists() else None
    if mix.exists():
        mix.replace(args.out / "mix.wav")
    elif (args.out / "mix.wav").exists():
        (args.out / "mix.wav").unlink()  # Own previous mix, checked before launch.
    movie.replace(args.out / "movie.mp4")
    metadata = temp / "preview.json"
    metadata.write_text(json.dumps(cfg, indent=2) + "\n")
    metadata.replace(args.out / metadata.name)
    if args.purge_frames:
        known = read_log(cache)
        for frame in range(cfg["start"], cfg["end"] + 1):
            path = frame_path(cache, frame)
            if path.is_file() and not path.is_symlink() and known.get(frame) == digest(path):
                path.unlink()
    print(f"Verified {cfg['frames']} frames, {cfg['reused_frames']} reused. {args.out / 'movie.mp4'}")


def produce(args, render_pass):
    """Repair only verifiably bad frames. Never retry unrelated Blender or encoder errors."""
    repairs = []
    expected_cache = None
    while True:
        # A fresh pass reuses verified PNGs but never an unfinished movie or mix.
        with tempfile.TemporaryDirectory(prefix=".render-", dir=args.out) as scratch:
            temp = Path(scratch)
            if expected_cache is not None:
                (temp / "expected-cache").write_text(expected_cache)
            render_pass(temp)
            cfg = json.loads((temp / "settings.json").read_text())
            check_repair_cache(temp, args.out / cfg["cache"])
            expected_cache = cfg["cache"]
            cache = args.out / expected_cache
            bad = failed_frames(cache, cfg)
            phase = "preflight"
            if not bad:
                cfg["frame_repairs"] = repairs
                try:
                    return export(args, temp, cfg)
                except (subprocess.CalledProcessError, RuntimeError):
                    # A frame may disappear after preflight, even during encoding.
                    bad = failed_frames(cache, cfg)
                    if not bad:
                        raise
                    phase = "encoding"
            if digest(args.blend) != cfg["source_sha256"]:
                raise RuntimeError("Scene changed. Refusing to repair with different inputs.")
            summary = f"{len(bad)} missing or damaged frames in {cache}: {bad[:20]}"
            if len(repairs) >= MAX_REPAIRS:
                raise RuntimeError(f"Stopped after {MAX_REPAIRS} repair passes. {summary}. "
                                   "Check local storage and rerun to resume.")
            repairs.append({"phase": phase, "frames": bad})
            print(f"Repair {len(repairs)}/{MAX_REPAIRS} • {summary}", flush=True)


def main(args):
    blender = require_blender()
    media.ffmpeg()  # Stop now if it is missing, not after rendering.
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / ".preview.lock").open("a") as lock:
        try:
            lock_output(lock)
        except OSError:
            raise RuntimeError(f"{args.blend.stem} is being rendered already. Wait for that render, or stop it.") from None
        previous = args.out / "preview.json"
        state = json.loads(previous.read_text()) if previous.exists() else {}
        if previous.is_symlink() or (previous.exists() and state.get("generator") != ID):
            raise FileExistsError("Choose a dedicated --out directory")
        for file, key in (("movie.mp4", "movie_sha256"), ("mix.wav", "mix_sha256")):
            path = args.out / file
            if path.is_symlink() or path == args.audio or (path.exists() and digest(path) != state.get(key)):
                raise FileExistsError(f"Choose a different --out directory to preserve {path}")
        for left in args.out.glob(".render-*"):         # Working folders of a render that was killed. The lock shows it is over.
            if left.is_dir() and not left.is_symlink():
                shutil.rmtree(left)
        def render_pass(scratch):
            subprocess.run([blender, "--background", "--quiet", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                            "--", scratch, *sys.argv[1:]], check=True)
        produce(args, render_pass)


if __name__ == "__main__":
    if "bpy" in sys.modules and "--" in sys.argv:
        pos = sys.argv.index("--")
        render(parse(sys.argv[pos + 2:]), Path(sys.argv[pos + 1]))
    else:
        main(parse(sys.argv[1:]))
