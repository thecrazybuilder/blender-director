"""Find FFmpeg and describe media files with it.

The server installs its own copy of FFmpeg through imageio-ffmpeg. That copy has no FFprobe, so probe() reads
the same facts from FFmpeg itself. Standard library only, and importable inside Blender.
"""
from fractions import Fraction
from functools import cache
import os
from pathlib import Path
import re
import shutil
import subprocess

SHARED = "BLENDER_DIRECTOR_FFMPEG"
MISSING = ("FFmpeg is missing. Start the server with uvx, which installs it, or run "
           "'python3 -m pip install imageio-ffmpeg', or install FFmpeg yourself.")
LAYOUTS = {"mono": 1, "stereo": 2, "downmix": 2, "2.1": 3, "3.0": 3, "3.0(back)": 3, "4.0": 4, "quad": 4, "quad(side)": 4,
           "3.1": 4, "5.0": 5, "5.0(side)": 5, "4.1": 5, "5.1": 6, "5.1(side)": 6, "6.0": 6, "6.1": 7, "7.0": 7, "7.1": 8}
# FFmpeg prints rates with two decimals.
RATES = {"23.98": Fraction(24000, 1001), "29.97": Fraction(30000, 1001), "59.94": Fraction(60000, 1001),
         "47.95": Fraction(48000, 1001), "119.88": Fraction(120000, 1001)}


@cache
def ffmpeg():
    """Path to FFmpeg. Also shares it with Blender, whose own Python cannot see the server's packages."""
    found = os.getenv(SHARED)
    if not (found and shutil.which(found)):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            found = get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            found = shutil.which("ffmpeg", path=os.pathsep.join([os.getenv("PATH", os.defpath), "/opt/homebrew/bin", "/usr/local/bin"]))
    if not found:
        raise FileNotFoundError(MISSING)
    os.environ[SHARED] = found
    return found


def command(*arguments):
    """An FFmpeg command that prints only errors and stops at the first one."""
    return [ffmpeg(), "-nostdin", "-v", "error", "-xerror", *map(str, arguments)]


def share():
    """Tell child processes where FFmpeg is, if there is one."""
    try:
        ffmpeg()
    except FileNotFoundError:
        pass


def probe(path):
    """Streams and overall timing of a local file, in the form FFprobe uses. Reads the whole file without decoding it."""
    path = Path(path).resolve(strict=True)
    command = [ffmpeg(), "-nostdin", "-hide_banner", "-v", "info", "-nostats", "-protocol_whitelist", "file,pipe", "-copyts", "-i", str(path),
               "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-copyinkf", "-avoid_negative_ts", "disabled", "-f", "framecrc", "pipe:1"]
    res = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    log = res.stderr
    if res.returncode:
        raise ValueError(f"Cannot read {path.name}: {log.strip().splitlines()[-1] if log.strip() else 'unknown error'}")
    streams = {}
    for line in res.stdout.splitlines():
        if line.startswith("#"):
            field = re.match(r"#(\w+) (\d+): (.*)", line)
            if field:
                streams.setdefault(int(field[2]), dict(count=0, start=None, end=None))[field[1]] = field[3]
            continue
        parts = line.split(",")
        row = streams[int(parts[0])]
        pts, length = int(parts[2]), int(parts[3])
        row["count"] += 1
        row["start"] = pts if row["start"] is None else min(row["start"], pts)
        row["end"] = pts+length if row["end"] is None else max(row["end"], pts+length)
    notes = _notes(log)
    # Other containers can hold packets that never show as frames.
    listed = re.search(r"Input #0, (mov|avi|wav)", log)
    videos, audios = ([n for n in notes if n["kind"] == kind] for kind in ("Video", "Audio"))
    out = []
    for i, row in sorted(streams.items()):
        kind, base = row["media_type"], Fraction(row["tb"])
        note = (videos if kind == "video" else audios).pop(0)
        stream = dict(index=i, codec_type=kind, codec_name=row["codec_id"], time_base=row["tb"])
        if listed:
            stream["nb_frames"] = str(row["count"])
        if row["count"]:
            # Encoders place silent lead-in samples before zero. Players skip them.
            start = max(0, row["start"]) if kind == "audio" else row["start"]
            stream.update(start_time=f"{float(start*base):.6f}", duration_ts=row["end"]-start, duration=f"{float((row['end']-start)*base):.6f}")
        if kind == "video":
            stream["width"], stream["height"] = (int(n) for n in row["dimensions"].split("x"))
            shape = row.get("sar", "0/1")
            stream["sample_aspect_ratio"] = "1:1" if shape.startswith("0/") else shape.replace("/", ":")
            stream["avg_frame_rate"] = stream["r_frame_rate"] = _rate(row, base, note["line"])
            if note["turn"]:
                stream["side_data_list"] = [dict(rotation=note["turn"])]
            if "(attached pic)" in note["line"]:
                stream["disposition"] = dict(attached_pic=1)
        else:
            layout = row.get("channel_layout_name", "")
            number = re.search(r"(\d+) channels", layout)
            stream.update(sample_rate=row["sample_rate"], channels=int(number[1]) if number else LAYOUTS.get(layout, 2))
        out.append(stream)
    timed = [s for s in out if "duration" in s and not s.get("disposition")]
    start = min((float(s["start_time"]) for s in timed), default=0.)
    end = max((float(s["start_time"])+float(s["duration"]) for s in timed), default=0.)
    return dict(streams=out, format=dict(start_time=f"{start:.6f}", duration=f"{end-start:.6f}"))


def _notes(log):
    """What FFmpeg says about each input stream."""
    found = []
    for line in log.split("Output #0")[0].splitlines():
        stream = re.match(r"\s*Stream #0:\d+.*?: (Video|Audio): ", line)
        if stream:
            found.append(dict(kind=stream[1], line=line, turn=0))
        turn = re.search(r"rotation of (-?[\d.]+) degrees", line)
        if turn and found:
            found[-1]["turn"] = round(float(turn[1]))
    return found


def _rate(row, base, line):
    """Exact average frame rate where the file has it, otherwise the rate FFmpeg works out."""
    span = (row["end"]-row["start"])*base if row["count"] else 0
    exact = row["count"]/span if span else Fraction(0)
    said = re.search(r"([\d.]+)(k?) fps", line)
    if said:
        rate = RATES.get(said[1]) or Fraction(said[1])*(1000 if said[2] else 1)
        if abs(exact-rate) > Fraction(6, 1000):
            exact = rate
    exact = exact.limit_denominator(100000)
    return f"{exact.numerator}/{exact.denominator}" if exact else "0/0"
