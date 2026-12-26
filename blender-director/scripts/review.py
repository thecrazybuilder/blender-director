#!/usr/bin/env python3
"""Inspect a constant-frame-rate video and produce frame-numbered contact sheets."""
import argparse
import heapq
import json
import subprocess
import sys
from collections import deque
from fractions import Fraction
from pathlib import Path
from statistics import median
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media  # noqa: E402

# 5x7 bitmap glyphs drawn directly in the RGB strip, independent of fonts and FFmpeg drawtext.
GLYPHS = {
    "F": (31,16,16,30,16,16,16), "-": (0,0,0,31,0,0,0),
    "R": (30,17,17,30,20,18,17), "D": (30,17,17,17,17,17,30),
    "0": (14,17,19,21,25,17,14), "1": (4,12,4,4,4,4,14),
    "2": (14,17,1,2,4,8,31), "3": (30,1,1,14,1,1,30),
    "4": (2,6,10,18,31,2,2), "5": (31,16,16,30,1,1,30),
    "6": (14,16,16,30,17,17,14), "7": (31,1,2,4,8,8,8),
    "8": (14,17,17,14,17,17,14), "9": (14,17,17,15,1,1,14), ".": (0,0,0,0,0,12,12)
}
FF = ("-threads", "3", "-filter_threads", "1")
LIMIT = 120


def probe(movie):
    movie = Path(movie).resolve(strict=True)
    streams = media.probe(movie)["streams"]
    v = next((s for s in streams if s["codec_type"] == "video"), None)
    if not v:
        raise ValueError(f"No video stream in {movie}")
    fps = Fraction(v["avg_frame_rate"] if v.get("avg_frame_rate", "0/0") != "0/0" else v["r_frame_rate"])
    if fps <= 0:
        raise ValueError("Unknown video frame rate")
    aspect = Fraction(v["width"], v["height"])
    if v.get("sample_aspect_ratio", "N/A") not in ("N/A", "0:1"):
        aspect *= Fraction(v["sample_aspect_ratio"].replace(":", "/"))
    for side in v.get("side_data_list", []):
        if side.get("rotation", 0) % 180:
            aspect = 1 / aspect
    return movie, v, fps, float(aspect), [s for s in streams if s["codec_type"] == "audio"]


def tiles(movie, indices, fps, w, h):
    # Cluster neighboring frames in a single fast seek. Do not decode a whole hour to reach the last frame.
    groups = []
    for f in sorted(set(indices)):
        if not groups or f - groups[-1][-1] > fps * .75:
            groups.append([])
        groups[-1].append(f)
    data = {}
    stride = w * h * 3
    for frames in groups:
        first = frames[0]
        seek = max(0, (first - .25) / fps)
        expression = "+".join(f"eq(n,{f-first})" for f in frames)
        args = [*media.command(*FF), "-ss", f"{seek:.9f}", "-i", str(movie), "-map", "0:v:0",
                "-vf", f"select='{expression}',scale={w}:{h}:flags=area,format=rgb24",
                "-frames:v", str(len(frames)), "-fps_mode", "passthrough", "-threads:v", "1", "-f", "rawvideo", "pipe:1"]
        raw = subprocess.check_output(args)
        if len(raw) != len(frames) * stride:
            raise ValueError(f"Missing requested frame near video index {frames[-1]}. Check range and constant frame rate.")
        for n, f in enumerate(frames):
            data[f] = raw[n * stride:(n+1) * stride]
    return data


def sheet(movie, frames, start=1, width=320, columns=3):
    """Return a JPEG contact sheet in request order. The first video frame has label start."""
    frames = list(frames)
    if not (1 <= len(frames) <= 60 and 1 <= columns <= 10 and 96 <= width <= 1280):
        raise ValueError("Use 1–60 frames, 1–10 columns, and a tile width from 96 to 1280")
    if any(not isinstance(f, int) or f < start for f in frames):
        raise ValueError(f"Expected integer frames beginning at {start}")
    movie, v, fps, aspect, _ = probe(movie)
    if v.get("nb_frames") and max(frames) - start >= int(v["nb_frames"]):
        raise ValueError(f"Last frame is {start + int(v['nb_frames']) - 1}")
    h = max(2, 2 * round(width / (2 * aspect)))
    pictures = tiles(movie, [f - start for f in frames], fps, width, h)
    return compose([pictures[f - start] for f in frames], [f"F{f}" for f in frames], width, h, columns)


def compose(pictures, labels, width, h, columns):
    """Lay out RGB pictures of one size as a JPEG with a label under each. None leaves a gap."""
    cols = min(columns, len(pictures))
    rows = (len(pictures) + cols - 1) // cols
    glyph_width = max(map(len, labels)) * 6
    if glyph_width > width - 12:
        raise ValueError("Choose a wider tile for the frame labels")
    scale = 2 if width >= max(160, 2 * glyph_width + 12) else 1
    bar, gap = scale * 7 + 10, 3
    W, H = cols * (width + gap) - gap, rows * (h + bar + gap) - gap
    if W * H > 28_000_000:
        raise ValueError("Choose fewer or smaller tiles")
    pixels = bytearray(b"\x25\x30\x3e" * (W * H))
    for i, (pic, label) in enumerate(zip(pictures, labels)):
        if pic is None:
            continue
        x, y = (i % cols) * (width + gap), (i // cols) * (h + bar + gap)
        for j in range(h + bar):
            pos = ((y+j) * W + x) * 3
            line = pic[j*width*3:(j+1)*width*3] if j < h else b"\x0e\x15\x20" * width
            pixels[pos:pos+len(line)] = line
        for k, digit in enumerate(label):
            color = b"\x69\xd8\xcb" if k == 0 else b"\xf3\xf5\xfa"
            for row, mask in enumerate(GLYPHS[digit]):
                for col in range(5):
                    if mask & (16 >> col):
                        dx = x + 7 + (6*k+col) * scale
                        for sub in range(scale):
                            pos = ((y+h+5+row*scale+sub)*W + dx)*3
                            pixels[pos:pos+3*scale] = color * scale
    return subprocess.check_output([*media.command(*FF), "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-i", "pipe:0", "-frames:v", "1", "-c:v", "mjpeg", "-pix_fmt", "yuvj444p", "-q:v", "2",
        "-f", "image2pipe", "pipe:1"], input=pixels)


def scan(movie, cuts=(), start=1):
    """Read every frame once as 40 x 24 luma samples. Keep bounded lists of the strongest events."""
    movie, v, rate, _, audio = probe(movie)
    fps = float(rate)
    expected = set(cuts)
    kinds = ("unmarked_jumps", "marked_cuts", "freezes", "black_runs")
    flags, totals = {k: [] for k in kinds}, dict.fromkeys(kinds, 0)

    def keep(k, score, first, last):
        totals[k] += 1
        h = flags[k]
        heapq.heappush(h, (score, first, last))
        if len(h) > LIMIT:
            heapq.heappop(h)

    def end_run(k, first, last):
        if first is not None and (k == "black_runs" or last - first + 1 >= max(3, round(.75 * fps))):
            keep(k, last - first + 1, first, last)

    cmd = [*media.command(*FF), "-i", str(movie), "-map", "0:v:0", "-vf", "scale=40:24:flags=area,format=gray",
           "-fps_mode", "passthrough", "-threads:v", "1", "-f", "rawvideo", "pipe:1"]
    history = deque(maxlen=12)
    f, size = start - 1, 40*24
    prior = black = frozen = None
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as process:
        while True:
            current = process.stdout.read(size)
            if not current:
                break
            if len(current) != size:
                raise ValueError("Truncated frame during decode")
            f += 1
            blank = sum(current) <= 5*size and max(current) <= 24
            if blank:
                if black is None:
                    black = f
            elif black is not None:
                end_run("black_runs", black, f-1)
                black = None
            if prior is not None:
                diff = sum(abs(a-b) for a,b in zip(current, prior)) / size
                if f in expected:
                    keep("marked_cuts", diff, f, f)
                elif diff >= 12 and (diff >= 36 or diff >= 3.0 * (median(history) if history else 0) + 5):
                    keep("unmarked_jumps", diff, f, f)
                history.append(diff)
                if not blank and diff <= .20 and f not in expected:
                    if frozen is None:
                        frozen = f - 1
                elif frozen is not None:
                    end_run("freezes", frozen, f-1)
                    frozen = None
            prior = current
        if process.wait():
            raise RuntimeError("FFmpeg failed to decode the movie")
    if f < start:
        raise ValueError("Movie contained no frames")
    end_run("freezes", frozen, f)
    end_run("black_runs", black, f)
    n = f - start + 1
    if v.get("nb_frames") and int(v["nb_frames"]) != n:
        raise ValueError(f"Decoded {n} frames. The container lists {v['nb_frames']}.")
    if expected and (min(expected) < start or max(expected) > f):
        raise ValueError(f"Cut markers outside the movie range {start}–{f}")
    result = dict(movie=str(movie), width=v["width"], height=v["height"], fps=fps, frames=n,
                  start=start, end=f, seconds=n/fps, audio_streams=len(audio), totals=totals,
                  max_events_per_type=LIMIT)
    for k, items in flags.items():
        result[k] = []
        for score, first, last in sorted(items, key=lambda x: (-x[0], x[1])):
            event = dict(frame=first, seconds=round((first-start)/fps, 4))
            if k in ("marked_cuts", "unmarked_jumps"):
                event["luma_change"] = round(score, 2)
            else:
                event.update(end=last, frames=last-first+1)
            result[k].append(event)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("movie", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--cuts", default="", help="Comma-separated first frames of known shots")
    cli.add_argument("--start", type=int, default=1, help="Frame number assigned to first image")
    args = cli.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name in ("overview.jpg", "review.json", "events.jpg"):
        path = out/name
        if path.is_symlink() or path.resolve() == args.movie.resolve():
            raise ValueError("Choose a distinct output directory")
    cuts = [int(x) for x in args.cuts.split(",") if x.strip()]
    info = scan(args.movie, cuts, args.start)
    first, last = info["start"], info["end"]
    frames = sorted(set(first + round((last-first)*i/11) for i in range(12)))
    info["overview_frames"] = frames
    (out/"overview.jpg").write_bytes(sheet(args.movie, frames, first))
    rows = []
    for kind, count in (("unmarked_jumps", 4), ("black_runs", 2), ("freezes", 2), ("marked_cuts", 4)):
        for event in info[kind][:count]:
            a = event["frame"]
            b = event.get("end", a)
            rows.append(dict(kind=kind, frames=[max(first,a-1), a, min(last,b+1)]))
    info["events_rows"] = rows
    if rows:
        (out/"events.jpg").write_bytes(sheet(args.movie, [f for row in rows for f in row["frames"]], first))
    (out/"review.json").write_text(json.dumps(info, indent=2)+"\n")
    print(json.dumps(dict(frames=info["frames"], seconds=info["seconds"], totals=info["totals"],
                          summary=str(out/"review.json"), overview=str(out/"overview.jpg"),
                          events=str(out/"events.jpg") if rows else None)))


if __name__ == "__main__":
    main()
