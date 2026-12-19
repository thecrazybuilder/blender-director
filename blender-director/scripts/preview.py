#!/usr/bin/env python3
"""Render a Blender movie or inclusive frame range. Requires Blender 5.2+, ffmpeg and ffprobe."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from director import require_blender, render_profile

RATE = 48000
ID = "blender-director-preview-v1"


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
            if len(parts) == 2 and parts[0].isdecimal() and len(parts[1]) == 64:
                checksums[int(parts[0])] = parts[1]
    return checksums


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


def render(args, temp):
    import bpy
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
        r.use_motion_blur = False
        if r.engine == "BLENDER_EEVEE":
            s.eevee.taa_render_samples = min(4, s.eevee.taa_render_samples)
        elif r.engine == "CYCLES":
            s.cycles.samples = min(8, s.cycles.samples)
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
    r.filepath = str(temp / "current.png")
    checksums = read_log(cache)
    reused = 0
    with (cache / "frames.log").open("a", buffering=1) as log:
        log.write("\n")
        for frame in range(first, last + 1):
            target = frame_path(cache, frame)
            if target.is_symlink():
                raise ValueError("Refusing a symlinked frame")
            if target.is_file() and checksums.get(frame) == digest(target):
                reused += 1
                continue
            s.frame_set(frame)
            result = bpy.ops.render.render(write_still=True, scene=s.name)
            if "FINISHED" not in result or not Path(r.filepath).is_file():
                raise RuntimeError(f"Render failed at {frame}")
            tmp = Path(r.filepath)
            log.write(f"{frame} {digest(tmp)}\n")
            tmp.replace(target)
            if frame == first or frame == last or frame % 48 == 0:
                print(f"Rendered frame {frame} of {last}", flush=True)
    settings["reused_frames"] = reused
    (temp / "settings.json").write_text(json.dumps(settings))


def ffmpeg(*arguments):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *map(str, arguments)], check=True)


def probe(path):
    return json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))["streams"]


def export(args, temp):
    cfg = json.loads((temp / "settings.json").read_text())
    cache = args.out / cfg["cache"]
    if digest(args.blend) != cfg["source_sha256"]:
        raise RuntimeError("Source changed during rendering. Run the command again.")
    mix, movie = temp / "mix.wav", temp / "movie.mp4"
    video_args = ["-framerate", cfg["rate"], "-start_number", cfg["start"], "-i", str(cache / "%08d.png")]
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


def main(args):
    blender = require_blender()
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise FileNotFoundError(f"Missing {tool}. Install FFmpeg with FFprobe on PATH.")
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / ".preview.lock").open("a") as lock:
        lock_output(lock)
        previous = args.out / "preview.json"
        state = json.loads(previous.read_text()) if previous.exists() else {}
        if previous.is_symlink() or (previous.exists() and state.get("generator") != ID):
            raise FileExistsError("Choose a dedicated --out directory")
        for file, key in (("movie.mp4", "movie_sha256"), ("mix.wav", "mix_sha256")):
            path = args.out / file
            if path.is_symlink() or path == args.audio or (path.exists() and digest(path) != state.get(key)):
                raise FileExistsError(f"Choose a different --out directory to preserve {path}")
        with tempfile.TemporaryDirectory(prefix=".render-", dir=args.out) as scratch:
            subprocess.run([blender, "--background", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "--python", str(Path(__file__).resolve()),
                            "--", scratch, *sys.argv[1:]], check=True)
            export(args, Path(scratch))


if __name__ == "__main__":
    if "bpy" in sys.modules and "--" in sys.argv:
        pos = sys.argv.index("--")
        render(parse(sys.argv[pos + 2:]), Path(sys.argv[pos + 1]))
    else:
        main(parse(sys.argv[1:]))
