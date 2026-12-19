#!/usr/bin/env python3
"""Align an event in two local videos and make a silent side-by-side review MP4."""
import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile


def _video(path):
    path = Path(path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"Expected a local video file: {path}")
    data = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-select_streams", "V:0",
        "-of", "json", "-show_streams", "-show_format", str(path)]))
    if not data["streams"]:
        raise ValueError(f"No playable video in {path}")
    v, fmt = data["streams"][0], data["format"]
    start = float(v.get("start_time", 0)) - float(fmt.get("start_time", 0))
    end = start + float(v["duration"]) if "duration" in v else float(fmt.get("duration", "inf"))
    aspect = v["width"] / v["height"]
    sar = v.get("sample_aspect_ratio", "N/A")
    if sar not in ("N/A", "0:1"):
        aspect *= float(Fraction(sar.replace(":", "/")))
    if any(side.get("rotation", 0) % 180 for side in v.get("side_data_list", [])):
        aspect = 1 / aspect
    return path, v, start, end, aspect


def compare(reference, draft, out, *, reference_at, draft_at, before=0., after=1.,
            speed=1., fps=None, height=480):
    """Times are clip seconds. Each second of the output spans speed seconds on the left."""
    out = Path(out).expanduser()
    if out.suffix.lower() != ".mp4" or out.exists() or out.is_symlink():
        raise ValueError("Choose a new .mp4 path for the comparison")
    if not all(math.isfinite(n) for n in (reference_at, draft_at, before, after, speed)):
        raise ValueError("Use finite anchors, intervals and speed")
    if min(reference_at, draft_at, before) < 0 or after <= 0 or speed <= 0:
        raise ValueError("Use nonnegative anchors and lead-in, positive tail and speed")
    if not isinstance(height, int) or height < 2 or height % 2:
        raise ValueError("Use a positive even height")
    clips = [_video(reference), _video(draft)]
    stream = clips[1][1]
    if fps is None:
        fps = stream.get("avg_frame_rate")
        if not fps or fps == "0/0":
            fps = stream["r_frame_rate"]
    rate = Fraction(str(fps)).limit_denominator(100000)
    if rate <= 0:
        raise ValueError("Choose a positive frame rate")
    lead = int(Fraction(str(before)) * rate)
    tail = int(Fraction(str(after)) * rate)
    if not tail:
        raise ValueError("Include at least one output frame after the anchor")
    frames = lead + tail
    report = dict(output=str(out), fps=str(rate), frames=frames, muted=True,
                  event_seconds=float(lead / rate), duration=float(frames / rate))
    inputs, chains = [], []
    sides = (("reference", reference_at, speed), ("draft", draft_at, 1.))
    for i, ((side, anchor, factor), (path, _, lo, hi, aspect)) in enumerate(zip(sides, clips)):
        if anchor - before*factor < lo - 1e-6 or anchor + after*factor > hi + 1e-6:
            raise ValueError(f"{side} window outside video bounds {lo:.6f} to {hi:.6f} seconds")
        start = max(0., anchor - report["event_seconds"] * factor)
        end = anchor + float(tail / rate) * factor
        width = max(2, 2 * round(height * aspect / 2))
        report[side] = dict(path=str(path), start=start, end=end, speed=factor, width=width)
        # Retain a little history for the fps filter rather than seeking past the
        # source picture displayed at a non-integral frame boundary.
        seek = max(0., start - 1.)
        inputs += ["-protocol_whitelist", "file", "-ss", f"{seek:.9f}", "-i", str(path)]
        chains.append(f"[{i}:V:0]settb=AVTB,setpts=(PTS-{start-seek:.9f}/TB)/{factor},"
                      f"fps={rate}:start_time=0,scale={width}:{height},setsar=1,"
                      f"format=yuv420p[{side}]")
    chains.append("[reference][draft]hstack=shortest=1[review]")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        temp = Path(scratch) / "pair.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", *inputs,
                        "-filter_complex", ";".join(chains), "-map", "[review]", "-an",
                        "-map_metadata", "-1", "-map_chapters", "-1", "-frames:v", str(frames),
                        "-fps_mode", "passthrough", "-c:v", "libx264", "-crf", "17",
                        "-preset", "veryfast", "-movflags", "+faststart", str(temp)], check=True)
        encoded = _video(temp)[1]
        if int(encoded.get("nb_frames", 0)) != frames or Fraction(encoded["avg_frame_rate"]) != rate:
            raise ValueError("Comparison ended early or changed rate. Verify source video coverage.")
        os.link(temp, out)  # Atomic publication with no overwrite, even after a race.
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", help="Local video to show on the left")
    p.add_argument("draft", help="Local video to show on the right at original speed")
    p.add_argument("--reference-at", required=True, type=float, help="Reference event in seconds")
    p.add_argument("--draft-at", required=True, type=float, help="Draft event in seconds")
    p.add_argument("--before", type=float, default=0., help="Output seconds before the event")
    p.add_argument("--after", type=float, default=1., help="Output seconds from the event")
    p.add_argument("--speed", type=float, default=1., help="Reference playback speed only")
    p.add_argument("--fps", help="Output frame rate, default draft rate")
    p.add_argument("--height", type=int, default=480, help="Even height in pixels")
    p.add_argument("--out", required=True, help="New MP4 destination")
    try:
        print(json.dumps(compare(**vars(p.parse_args())), allow_nan=False, indent=2))
    except (OSError, ValueError, ZeroDivisionError, subprocess.CalledProcessError) as err:
        p.error(str(err))


if __name__ == "__main__":
    main()
