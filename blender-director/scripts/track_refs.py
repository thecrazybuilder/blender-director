"""Follow named image points in a short local clip. Requires FFmpeg."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media  # noqa: E402

try:
    from math import sumprod
except ImportError:  # Python 3.11
    from operator import mul

    def sumprod(a, b):
        return sum(map(mul, a, b))


def _image(stream):
    # FFmpeg's binary PGM header carries the actual dimensions after autorotation.
    if stream.readline(8) != b"P5\n":
        raise ValueError("Clip ended early. Check the starting time and shorten the window.")
    w, h = map(int, stream.readline(64).split())
    if w < 1 or h < 1 or w*h > 17_000_000 or stream.readline(8) != b"255\n":
        raise ValueError("Use a video with at most 17 megapixels per image")
    raw = stream.read(w*h)
    if len(raw) != w*h:
        raise ValueError("Truncated video sample")
    return w, h, raw


def _patch(image, x, y, radius):
    w, h, pixels = image
    if not (radius <= x < w-radius and radius <= y < h-radius):
        return None
    side = 2*radius + 1
    offset = (y-radius)*w + x-radius
    data = b"".join(pixels[i:i+side] for i in range(offset, offset+side*w, w))
    total = sum(data)
    n = len(data)
    variance = sumprod(data, data)*n - total*total
    if variance < (8*n)**2:  # Standard deviation under 8 gray levels.
        return None
    return data, total, math.sqrt(variance)


def _correlation(a, b):
    # Zero-mean normalized cross-correlation tolerates local brightness changes.
    return (len(a[0])*sumprod(a[0], b[0])-a[1]*b[1]) / (a[2]*b[2])


def _locate(image, point, template, radius, search):
    x, y = point
    scores = []
    for j in range(y-search, y+search+1):
        for i in range(x-search, x+search+1):
            other = _patch(image, i, j, radius)
            if other:
                scores.append((_correlation(template, other), i, j))
    if not scores:
        return None, "no texture"
    best, u, v = max(scores)
    if best < .78:
        return None, "weak match"
    if any(best-score < .04 and max(abs(i-u), abs(j-v)) > 1 for score, i, j in scores):
        return None, "ambiguous match"
    if max(abs(x-u), abs(y-v)) == search:
        return None, "search limit"
    return [u, v], None


def _follow(previous, current, point, initial, radius, search):
    template = _patch(previous, *point, radius)
    new, reason = _locate(current, point, template, radius, search)
    if reason:
        return None, reason
    found = _patch(current, *new, radius)
    if _correlation(initial, found) < .5:
        return None, "changed appearance"
    back, reason = _locate(previous, new, found, radius, search)
    if reason or math.dist(point, back) > 1.5:
        return None, "reverse match failed"
    return new, None


def _measure(stream, seeds, count, fps, radius, search):
    previous = _image(stream)
    width, height, _ = previous
    points, anchors, lost = {}, {}, {}
    for name, xy in seeds.items():
        if (not isinstance(name, str) or not name.strip() or not isinstance(xy, (list, tuple))
                or len(xy) != 2 or any(type(v) is not int for v in xy)):
            raise ValueError("Each seed needs a name and a pair of integer pixel coordinates")
        x, y = xy
        if not (radius <= x < width-radius and radius <= y < height-radius):
            raise ValueError(f"Seed {name!r} needs a full patch inside {width} by {height} pixels")
        patch = _patch(previous, x, y, radius)
        if patch is None:
            lost[name] = dict(t=0., reason="no texture")
            continue
        points[name] = [x, y]
        anchors[name] = patch
    samples = [dict(t=0., points=points)]
    for i in range(1, count):
        current = _image(stream)
        if current[:2] != (width, height):
            raise ValueError("Video dimensions changed inside the window")
        t = i / fps
        tracked = {}
        for name, xy in points.items():
            new, reason = _follow(previous, current, xy, anchors[name], radius, search)
            if reason:
                lost[name] = dict(t=t, reason=reason)
            else:
                tracked[name] = new
        samples.append(dict(t=t, points=tracked))
        points, previous = tracked, current
    return dict(width=width, height=height, samples=samples, lost=lost)


def track(video, seeds, *, start=0., duration=2., fps=24, radius=5, search=12):
    """Track integer (x, y) seeds in displayed source pixels, origin at top left."""
    if not isinstance(seeds, dict) or not 1 <= len(seeds) <= 16:
        raise ValueError("Supply 1 to 16 named seed points")
    if (type(start) not in (float, int) or not 0 <= start < float("inf")
            or type(duration) not in (float, int) or not 0 < duration <= 10
            or type(fps) is not int or not 1 <= fps <= 120):
        raise ValueError("Use a nonnegative start, up to 10 seconds and 1 to 120 integer fps")
    count = math.ceil(duration*fps-1e-9)
    if not 2 <= count <= 600:
        raise ValueError("Choose a window of 2 to 600 samples")
    if (type(radius) is not int or not 2 <= radius <= 16
            or type(search) is not int or not 2 <= search <= 48):
        raise ValueError("Use a patch radius of 2 to 16 and a search radius of 2 to 48 pixels")
    source = Path(video).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("Use a local video file")
    # Take the latest source image up to each sample time. Allow a millisecond
    # of timestamp quantization so e.g. 167 ms stays on the 2/12 second beat.
    resample = f"settb=AVTB,setpts=PTS-1000,fps={fps}:start_time=0:round=up"
    cmd = [*media.command(), "-protocol_whitelist", "file",
           "-ss", f"{start:.9f}", "-threads", "2", "-i", str(source), "-map", "0:v:0",
           "-vf", resample, "-frames:v", str(count),
           "-pix_fmt", "gray", "-c:v", "pgm", "-f", "image2pipe", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            report = _measure(proc.stdout, seeds, count, fps, radius, search)
        except BaseException:
            proc.kill()
            raise
        if proc.wait():
            raise ValueError("FFmpeg could not decode this clip")
    return dict(source=source.name, space="image", source_start=start, fps=fps,
                radius=radius, search=search, **report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--seeds", type=Path, required=True, help="JSON object mapping names to [x, y] pixels")
    parser.add_argument("--start", type=float, default=0., help="Start time in seconds")
    parser.add_argument("--duration", type=float, default=2., help="Window length in seconds")
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--radius", type=int, default=5, help="Patch radius in pixels")
    parser.add_argument("--search", type=int, default=12, help="Search radius per sample in pixels")
    parser.add_argument("--out", type=Path, required=True, help="New track JSON file")
    args = parser.parse_args()
    if args.out.suffix.lower() != ".json" or args.out.exists() or args.out.is_symlink():
        parser.error("Choose a new .json output path")
    try:
        report = track(args.video, json.loads(args.seeds.read_text()), start=args.start,
                       duration=args.duration, fps=args.fps, radius=args.radius, search=args.search)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x") as f:
            json.dump(report, f, allow_nan=False, indent=2)
            f.write("\n")
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if report["lost"]:
        print(f"Partial track saved to {args.out}. Reseed lost points:", report["lost"], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
