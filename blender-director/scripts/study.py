#!/usr/bin/env python3
"""Take a clip apart shot by shot, and show where a draft differs from it.

    study.py clip CLIP --out FOLDER              cuts, fades, light, colors, camera moves, motion and sound, with contact sheets
    study.py compare CLIP DRAFT --out FOLDER     both films shot by shot, with the largest differences first

Works on the pictures alone, so it cannot tell who or what is in them. Look at the contact sheets for that. Standard library and FFmpeg only.
"""
import argparse
import json
import subprocess
import sys
from array import array
from math import ceil, hypot, log10
from collections import Counter
from operator import mul, sub
from pathlib import Path
from statistics import median
sys.path.insert(0, str(Path(__file__).resolve().parent))
import media  # noqa: E402
import review  # noqa: E402

W, H = 96, 54
N = W*H
LONGEST = 300                                   # Seconds
PLACES = [(x, y) for y in (5, 18, 31) for x in (8, 27, 45, 64)]     # Blocks that are followed to see the camera move, with room to do so.


class Clip:
    """Small copies of every frame, and the loudness ten times a second."""

    def __init__(self, path, start=0., seconds=None):
        self.path, video, rate, self.aspect, sound = review.probe(path)
        self.fps, self.first = float(rate), round(start*float(rate))
        long = min(1920, max(video["width"], video["height"]))          # Never larger than the clip itself.
        self.size = [2*round(long*side/2) for side in ((1, 1/self.aspect) if self.aspect >= 1 else (self.aspect, 1))]
        length = float(video.get("duration", LONGEST))-start
        if start < 0 or length <= 0 or (seconds is not None and seconds <= 0):
            raise ValueError("Choose a start inside the clip and a positive length")
        if min(length, seconds or length) > LONGEST:
            raise ValueError(f"Study at most {LONGEST} seconds at a time. Choose a part with start and seconds.")
        count = [] if seconds is None else ["-frames:v", str(max(1, round(seconds*self.fps)))]
        raw = subprocess.run([*media.command(*review.FF), "-ss", f"{max(0., (self.first-.25)/self.fps):.6f}", "-i", str(self.path), "-map", "0:v:0",
                              "-vf", f"scale={W}:{H}:flags=area,format=yuvj444p", *count, "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"],
                             stdout=subprocess.PIPE, check=True).stdout
        self.count = len(raw)//(3*N)
        if not self.count:
            raise ValueError("There are no frames in that part of the clip")
        part = lambda f, k: raw[(3*f+k)*N:(3*f+k+1)*N]
        self.luma = [part(f, 0) for f in range(self.count)]
        self.chroma = [(part(f, 1), part(f, 2)) for f in range(self.count)]
        self.tones, self.mean = {}, [sum(y)/N for y in self.luma]
        self.var = [max(0., sum(map(mul, y, y))/N-m*m) for y, m in zip(self.luma, self.mean)]
        self.sound = self._loudness(start, self.count/self.fps) if sound else []

    def _loudness(self, start, seconds):
        raw = subprocess.run([*media.command(), "-ss", f"{start:.6f}", "-t", f"{seconds:.6f}", "-i", str(self.path), "-map", "0:a:0", "-ac", "1",
                              "-ar", "8000", "-f", "s16le", "pipe:1"], stdout=subprocess.PIPE, check=True).stdout
        samples = array("h", raw[:len(raw)//2*2])
        if sys.byteorder == "big":
            samples.byteswap()
        blocks = [samples[i:i+800] for i in range(0, len(samples), 800)]
        return [round(max(-90., 10*log10(max(1e-9, sum(map(mul, b, b))/len(b)/32768**2))), 1) for b in blocks if b]

    def apart(self, a, b):
        """How different two frames are, from 0 to about 1. A change of brightness alone does not count."""
        shared = sum(map(mul, self.luma[a], self.luma[b]))/N-self.mean[a]*self.mean[b]
        return max(0., (self.var[a]+self.var[b]-2*shared)/(self.var[a]+self.var[b]+14))

    def unlike(self, a, b):
        """The same without regard to contrast, so a fade does not count either."""
        shared = sum(map(mul, self.luma[a], self.luma[b]))/N-self.mean[a]*self.mean[b]
        return 1-shared/max(20., (self.var[a]*self.var[b])**.5)

    def recolored(self, a, b):
        """How different the light and colors of two frames are, from 0 to 1, wherever they are in the picture. Movement hardly counts."""
        one, two = self._tones(a), self._tones(b)
        return sum(map(abs, map(sub, one, two)))/(6*N)

    def _tones(self, f):
        if f not in self.tones:
            tones = []
            for plane, bins in (self.luma[f], 16), *((c, 32) for c in self.chroma[f]):
                count = Counter(plane)
                own = [0]*(bins+2)
                for value, n in count.items():
                    own[value*bins//256+1] += n
                tones += [own[k]/2+(own[max(0, k-1)]+own[min(bins+1, k+1)])/4 for k in range(bins+2)]      # Soft steps, so noise does not count.
            self.tones[f] = tones
        return self.tones[f]

    def black(self, f):
        return self.mean[f] < 7 and self.var[f] < 12


def _cuts(clip):
    """First frames of new shots, and how each one begins. Finds cuts in dark scenes, black pauses and dissolves."""
    n = clip.count
    step = [0.]+[clip.apart(f-1, f) for f in range(1, n)]
    dark = [clip.black(f) for f in range(n)]
    tint = [0.]+[clip.recolored(f-1, f) for f in range(1, n)]
    starts = {0: "start"}
    f = 1
    while f < n:
        near = [step[k] for k in range(max(1, f-6), min(n, f+7)) if k != f]
        sudden = step[f] > .22 and step[f] > 2.6*median(near or [0])+.12 or step[f] > .05 and step[f] > 8*max(near or [0])+.03
        # In a hurry every frame differs from the last one, but only a cut changes all the colors at once.
        calm = [tint[k] for k in range(max(1, f-6), min(n, f+7)) if abs(k-f) > 1]
        sudden = sudden or step[f] > .22 and tint[f] > .25 and tint[f] == max(tint[max(1, f-2):f+3]) and tint[f] > 4*median(calm or [0])+.12
        if sudden and not (dark[f-1] or dark[f]):
            # A flash or something that passes the lens is no cut. The same view returns soon after.
            back = next((g for g in range(f+1, min(n, f+7)) if step[g] > .4*step[f] and clip.apart(f-1, g) < .6*step[f]), None)
            if back is None:
                starts[f] = "cut"
            f = back or f+2
        f += 1
    run = None
    for f in range(n+1):                        # Black pauses of three frames or more become parts of their own.
        if f < n and dark[f]:
            run = f if run is None else run
        elif run is not None:
            covered = 0 < run and f < n and f-run < .35*clip.fps and clip.apart(run-1, f) < .4
            if f-run >= 3 and not covered:
                starts[run] = "black"
                if f < n:
                    starts[f] = "from black"
            run = None
    best = None
    halves = sorted({max(3, round(part*clip.fps)) for part in (.18, .35, .7)})
    for f in range(halves[0], n-halves[0]):     # In a dissolve, the middle is a mix of both sides.
        fits, near = [], False
        for half in halves:
            a, b = f-half, f+half
            if a < 0 or b >= n or any(a-2 <= s <= b+2 for s in starts) or any(dark[a:b+1]):
                near = near or half == halves[0]
                continue
            if min(clip.apart(a, b), clip.unlike(a, b)) > .45:
                gap = sum((x-y)**2 for x, y in zip(clip.luma[a][::3], clip.luma[b][::3]))
                off = sum((2*m-x-y)**2 for m, x, y in zip(clip.luma[f][::3], clip.luma[a][::3], clip.luma[b][::3]))/4
                if off < (.075 if clip.recolored(a, b) > .2 else .045)*gap:
                    fits.append(off/gap)
        if fits:
            if best is None or min(fits) < best[0]:
                best = min(fits), f
        elif best and (near or f-best[1] > halves[-1]):
            starts[best[1]] = "dissolve"
            best = None
    if best:
        starts[best[1]] = "dissolve"
    return dict(sorted(starts.items())), step


def _blend(clip, f):
    """How many frames the dissolve around a frame lasts. The share of the new picture grows evenly while it runs."""
    found = 0
    for half in range(2, min(f, clip.count-1-f, round(1.5*clip.fps))+1):
        a, b = f-half, f+half
        x, y = clip.luma[a][::5], clip.luma[b][::5]
        gap = sum((q-p)**2 for p, q in zip(x, y)) or 1
        share = lambda k: sum((m-p)*(q-p) for m, p, q in zip(clip.luma[k][::5], x, y))/gap
        if max(abs(share(a+k)-k/(2*half)) for k in range(1, 2*half, max(1, half//4))) > .05:
            break
        found = 2*half
    return found


def _rgb(y, u, v):
    u, v = u-128, v-128
    return tuple(min(255, max(0, round(c))) for c in (y+1.402*v, y-.344136*u-.714136*v, y+1.772*u))


def _colors(clip, frames):
    """The main colors with their share of the picture."""
    bins = {}
    for f in frames:
        for y, u, v in zip(clip.luma[f][::2], clip.chroma[f][0][::2], clip.chroma[f][1][::2]):
            row = bins.setdefault((y >> 4, u >> 3, v >> 3), [0, 0, 0, 0])
            row[0] += 1
            row[1] += y
            row[2] += u
            row[3] += v
    groups = []
    for count, *sums in sorted(bins.values(), reverse=True):
        at = [s/count for s in sums]
        near = min(groups, key=lambda g: hypot(*((a-b)*w for a, b, w in zip(g[1], at, (1, 2, 2)))), default=None)
        if near and hypot(*((a-b)*w for a, b, w in zip(near[1], at, (1, 2, 2)))) < 34:
            near[1] = [(a*near[0]+b*count)/(near[0]+count) for a, b in zip(near[1], at)]
            near[0] += count
        elif len(groups) < 12:
            groups.append([count, at])
    total = sum(bins[k][0] for k in bins)
    return [dict(color="".join(f"{c:02x}" for c in _rgb(*at)), share=round(count/total, 2)) for count, at in sorted(groups, reverse=True)[:5] if count > .03*total]


def _shift(clip, a, b):
    """Follow blocks from one frame to another. Returns the camera's sideways, upward and inward travel as shares of the picture width."""
    old, new = clip.luma[a], clip.luma[b]
    if old == new:
        return 0., 0., 0.
    found = []
    for x, y in PLACES:
        block = [old[(y+r)*W+x:(y+r)*W+x+24] for r in range(0, 18, 2)]
        flat = b"".join(block)
        usual = sum(flat)/len(flat)
        texture = sum(abs(p-usual) for p in flat)
        if texture < 2.5*len(flat):
            continue
        errors = {}
        for dy in range(-5, 6):
            for dx in range(-8, 9):
                errors[dx, dy] = sum(sum(map(abs, map(int.__sub__, row, new[(y+2*r+dy)*W+x+dx:(y+2*r+dy)*W+x+dx+24]))) for r, row in enumerate(block))
        # A stripe can match at many positions. Prefer the smallest motion that explains it.
        (dx, dy), least = min(errors.items(), key=lambda e: (e[1], e[0][0]**2+e[0][1]**2))
        if least > .4*texture:
            continue
        fine = []
        for d, (m, p) in ((dx, ((dx-1, dy), (dx+1, dy))), (dy, ((dx, dy-1), (dx, dy+1)))):
            low, high = errors.get(m), errors.get(p)
            bend = low+high-2*least if least and low is not None and high is not None and min(low, high) > least else 0
            fine.append(d+(.5*(low-high)/bend if bend else 0))
        found.append((x+12-W/2, y+9-H/2, *fine))
    if len(found) < 4:
        return None
    across, up = median(f[2] for f in found), median(f[3] for f in found)
    grow = median(((dx-across)*x+(dy-up)*y)/(x*x+y*y) for x, y, dx, dy in found)
    return -across/W, up/W, grow


def _camera(clip, first, last):
    """Add up the camera's travel over a shot, with steps as long as the picture can be followed."""
    total, f, seen = [0., 0., 0.], first, 0
    path = [[0., 0., 0., 0.]]
    while f < last:
        for gap in (1., .5, .25, .12):
            end = min(last, f+max(1, round(gap*clip.fps)))
            step = _shift(clip, f, end)
            if step:
                total = [a+b for a, b in zip(total, step)]
                path.append([round((end-first)/clip.fps, 2), *(round(v, 3) for v in total)])
                seen += end-f
                break
        f = end
    path = [row for k, row in enumerate(path) if k in (0, len(path)-1) or (row[0] >= .5*round(row[0]/.5)-.13 and path[k-1][0] < .5*round(row[0]/.5)-.13
                                                                       and path[-1][0]-row[0] > .3)]
    if seen < .5*(last-first):
        return dict(note="cannot be followed", seen=0)
    words = [f"{'moves or turns '+way if way else ''} {abs(v)*100:.0f}% of the width".strip() for v, way in
             ((total[0], "right" if total[0] > 0 else "left"), (total[1], "up" if total[1] > 0 else "down")) if abs(v) > .025]
    if abs(total[2]) > .025:
        words.append(f"moves {'in' if total[2] > 0 else 'out'} {abs(total[2])*100:.0f}%")
    return dict(right=round(total[0], 3), up=round(total[1], 3), closer=round(total[2], 3), note=", ".join(words) or "holds still", path=path)


def _look(clip, first, last):
    """Light and color of a shot, on scales from 0 to 100."""
    frames = sorted({first+round((last-first)*t) for t in (.1, .5, .9)})
    levels = sorted(y for f in frames for y in clip.luma[f][::3])
    warm = median(sum(clip.chroma[f][1])/N-sum(clip.chroma[f][0])/N for f in frames)
    rich = median(sum(hypot(u-128, v-128) for u, v in zip(clip.chroma[f][0][::3], clip.chroma[f][1][::3]))/(N/3) for f in frames)
    return dict(brightness=round(median(clip.mean[first:last+1])/2.55), shadows=round(levels[len(levels)//20]/2.55),
                highlights=round(levels[-len(levels)//20]/2.55), warmth=round(warm), colorfulness=round(rich), colors=_colors(clip, frames))


def _corrected(clip, starts, add, drop):
    """The found starts of shots after someone looked at the sheets. Frames count from 1, as the labels do."""
    starts = dict(starts)
    for f in drop:
        near = min((k for k in starts if k), key=lambda k: abs(k-f+1), default=None)
        if near is None or abs(near-f+1) > 3:
            raise ValueError(f"No shot begins near frame {f}. They begin at {', '.join(str(k+1) for k in starts)}")
        del starts[near]
    for f in add:
        if not 1 < f <= clip.count:
            raise ValueError(f"Frame {f} is outside of the part, which has {clip.count} frames")
        starts.setdefault(f-1, "cut")
    return dict(sorted(starts.items()))


def _shots(clip, add=(), drop=()):
    starts, step = _cuts(clip)
    starts = _corrected(clip, starts, add, drop)
    marks = [*starts, clip.count]
    rows = []
    for (first, begins), end in zip(starts.items(), marks[1:]):
        last = end-1
        row = dict(shot=len(rows)+1, first=first+1, last=end, frames=end-first, seconds=round((end-first)/clip.fps, 2), at=round(first/clip.fps, 2),
                   begins=begins)
        if begins == "dissolve":
            row["dissolve_seconds"] = round(_blend(clip, first)/clip.fps, 2)
        if begins != "black":
            inside = step[first+1:end] or [0.]
            top = max(range(len(inside)), key=inside.__getitem__)
            row |= dict(**_look(clip, first, last), camera=_camera(clip, first, last), motion=round(100*sum(inside)/len(inside), 1),
                        most_motion_at=round((first+1+top)/clip.fps, 2))
            fade = [f for f in range(first, end) if clip.mean[f] >= .85*median(clip.mean[first:end])]
            if begins == "from black" and fade and fade[0]-first > 2:
                row["fade_in_seconds"] = round((fade[0]-first)/clip.fps, 2)
            if end < clip.count and starts[end] == "black" and fade and last-fade[-1] > 2:
                row["fade_out_seconds"] = round((last-fade[-1])/clip.fps, 2)
        heard = clip.sound[int(first/clip.fps*10):max(int(first/clip.fps*10)+1, int(end/clip.fps*10))]
        if heard:
            row["loudness_db"] = round(median(heard), 1)
        rows.append(row)
    return rows


def _hits(clip):
    """Moments where the sound suddenly gets louder."""
    out, least = [], max(-55, max(clip.sound, default=0)-24)
    for i in range(2, len(clip.sound)):
        if clip.sound[i]-max(clip.sound[i-2:i]) > 7 and clip.sound[i] > least and (not out or i/10-out[-1] > .3):
            out.append(i/10)
    return out[:40]


def _samples(row, most=4):
    count = min(most, max(1, round(row["seconds"]*1.6))) if row["begins"] != "black" else 1
    first, length = row["first"], row["frames"]
    return [first+min(length-1, int(length*(k+.5)/count)) for k in range(count)]


def clip(path, out, start=0., seconds=None, add=(), drop=()):
    """Study a clip. Saves study.json, a plan.json that works as film.json, and contact sheets with one row for each shot.
    add and drop correct the cuts: frames where a shot begins that was missed, and where none begins, as the labels on the sheets count."""
    source, out = Clip(path, start, seconds), Path(out)
    rows = _shots(source, add, drop)
    out.mkdir(parents=True, exist_ok=True)
    pictures, sheets = [], []
    for row in rows:
        row["pictures"] = _samples(row)
        pictures.append([*row["pictures"], *[None]*(4-len(row["pictures"]))])
    for k in range(0, len(rows), 9):
        cells = [(source, f) if f else None for four in pictures[k:k+9] for f in four]
        sheets.append(out/f"shots-{k//9+1}.jpg")
        sheets[-1].write_bytes(_sheet(cells, 4, 320))
    fps = round(source.fps)
    wide, high = source.size
    result = dict(clip=str(source.path), start=start, seconds=round(source.count/source.fps, 3), frames=source.count, fps=round(source.fps, 3),
                  picture=f"{wide}x{high}", shots=rows, sound_hits=_hits(source),
                  loudness_each_second=[round(max(source.sound[i:i+10])) for i in range(0, len(source.sound), 10)], sheets=[str(s) for s in sheets], plan=str(out/"plan.json"))
    if _lift(source):
        result["note"] = "The clip is dark, so the sheets are brighter than it is. Take light and color from the numbers."
    shots = [dict(id=f"s{r['shot']:04d}", sequence="seq001", frames=max(1, round(r["last"]*fps/source.fps)-round((r["first"]-1)*fps/source.fps)),
                  action="Black" if r["begins"] == "black" else "") for r in rows]
    for before, shot, r in zip([None, *shots], shots, rows):
        long = shot["frames"]/fps
        fade = [min(1.25*r.get(f"fade_{way}_seconds", 0), .5*long) for way in ("in", "out")]
        if any(fade):
            shot["fade"] = [round(t, 2) for t in fade]
        more = min(round(r.get("dissolve_seconds", 0)*fps), shot["frames"], before["frames"])//2 if before else 0
        if more:                                        # Both shots go on while one turns into the other.
            before["frames"] += more
            shot["frames"] += more
            shot["dissolve"] = round(2*more/fps, 4)
    plan = dict(title="Study", fps=fps, width=wide, height=high, style="cinematic", continuity={}, assets=[], shots=shots)
    (out/"plan.json").write_text(json.dumps(plan, indent=1)+"\n", encoding="utf-8")
    (out/"study.json").write_text(json.dumps(result, indent=1)+"\n", encoding="utf-8")
    return result


def _lift(clip):
    """A table that brightens pictures of a dark clip, so that figures can be told from the background."""
    light = median(clip.mean)/255
    if light > .16:
        return None
    power = max(.5, log10(.26)/log10(max(.02, light)))
    return bytes(round(255*(v/255)**power) for v in range(256))


def _sheet(cells, columns, width, names=None):
    """A contact sheet of (clip, frame) pairs. Frames count from 1 inside the studied part. Night scenes are brightened, a draft like its clip."""
    first = next(c[0] for c in cells if c)
    lift = _lift(first)
    shape = next(c for c in cells if c)[0].aspect
    high = max(2, 2*round(width/(2*shape)))
    pictures = {}
    for source in {id(c[0]): c[0] for c in cells if c}.values():
        wanted = sorted({c[1]-1+source.first for c in cells if c and c[0] is source})
        for f, data in review.tiles(source.path, wanted, source.fps, width, high).items():
            pictures[id(source), f-source.first+1] = data.translate(lift) if lift else data
    return review.compose([pictures[id(c[0]), c[1]] if c else None for c in cells],
                          [f"{names[id(c[0])] if names else 'F'}{c[1]}" if c else "" for c in cells], width, high, columns)


def _coarse(clip, f):
    """The picture as 16 x 9 areas of light, with its own brightness and contrast taken out."""
    y = clip.luma[f]
    cells = [sum(sum(y[(r*6+k)*W+c*6:(r*6+k)*W+c*6+6]) for k in range(0, 6, 2)) for r in range(9) for c in range(16)]
    usual = sum(cells)/len(cells)
    spread = (sum((c-usual)**2 for c in cells)/len(cells))**.5
    return [(c-usual)/spread for c in cells] if spread >= 25 else None


def _layout(source, a, other, b):
    left, right = _coarse(source, a), _coarse(other, b)
    if left is None or right is None:
        # Two flat frames share a layout. Their brightness and color are scored separately.
        return float(left is right)
    return sum(map(mul, left, right))/len(left)


def compare(path, draft, out, start=0., seconds=None, add=(), drop=()):
    """Compare a draft with a clip, shot by shot. Saves compare.json and sheets with the clip (R) above the draft (D). Correct cuts as in clip()."""
    source, other, out = Clip(path, start, seconds), Clip(draft), Path(out)
    rows, theirs = _shots(source, add, drop), _shots(other)
    pace = other.fps/source.fps
    # Express the draft's exclusive end in reference frames. A rate conversion rounds
    # the full duration to the nearest draft frame, just like the generated plan.
    draft_end = source.count if other.count >= round(source.count*pace) else round(other.count/pace, 9)
    marks = [r["first"]-1 for r in theirs]
    results, cells = [], []
    for row in rows:
        start_frame = row["first"]-1
        covered = max(0., min(row["last"], draft_end)-start_frame)
        missing = (row["frames"]-covered)/source.fps
        result = dict(shot=row["shot"], at=row["at"], seconds=row["seconds"], missing_seconds=round(missing, 4))
        # Round the same cut once for the end of one shot and the start of the next.
        first = min(other.count-1, round(start_frame*pace))
        last = max(first, min(other.count, round(row["last"]*pace))-1)
        frames = _samples(row)
        if covered and frames[0]-1 >= draft_end:
            frames[0] = row["first"]  # Show even a fragment shorter than the first sample interval.
        pairs = [(f, min(last, round((f-1)*pace))+1) for f in frames if f-1 < draft_end]
        cells += [*((source, f) for f in frames), *[None]*(4-len(frames)), *((other, b) for _, b in pairs), *[None]*(4-len(pairs))]
        if not covered:
            results.append(dict(result, likeness=0, differences=["The draft ends before this shot."]))
            continue
        notes, look = [], _look(other, first, last)
        cut = min(marks, key=lambda m: abs(m-first))-first
        late = cut/other.fps
        if row["shot"] > 1 and abs(late) > .13:
            notes.append((min(25, 60*abs(late)), f"No cut near {row['at']} s. The closest is {abs(late):.2f} s {'later' if late > 0 else 'earlier'}."))
        if row["begins"] == "black":
            if look["brightness"] > 5:
                notes.append((40, "Should be black."))
        else:
            target = row
            if missing:
                # Compare the same span on both sides. The absent tail earns no points.
                end = start_frame+ceil(covered)-1
                steps = [source.apart(f-1, f) for f in range(start_frame+1, end+1)] or [0.]
                target = dict(_look(source, start_frame, end), motion=100*sum(steps)/len(steps), camera=_camera(source, start_frame, end))
            alike = sum(_layout(source, a-1, other, b-1) for a, b in pairs)/len(pairs)
            notes.append((45*(1-min(1., max(0., alike)))**1.3, f"Light and dark areas sit in different places, {max(0., alike)*100:.0f}% alike. Check framing, sizes and where the light falls."))
            for key, weight, more, less in (("brightness", 1.1, "brighter", "darker"), ("highlights", .35, "brighter in its brightest areas", "weaker in its brightest areas"),
                                            ("shadows", .5, "lighter in its shadows", "deeper in its shadows"), ("warmth", .7, "warmer in color", "cooler in color"),
                                            ("colorfulness", .7, "more colorful", "less colorful")):
                gap = look[key]-target[key]
                notes.append((min(25, weight*abs(gap)), f"The draft is {more if gap > 0 else less}: {look[key]} instead of {target[key]}."))
            inside = [other.apart(f-1, f) for f in range(first+1, last+1)] or [0.]
            motion = 100*sum(inside)/len(inside)
            ratio = (motion+.4)/(target["motion"]+.4)
            notes.append((min(15, 9*abs(log10(ratio))*2), f"The draft has {'more' if ratio > 1 else 'less'} motion: {motion:.1f} instead of {target['motion']:.1f}."))
            camera = _camera(other, first, last)
            if target["camera"]["note"] != "cannot be followed" and camera["note"] != "cannot be followed":
                off = sum(abs(target["camera"][k]-camera[k]) for k in ("right", "up", "closer"))
                notes.append((min(15, 60*off), f"The camera {camera['note']}. In the clip it {target['camera']['note']}."))
        loss = sum(n for n, _ in notes)
        differences = [text for size, text in sorted(notes, reverse=True) if size >= 4]
        score = max(0, round((100-loss)*covered/row["frames"]))
        if missing:
            differences.insert(0, f"The draft ends during this shot. The last {missing:.3f} s are missing.")
            score = min(99, score)
        results.append(dict(result, likeness=score, differences=differences))
    out.mkdir(parents=True, exist_ok=True)
    sheets = []
    for k in range(0, len(cells), 40):
        sheets.append(out/f"compare-{k//40+1}.jpg")
        sheets[-1].write_bytes(_sheet(cells[k:k+40], 4, 320, {id(source): "R", id(other): "D"}))
    likeness = round(sum(r["likeness"]*row["frames"] for r, row in zip(results, rows))/source.count)
    answer = dict(clip=str(source.path), draft=str(other.path), likeness=min(99, likeness) if draft_end < source.count else likeness,
                  seconds=[round(source.count/source.fps, 2), round(other.count/other.fps, 2)],
                  fix_first=[r["shot"] for r in sorted(results, key=lambda r: (r["likeness"]-100)*r["seconds"]) if r["likeness"] < 90 or r["missing_seconds"]][:3],
                  shots=results, sheets=[str(s) for s in sheets],
                  note="Likeness compares light, color, layout, motion and timing from 0 to 100. It cannot see whether figures look and act right. Judge that in the sheets and at normal speed.")
    if abs(source.aspect-other.aspect) > .03:
        answer["shape"] = f"The clip is {source.aspect:.2f} times as wide as high. The draft is {other.aspect:.2f}."
    (out/"compare.json").write_text(json.dumps(answer, indent=1)+"\n", encoding="utf-8")
    return answer


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="action", required=True)
    for name, about in (("clip", "take a clip apart"), ("compare", "show where a draft differs")):
        part = sub.add_parser(name, help=about)
        part.add_argument("path", type=Path, metavar="CLIP")
        if name == "compare":
            part.add_argument("draft", type=Path)
        part.add_argument("--out", type=Path, required=True)
        part.add_argument("--start", type=float, default=0., help="seconds into the clip")
        part.add_argument("--seconds", type=float, help="length to study")
        frames = lambda text: [int(f) for f in text.split(",")]
        part.add_argument("--add", type=frames, default=(), metavar="FRAMES", help="shots also begin at these frames, for example 121,300")
        part.add_argument("--drop", type=frames, default=(), metavar="FRAMES", help="no shot begins at these frames")
    args = vars(cli.parse_args())
    action = {"clip": clip, "compare": compare}[args.pop("action")]
    try:
        print(json.dumps(action(**args), indent=1))
    except (ValueError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
