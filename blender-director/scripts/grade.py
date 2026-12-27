"""Color grading. Set the final color and contrast of each shot after rendering, by hand or measured from a reference clip.

    grade.py match FILM reference.mp4 [--start 12] [--ids s010,s020] [--strength .8] [--final] [--width 640]
    grade.py clear FILM [--ids s010]

The grade is stored with each shot in film.json and applied when the movie is put together, so nothing renders again.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

COLORS = ("red", "green", "blue")
RANGES = dict(brightness=(-1, 1), contrast=(-1, 1), warmth=(-1, 1), saturation=(0, 3))
SPOTS = (.01, .05, .15, .35, .55, .75, .9, .97, .995)   # Parts of the picture, from the darkest to the brightest.


def check(grade):
    """Return the grade, or say what is wrong with it."""
    if not isinstance(grade, dict) or set(grade)-{*RANGES, "curves"}:
        raise ValueError(f"A grade takes {', '.join(RANGES)} and curves")
    for key, (low, high) in RANGES.items():
        value = grade.get(key, low)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(f"Set {key} in a grade from {low} to {high}")
    for color, points in grade.get("curves", {}).items():
        if color not in COLORS or len(points) < 2 or any(len(p) != 2 or not all(0 <= v <= 1 for v in p) for p in points) \
                or any(b[0] <= a[0] or b[1] < a[1] for a, b in zip(points, points[1:])):
            raise ValueError("Give curves for red, green and blue as rising points such as [[0, 0], [0.5, 0.45], [1, 1]]")
    return grade


def of(film, shot):
    """The grade of a shot. What it does not set comes from the film."""
    both = {**(film.get("grade") or {}), **(shot.get("grade") or {})}
    return check(both) if both else {}


def _curve(points):
    """A smooth rising curve through points that never overshoots."""
    x, y = zip(*points)
    n = len(x)
    step = [(y[i+1]-y[i])/(x[i+1]-x[i]) for i in range(n-1)]
    lean = [step[0], *(0 if a*b <= 0 else 2*a*b/(a+b) for a, b in zip(step, step[1:])), step[-1]]

    def at(v):
        if v <= x[0]:
            return y[0]
        i = next((i for i in range(n-1) if v <= x[i+1]), None)
        if i is None:
            return y[-1]
        h = x[i+1]-x[i]
        t = (v-x[i])/h
        return (2*t**3-3*t*t+1)*y[i]+(t**3-2*t*t+t)*h*lean[i]+(3*t*t-2*t**3)*y[i+1]+(t**3-t*t)*h*lean[i+1]
    return at


def filters(grade):
    """FFmpeg filters for a grade, or an empty text."""
    if not grade:
        return ""
    own = {c: _curve(grade.get("curves", {}).get(c, [[0, 0], [1, 1]])) for c in COLORS}
    warm, contrast, bright = grade.get("warmth", 0), grade.get("contrast", 0), grade.get("brightness", 0)

    def value(color, v):
        v = min(1, max(0, own[color](v)))**(2**(-1.2*bright))
        s = v*v*(3-2*v)
        v += (s-v)*contrast if contrast > 0 else (.5+(v-.5)*.6-v)*-contrast
        return min(1, max(0, v*(1+{"red": .22, "green": .02, "blue": -.26}[color]*warm)))
    spots = [(k/16)**1.6 for k in range(17)]            # Closer together in the shadows, where the eye sees more.
    parts = ["format=gbrp12le", "curves="+":".join(f"{c}='"+" ".join(f"{v:.4f}/{value(c, v):.4f}" for v in spots)+"'" for c in COLORS)]
    if grade.get("saturation", 1) != 1:
        s = grade["saturation"]
        gray = (.2126, .7152, .0722)
        rows = [[(1-s)*g+(s if i == j else 0) for j, g in enumerate(gray)] for i in range(3)]
        parts.append("colorchannelmixer="+":".join(f"{a}{b}={rows[i][j]:.4f}" for i, a in enumerate("rgb") for j, b in enumerate("rgb")))
    return ",".join(parts)


def _levels(path, start, seconds, count=16):
    """The darkest to brightest values of each color in some frames of a clip, and how colorful they are."""
    import media
    raw = subprocess.check_output(media.command("-ss", f"{max(0, start):.4f}", "-t", f"{seconds:.4f}", "-i", path, "-vf",
                                                f"fps={max(.1, count/seconds):.4f}:round=near,scale=96:54:flags=area,format=rgb24", "-f", "rawvideo", "pipe:1"))
    if len(raw) < 3*96*54:
        raise ValueError(f"{path} has no picture at {start:.2f} s")
    sides = [sorted(raw[k::3]) for k in range(3)]
    n = len(sides[0])
    spread = sum(max(p)-min(p) for p in zip(raw[0::3], raw[1::3], raw[2::3]))/n/255
    return [[side[min(n-1, int(s*n))]/255 for s in SPOTS] for side in sides], spread


def fit(theirs, ours, strength=.8, most=.16):
    """Curves that turn one set of levels into another, limited so that a different picture is not forced into the same colors."""
    out = {}
    for color, want, has in zip(COLORS, theirs, ours):
        points = [[0., 0.]]
        for a, b in zip(has, want):
            b = a+max(-most, min(most, (b-a)*strength))
            if a-points[-1][0] < .012 or a > .97:
                continue
            x, y = points[-1]
            # Near white the minimum slope can carry the next point past the endpoint.
            points.append([round(a, 4), round(min(1., y+3*(a-x), max(y+.25*(a-x), b)), 4)])
        x, y = points[-1]
        points.append([1., round(min(1, max(y, y+(1-x)*min(1.6, max(.4, (1-y)/(1-x))))), 4)])
        out[color] = points
    return out


def match(root, clip, start=0., ids=None, strength=.8, final=False, width=640, together=False):
    """Measure every rendered shot against the same moment of a clip and store the grade in film.json."""
    import director
    root, clip = director.project(root), Path(clip).resolve(strict=True)
    file = root/"film.json"
    f = director.validate(director.load(file))
    middle = lambda rows: round(100*sum(rows[k][len(SPOTS)//2] for k in range(3))/3)
    if not 0 < strength <= 1:
        raise ValueError("Use a strength above 0 and up to 1")
    chosen, found, scene = {s["id"] for s in director.select(f, ids)}, [], []
    for own, s in zip(f["shots"], director.timeline(f)):
        if s["id"] not in chosen:
            continue
        movie = director.cache(root, f, s, final, width)/"movie.mp4"
        if not director.built(root, f, s) or not movie.is_file():
            raise ValueError(f"{s['id']} has no finished {'final' if final else f'draft at {width} pixels wide'}. "
                             f"Render it first, or measure the {'draft without --final' if final else 'final render with --final'}. The grade is measured on finished pictures")
        seconds = s["frames"]/f["fps"]
        theirs, wanted = _levels(clip, start+s["offset"]/f["fps"], seconds)
        ours, has = _levels(movie, 0, seconds)
        if max(max(side) for side in theirs) < .03 or max(max(side) for side in ours) < .03:
            found.append(dict(shot=s["id"], note="Black, left as it is"))
            continue
        if together:
            scene.append((own, seconds, theirs, ours))
            continue
        own["grade"] = check(dict(own.get("grade") or {}, curves=fit(theirs, ours, strength)))
        found.append(dict(shot=s["id"], middle_before=middle(ours), middle_of_clip=middle(theirs), colorful_before=round(has, 2), colorful_clip=round(wanted, 2)))
    if scene:                                           # One grade for all, so nothing jumps between the shots of one place.
        whole = sum(row[1] for row in scene)
        theirs, ours = ([[sum(row[1]*row[side][c][k] for row in scene)/whole for k in range(len(SPOTS))] for c in range(3)] for side in (2, 3))
        for own, *_ in scene:
            own["grade"] = check(dict(own.get("grade") or {}, curves=fit(theirs, ours, strength)))
        found.append(dict(shots=[own["id"] for own, *_ in scene], middle_before=middle(ours), middle_of_clip=middle(theirs)))
    director.save(file, f)
    return dict(shots=found, film=str(file), next="Put the movie together again with job.py or start_render. No shot renders again. "
                "Look at faces first. When a grade is too strong, run it again with a lower strength.")


def clear(root, ids=None):
    import director
    root = director.project(root)
    f = director.validate(director.load(root/"film.json"))
    chosen = {s["id"] for s in director.select(f, ids)}
    gone = [s["id"] for s in f["shots"] if s["id"] in chosen and s.pop("grade", None)]
    director.save(root/"film.json", f)
    return dict(cleared=gone)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subs = ap.add_subparsers(dest="job", required=True)
    for job in ("match", "clear"):
        p = subs.add_parser(job)
        p.add_argument("film")
        if job == "match":
            p.add_argument("clip")
            p.add_argument("--start", type=float, default=0., help="where the film begins in the clip, in seconds")
            p.add_argument("--strength", type=float, default=.8)
            p.add_argument("--together", action="store_true", help="one grade for all chosen shots, for shots of the same place and light")
            p.add_argument("--final", action="store_true", help="measure the final render instead of the draft")
            p.add_argument("--width", type=int, default=640, help="width of the draft (default 640)")
        p.add_argument("--ids", help="shots, separated by commas")
    a = vars(ap.parse_args())
    try:
        print(json.dumps(globals()[a.pop("job")](a.pop("film"), **a), indent=1))
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
