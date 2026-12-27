#!/usr/bin/env python3
"""Find recorded human movement, save it in a film and play it on any person with two arms and two legs.

    moves.py search "run scared"               about 2,400 recordings of real people
    moves.py add FILM 16_35                    download one and draw its poses with their times
Inside stage.py:
    who.pose(f, **who.act('16_35', t, at=(0, 0, 0), yaw=0, loop=True))
"""
from functools import cache
from math import cos, hypot, log, radians, sin
from pathlib import Path, PurePosixPath
import argparse
import json
import re
import sys
import tempfile
import time
import urllib.request
sys.path.insert(0, str(Path(__file__).resolve().parent))
import review  # noqa: E402
try:
    import numpy as np                  # Comes with Blender. Searching and downloading do without.
except ImportError:
    np = None

FILES = "https://raw.githubusercontent.com/una-dinosauria/cmu-mocap/master/data/{0:03d}/{1}.bvh"
AGENT = "asset-downloader/1.0"
CREDIT = ("Movement from the CMU Graphics Lab Motion Capture Database, mocap.cs.cmu.edu, converted by Bruce Hahne. "
          "Free for any film. Do not sell the recordings themselves.")
FOLDER = PurePosixPath("assets/moves")
LIMIT = 60 * 1024**2
LEG = .86                               # Meters from hip to ankle of the person in the measurements.
SAME = [{"run", "jog", "sprint", "dash", "flee", "escape"}, {"sit", "seat", "chair", "stool"}, {"fight", "punch", "kick", "attack"},
        {"dance", "salsa", "ballet"}, {"fall", "trip", "stumble", "collapse"}, {"look", "search", "glance"}, {"sneak", "creep", "stealth", "crouch"},
        {"talk", "converse", "conversation", "gesture", "speak"}, {"happy", "cheer", "joyful", "celebrate"}, {"sad", "depressed", "mope", "cry"},
        {"afraid", "scared", "scare", "fear", "panic", "startled"}, {"sword", "swordplay", "swing"}, {"lift", "pick", "carry"}, {"jump", "leap", "hop"},
        {"angry", "mad", "macho"}, {"old", "elderly"}, {"drunk", "stagger", "dizzy", "limp", "hurt", "wounded"}]

COMMON = {"a", "an", "and", "the", "on", "in", "of", "to", "with", "at", "is", "from", "by", "his", "her", "their", "person", "man", "woman", "someone", "mov"}


@cache
def catalog():
    return json.loads(Path(__file__).with_name("moves.json").read_text(encoding="utf-8"))["moves"]


def _words(text):
    """Word stems, so that running and runs both find run."""
    out = set()
    for w in re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()):
        for end in ("ning", "ting", "ping", "ging", "ing", "ed", "es", "s"):
            if w.endswith(end) and len(w)-len(end) >= 3:
                w = w[:-len(end)]
                break
        out.add(w.rstrip("e") if len(w) > 3 else w)
    return out


@cache
def _index():
    """Word stems of every recording and how telling each stem is."""
    rows = {k: (_words(about), _words(theme)) for k, (about, theme, *_) in catalog().items()}
    seen = {}
    for own, near in rows.values():
        for w in own | near:
            seen[w] = seen.get(w, 0)+1
    return rows, {w: log(1+len(rows)/n) for w, n in seen.items()}


def search(query, limit=12, seconds=None):
    """Recordings that match the words, best first. Give seconds to see only those that last at least as long."""
    words = _words(query)-COMMON
    if not words:
        raise ValueError("Describe the movement in a few words, for example 'run', 'sit down on chair' or 'look around scared'")
    same = [set().union(*map(_words, row)) for row in SAME]
    wide = {w: {w}.union(*(row for row in same if w in row)) for w in words}
    rows, telling = _index()
    found = []
    for key, (own, near) in rows.items():
        length = catalog()[key][2]
        if seconds and length < seconds:
            continue
        score = 0
        for w, more in wide.items():
            weight = telling.get(w, 0) or max((telling.get(m, 0) for m in more), default=0)     # Unknown words borrow it.
            score += weight*(1 if w in own or len(w) > 3 and any(o.startswith(w) for o in own) else .65 if more & own else .3 if w in near else .2 if more & near else 0)
        if score > .5:                                  # The later sessions are cleaner.
            score += len(own & words)/(3+len(own))+(.2 if int(key.split("_")[0]) > 13 else 0)+(.2 if 1.5 < length < 40 else 0)
            found.append((-score, key))
    found.sort()
    best = found[0][0] if found else 0
    groups = {}
    for score, key in found:
        if score < .4*best:
            groups.setdefault((catalog()[key][0].lower(), catalog()[key][1]), []).append(key)
    moves = [dict(_summary(keys[0]), **({"more_takes": keys[1:7]} if keys[1:] else {})) for keys in list(groups.values())[:limit]]
    return dict(matches=len(groups), moves=moves, credit=CREDIT)


def _summary(key):
    about, theme, length, path, top, low, high, turn, tilt = catalog()[key]
    out = dict(id=key, about=about, seconds=length, travels_m=path, top_speed=f"{top} m/s")
    if theme and theme.lower() not in about.lower():
        out["session"] = theme
    notes = ["goes down to the ground" if low < .45 else "sits or crouches" if low < .68 else "", "jumps or climbs" if high > 1.25 else "",
             f"turns {abs(turn)} degrees {'left' if turn > 0 else 'right'}" if abs(turn) > 60 else ""]
    if any(notes):
        out["note"] = ", ".join(n for n in notes if n)
    return out


def add(film, key, picture=True):
    """Save one recording in the film, with a picture of its poses. A second call does nothing new."""
    film = Path(film).resolve()
    if key not in catalog():
        raise ValueError("Use an id from the search results, such as 16_35")
    home = film / FOLDER
    if home.resolve() != home:
        raise ValueError("Symlinks are not allowed inside a film")
    home.mkdir(parents=True, exist_ok=True)
    target = home / f"{key}.bvh"
    if not target.is_file():
        request = urllib.request.Request(FILES.format(int(key.split("_")[0]), key), headers={"User-Agent": AGENT})
        for wait in (1, 3, None):
            try:
                with urllib.request.urlopen(request, timeout=60) as answer:
                    data = answer.read(LIMIT+1)
                break
            except OSError as error:
                if wait is None:
                    raise ValueError(f"The download stopped. Try again. {error}") from None
                time.sleep(wait)
        if len(data) > LIMIT or not data.startswith(b"HIERARCHY") or b"MOTION" not in data:
            raise ValueError("The server sent something else than a recording")
        with tempfile.TemporaryDirectory(dir=home, prefix=".adding-") as temp:
            fresh = Path(temp) / target.name
            fresh.write_bytes(data)
            fresh.replace(target)
    answer = dict(_summary(key), use=f"who.pose(f, **who.act({key!r}, t, at=(0, 0, 0), yaw=0))", credit=CREDIT)
    (home / f"{key}.json").write_text(json.dumps(answer, indent=1), encoding="utf-8")
    if picture:
        out = home / f"{key}.jpg"
        out.write_bytes(_draw(target))
        answer["picture"] = str(out)
    return answer


def saved(film):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((Path(film) / FOLDER).glob("[!.]*.json"))]


def paths(film):
    """Every file of the saved recordings, relative to the film, for packaging."""
    return [p.relative_to(film).as_posix() for p in sorted((Path(film) / FOLDER).glob("[!.]*")) if p.suffix in (".bvh", ".json")]


def _tree(text):
    """Joints as (name, parent, offset), the order of the numbers in a frame, the frames and the seconds between them."""
    joints, order, stack = [], [], []
    head, _, rest = text.partition("MOTION")
    for line in head.splitlines():
        word = line.split()
        if not word:
            continue
        if word[0] in ("ROOT", "JOINT", "End"):
            name = word[1] if word[0] != "End" else joints[stack[-1]][0]+" end"
            joints.append([name, stack[-1] if stack else -1, (0., 0., 0.)])
        elif word[0] == "{":
            stack.append(len(joints)-1)
        elif word[0] == "}":
            stack.pop()
        elif word[0] == "OFFSET":
            joints[-1][2] = tuple(float(x) for x in word[1:4])
        elif word[0] == "CHANNELS":
            order += [(len(joints)-1, c) for c in word[2:]]
    lines = [line for line in rest.splitlines() if line.strip()]
    return joints, order, lines[2:], float(lines[1].split(":")[1])


def _draw(path, count=16, width=230, high=250):
    """Sixteen poses with their times in tenths of a second. Left limbs are blue and right limbs are orange."""
    joints, order, frames, step = _tree(Path(path).read_text(encoding="latin-1"))
    leg = sum(hypot(*o) for n, _, o in joints if n in ("LeftLeg", "LeftFoot"))
    pictures, labels = [], []
    for k in range(count):
        n = 1+round((len(frames)-2)*k/(count-1))
        values = [float(x) for x in frames[n].split()]
        turned, place = [], []
        for i, (name, parent, offset) in enumerate(joints):
            own, move = ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)), offset
            for (j, channel), v in zip(order, values):
                if j == i and channel.endswith("rotation"):
                    c, s = cos(radians(v)), sin(radians(v))
                    r = dict(X=((1, 0, 0), (0, c, -s), (0, s, c)), Y=((c, 0, s), (0, 1, 0), (-s, 0, c)), Z=((c, -s, 0), (s, c, 0), (0, 0, 1)))[channel[0]]
                    own = tuple(tuple(sum(own[a][m]*r[m][b] for m in range(3)) for b in range(3)) for a in range(3))
                elif j == i:
                    move = tuple(v if "XYZ"[a] == channel[0] else m for a, m in enumerate(move))
            if parent < 0:
                turned.append(own)
                place.append(move)
            else:
                up, at = turned[parent], place[parent]
                place.append(tuple(at[a]+sum(up[a][m]*move[m] for m in range(3)) for a in range(3)))
                turned.append(tuple(tuple(sum(up[a][m]*own[m][b] for m in range(3)) for b in range(3)) for a in range(3)))
        middle, scale = place[0], .36*high/leg/1.15
        view = lambda p: (width/2+((p[0]-middle[0])*.8+(p[2]-middle[2])*.6)*scale, high*.93-p[1]*scale)
        pixels = bytearray(b"\x10\x16\x20" * (width*high))

        def dab(x, y, r, color):
            for yy in range(max(0, int(y-r)), min(high, int(y+r)+2)):
                for xx in range(max(0, int(x-r)), min(width, int(x+r)+2)):
                    if (xx-x)**2+(yy-y)**2 <= r*r:
                        pixels[3*(yy*width+xx):3*(yy*width+xx)+3] = color
        for x in range(0, width, 2):
            dab(x, high*.93, 1, b"\x40\x4a\x5a")
        for i, (name, parent, _) in enumerate(joints):
            if parent < 0 or "Finger" in name or "Thumb" in name or "Index" in name:
                continue
            color = b"\x5a\xa8\xff" if name.startswith("L") and name != "LowerBack" else b"\xff\x9a\x4a" if name.startswith("R") else b"\xe8\xea\xf0"
            (x0, y0), (x1, y1) = view(place[parent]), view(place[i])
            for t in range(13):
                dab(x0+(x1-x0)*t/12, y0+(y1-y0)*t/12, 7 if name == "Head end" else 3, color)
        pictures.append(bytes(pixels))
        labels.append(f"{n*step:.1f}")
    return review.compose(pictures, labels, width, high, 8)


# Inside Blender

def _smooth(rows, sigma):
    if sigma < .3 or len(rows) < 3:
        return rows
    reach = int(3*sigma)+1
    bell = np.exp(-.5*(np.arange(-reach, reach+1)/sigma)**2)
    padded = np.concatenate((np.repeat(rows[:1], reach, 0), rows, np.repeat(rows[-1:], reach, 0)))
    flat = padded.reshape(len(padded), -1)
    out = np.stack([np.convolve(flat[:, k], bell/bell.sum(), "valid") for k in range(flat.shape[1])], 1)
    return out.reshape(rows.shape)


def _square(m):
    """The closest pure rotations."""
    u, _, v = np.linalg.svd(m)
    u[..., :, 2] *= np.linalg.det(u @ v)[..., None]
    return u @ v


def _spin(angle):
    c, s = np.cos(angle), np.sin(angle)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.]])


def _between(a, b):
    """The smallest rotation from one direction to another."""
    a, b = a/np.linalg.norm(a), b/np.linalg.norm(b)
    v, c = np.cross(a, b), a @ b
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3)+k+k @ k/(1+c) if c > -.9999 else np.diag([1., -1., -1.])


class Take:
    """A recording in Blender's axes: facing -Y, left on +X, 60 samples a second."""
    RATE = 60

    def __init__(self, path, mirror=False):
        joints, order, frames, step = _tree(Path(path).read_text(encoding="latin-1"))
        every = max(1, round(1/step/self.RATE))
        numbers = np.array([line.split() for line in frames[1::every]], float)      # The first frame is a T.
        self.rate = 1/(step*every)
        names, swap = [n for n, _, _ in joints], lambda n: n.replace("Left", "#").replace("Right", "Left").replace("#", "Right") if mirror else n
        axes = np.array([[-1. if mirror else 1., 0, 0], [0, 0, -1], [0, 1, 0]])
        turned, place, count = [], [], len(numbers)
        for i, (name, parent, offset) in enumerate(joints):
            own, move = np.broadcast_to(np.eye(3), (count, 3, 3)), np.tile(np.array(offset), (count, 1))
            for k, (j, channel) in enumerate(order):
                if j != i:
                    continue
                if channel.endswith("position"):
                    move[:, "XYZ".index(channel[0])] = numbers[:, k]
                    continue
                a, b = [(1, 2), (2, 0), (0, 1)]["XYZ".index(channel[0])]
                c, s = np.cos(np.radians(numbers[:, k])), np.sin(np.radians(numbers[:, k]))
                r = np.tile(np.eye(3), (count, 1, 1))
                r[:, a, a], r[:, b, b], r[:, a, b], r[:, b, a] = c, c, -s, s
                own = own @ r
            up = turned[parent] if parent >= 0 else None
            place.append(move if up is None else place[parent]+(up @ move[:, :, None])[:, :, 0])
            turned.append(own if up is None else up @ own)
        self.turned = {swap(n): _square(_smooth(axes @ r @ axes.T, 1.)) for n, r in zip(names, turned)}
        self.place = {swap(n): _smooth(p @ axes.T, 1.) for n, p in zip(names, place)}
        self.rest = {swap(n): axes @ np.array(o) for n, _, o in joints}             # From the parent, standing in a T.
        self.leg = sum(np.linalg.norm(self.rest[n]) for n in ("LeftLeg", "LeftFoot"))
        self.count = count

    def loop(self, seconds):
        """Repeat the part that repeats best until it lasts long enough. Returns what fit() needs."""
        hips = self.place["Hips"]
        facing = self.turned["Hips"] @ np.array([0, -1., 0])
        yaw = np.unwrap(np.arctan2(facing[:, 0], -facing[:, 1]))
        level = np.stack([_spin(-a) for a in yaw])
        body = [n for n in self.place if n in ("LeftFoot", "RightFoot", "LeftLeg", "RightLeg", "LeftHand", "RightHand", "LeftForeArm", "RightForeArm", "Head")]
        shape = np.concatenate([(level @ (self.place[n]-hips)[:, :, None])[:, :, 0] for n in body]+[hips[:, 2:]], 1)/self.leg
        speed = np.gradient(shape, axis=0)*self.rate*.12
        feel = np.concatenate((shape, speed), 1)
        fade = max(2, round(.12*self.rate))
        # Someone who stops at the end of a run should go on running. Leave out the parts where little happens.
        busy = np.stack((np.linalg.norm(speed, axis=1), np.linalg.norm(np.gradient(hips[:, :2], axis=0), axis=1)*self.rate/self.leg), 1)
        total, enough = np.concatenate((np.zeros((1, 2)), np.cumsum(busy, 0))), .75*np.percentile(busy, 75, axis=0)
        least, best = round(.45*self.rate), (np.inf, 0, 0)
        for i in range(fade, self.count-least, 2):
            ends = np.arange(i+least, self.count)
            gap = np.linalg.norm(feel[ends]-feel[i], axis=1)
            gap[((total[ends]-total[i])/(ends-i)[:, None] < enough).any(1)] = np.inf
            j = int(np.argmin(gap))
            if gap[j] < best[0]:
                best = (gap[j], i, i+least+j)
        cost, i, j = best
        self.cost = cost
        if cost > .35:
            raise ValueError("This recording has no part that repeats. Play it once, or loop one of its other takes.")
        size, turn = j-i, yaw[j]-yaw[i]
        if abs(turn) < radians(30):
            turn = 0.                                   # Go straight on.
        rounds = int(np.ceil(seconds*self.rate/size))+1
        blend = np.clip((np.arange(size)-(size-fade))/fade, 0, 1)
        blend = blend*blend*(3-2*blend)
        spin, shift = np.eye(3), np.zeros(3)
        step_spin = _spin(turn)
        step_shift = (hips[j]-step_spin @ hips[i])*np.array([1, 1, 0])
        new = Take.__new__(Take)
        new.rate, new.rest, new.leg, new.count = self.rate, self.rest, self.leg, size*rounds
        place, turned = {n: [] for n in self.place}, {n: [] for n in self.turned}
        for _ in range(rounds):
            for n, p in self.place.items():             # The end of a round flows into the moment before its start.
                early = p[i-size+np.arange(size)] if i >= size else p[np.maximum(0, i-size+np.arange(size))]
                early = early @ step_spin.T+step_shift
                place[n].append((p[i:j]*(1-blend)[:, None]+early*blend[:, None]) @ spin.T+shift)
            for n, r in self.turned.items():
                early = step_spin @ r[np.maximum(0, i-size+np.arange(size))]
                turned[n].append(spin @ (r[i:j]*(1-blend)[:, None, None]+early*blend[:, None, None]))
            shift, spin = spin @ step_shift+shift, spin @ step_spin
        new.place = {n: np.concatenate(p) for n, p in place.items()}
        new.turned = {n: _square(np.concatenate(r)) for n, r in turned.items()}
        return new


def _turn(axis, angle):
    """Rotations around one axis or one for each moment."""
    x, y, z = np.broadcast_to(axis, (len(angle), 3)).T
    c, s = np.cos(angle), np.sin(angle)
    rows = [c+x*x*(1-c), x*y*(1-c)-z*s, x*z*(1-c)+y*s, y*x*(1-c)+z*s, c+y*y*(1-c), y*z*(1-c)-x*s, z*x*(1-c)-y*s, z*y*(1-c)+x*s, c+z*z*(1-c)]
    return np.stack(rows, 1).reshape(-1, 3, 3)


def _push(turned, amount, most):
    """Turn further in the same direction. What is turned far already, such as someone lying down, stays as it is."""
    angle = np.arccos(np.clip((np.trace(turned, axis1=1, axis2=2)-1)/2, -1, 1))
    axis = np.stack([turned[:, 2, 1]-turned[:, 1, 2], turned[:, 0, 2]-turned[:, 2, 0], turned[:, 1, 0]-turned[:, 0, 1]], 1)
    axis /= np.maximum(np.linalg.norm(axis, axis=1, keepdims=True), 1e-9)
    return _turn(axis, (amount-1)*angle*np.exp(-(angle/radians(most))**2)) @ turned


def forceful(take, force):
    """The same recording played bigger, as animators push a pose: a lean that grows with speed, more twist and arm swing, longer steps,
    higher feet and more bounce. The rhythm stays, feet on the ground stay there and the head keeps looking where it looked."""
    new = Take.__new__(Take)
    new.rate, new.rest, new.leg, new.count = take.rate, take.rest, take.leg, take.count
    more, back = force-1, lambda r: np.swapaxes(r, 1, 2)
    hips = take.place["Hips"]
    facing = take.turned["Hips"] @ np.array([0, -1., 0])
    yaw = _smooth(np.unwrap(np.arctan2(facing[:, 0], -facing[:, 1]))[:, None], .35*take.rate)[:, 0]
    level = np.stack([_spin(a) for a in yaw])
    pace = _smooth(np.gradient(hips[:, :2], axis=0), .3*take.rate)*take.rate/take.leg      # Leg lengths a second. A run has 3 and more.
    fast = np.linalg.norm(pace, axis=1)
    across = np.column_stack([-pace[:, 1], pace[:, 0], 0*fast])/np.maximum(fast, 1e-6)[:, None]
    upright = np.clip((take.turned["Spine1"][:, 2, 2]-.5)/.3, 0, 1)
    tilt = radians(26)*more*np.clip((fast-.8)/2.4, 0, 1.2)*upright
    middle = lambda r: _square(_smooth(r, .35*take.rate))
    turned = dict(take.turned)
    for n, part in (("Hips", .5), ("Spine", .8), ("Spine1", 1.)):
        own = back(level) @ take.turned[n]
        calm = middle(own)                              # The posture and the swing around it.
        turned[n] = _turn(across, part*tilt) @ level @ _push(own @ back(calm), 1+1.6*more, 50) @ _push(calm, 1+.7*more, 45)
    lean = turned["Spine1"] @ back(take.turned["Spine1"])
    if "Neck1" in turned:
        turned["Neck1"] = _square(.5*lean @ take.turned["Neck1"]+.5*take.turned["Neck1"])
    for side in ("Left", "Right"):
        arm = back(take.turned["Spine1"]) @ take.turned[side+"Arm"]
        calm = middle(arm)
        turned[side+"Shoulder"] = lean @ take.turned[side+"Shoulder"]
        turned[side+"Arm"] = turned["Spine1"] @ _push(arm @ back(calm), 1+2.2*more, 60) @ calm
        for n, above in (("ForeArm", "Arm"), ("Hand", "ForeArm")):
            turned[side+n] = turned[side+above] @ back(take.turned[side+above]) @ take.turned[side+n]
    new.turned = turned
    long, high = 1+.6*more, 1+.9*more
    ahead = level @ np.array([0, -1., 0])
    calm = _smooth(hips[:, 2:], .5*take.rate)
    root = np.column_stack([hips[:, :2]*long, calm+(hips[:, 2:]-calm)*high])
    ground = min(np.percentile(take.place[s+"ToeBase"][:, 2], 5) for s in ("Left", "Right"))
    falls = np.cross(across, [0, 0, 1.])*(-.35*take.leg*np.sin(tilt))[:, None]            # The hips run ahead of the feet.
    new.place = {}
    for n, p in take.place.items():
        own = p-hips
        if n.endswith(("Leg", "Foot", "ToeBase")):
            own = own+(own*ahead).sum(1, keepdims=True)*ahead*(long-1)
            up = np.maximum(0, p[:, 2]-ground-.06*take.leg)*(high-1)
            own[:, 2] = p[:, 2]+up*(p[:, 2] < hips[:, 2]-.35*take.leg)-root[:, 2]       # Feet on the ground stay there.
        new.place[n] = root+own+(0 if n.endswith(("Foot", "ToeBase")) else falls)
    for side in ("Left", "Right"):                      # The knee keeps its side of the leg, however far the leg reaches.
        hip, knee, ankle = (side+n for n in ("UpLeg", "Leg", "Foot"))
        old, now = (p[ankle]-p[hip] for p in (take.place, new.place))
        old, now = (v/np.linalg.norm(v, axis=1, keepdims=True) for v in (old, now))
        axis = np.cross(old, now)
        size = np.linalg.norm(axis, axis=1)
        turn = _turn(axis/np.maximum(size, 1e-9)[:, None], np.arctan2(size, (old*now).sum(1)))
        new.place[knee] = new.place[hip]+(turn @ (take.place[knee]-take.place[hip])[:, :, None])[:, :, 0]
        new.turned[hip] = turn @ take.turned[hip]
    return new


# Which joint of a recording turns each of our bones.
SPINE = {"pelvis": "Hips", "spine": "Spine", "chest": "Spine1", "neck": "Neck1", "head": "Head"}


class Fit:
    """A recording worked out for one character: every bone's turn, where the hips are and where the feet stand."""

    def __init__(self, rig, take):
        self.rate, self.count = take.rate, take.count
        joints = {n: (p, np.array(a), np.array(b)) for n, (p, a, b) in rig.joints.items()}
        sides = {}
        for limb, spec in rig.limbs.items():
            side = "Left" if joints[spec["bones"][0]][1][0] > 0 else "Right"
            sides.setdefault(bool(spec["planted"]), {})[side] = limb
        if [len(sides.get(k, ())) for k in (True, False)] != [2, 2] or "chest" not in joints:
            raise ValueError("Recorded movement needs a person with two arms and two legs, made with people, autorig or the same bone names")
        world, turned = {}, take.turned
        names = {**{n: s for n, s in SPINE.items() if n in joints}}
        for bone, source in names.items():
            world[bone] = turned[source]
        for side in ("Left", "Right"):
            limb = rig.limbs[sides[False][side]]
            upper, lower, hand = limb["bones"]
            above = joints[upper][0]
            if above not in world:                      # Collarbones move less than the recording says.
                own = np.swapaxes(turned["Spine1"], 1, 2) @ turned[side+"Shoulder"]
                world[above] = turned["Spine1"] @ _square(np.eye(3)*.4+own*.6)
            for bone, source, child in ((upper, "Arm", "ForeArm"), (lower, "ForeArm", "Hand"), (hand, "Hand", None)):
                rest = take.rest[side+(child or "Hand")]
                world[bone] = turned[side+source] @ _between(joints[bone][2]-joints[bone][1], rest)
        self.local = {}
        for bone, w in world.items():
            parent = joints[bone][0]
            while parent and parent not in world:
                parent = joints[parent][0]
            self.local[bone] = np.swapaxes(world[parent], 1, 2) @ w if parent else w
        legs = {side: rig.limbs[limb] for side, limb in sides[True].items()}
        scale = np.mean([rig.leg_length(limb) for limb in sides[True].values()])/take.leg
        root = take.place["Hips"]*scale
        base, seconds = joints[rig.root][1], 1/self.rate
        self.feet, lowest, slow, tall = {}, [], [], []
        for side, spec in legs.items():
            thigh, shin, foot = spec["bones"]
            hip, ankle = joints[thigh][1], joints[foot][1]
            ball = joints[spec["toes"]][1] if spec.get("toes") else joints[foot][2]
            heel, tip = np.array(spec.get("heel") or (*ankle[:2], 0)), joints[spec["toes"]][2] if spec.get("toes") else joints[foot][2]
            at = root+(world[rig.root] @ (hip-base))+(take.place[side+"Foot"]-take.place[side+"UpLeg"])*scale
            turn = turned[side+"Foot"]
            speed = np.linalg.norm(np.gradient(_smooth(take.place[side+"ToeBase"]*scale, 1.5), axis=0), axis=1)*self.rate
            high = take.place[side+"Foot"][:, 2]*scale
            # Only someone upright on their feet shows how a shoe stands and where the floor is. Lying down, it can be anywhere.
            stretch = (world[rig.root] @ (hip-base)+root-at)[:, 2]/(take.leg*scale)
            upright = next((stretch > part for part in (.9, .7) if (stretch > part).sum() > .3*self.rate), stretch > -9)
            still = upright & (speed < .25) & (high < np.percentile(high[upright], 15)+.02)
            if still.sum() > 5:                         # The marks on a shoe rarely sat level. The sole of someone standing does.
                up = np.median(turn[still][:, 2], 0)    # The world's up, seen from the foot.
                if up[2] > .8*np.linalg.norm(up):
                    turn = turn @ _between(np.array([0, 0, 1.]), up)
            sole = [p-ankle for p in (ball, heel, tip)]
            for p, z in zip(sole, (ball[2], 0, 0)):
                p[2] = z-ankle[2] if p is not sole[0] else -ankle[2]
            points = np.stack([at+turn @ p for p in sole], 1)
            lowest.append(points[:, :, 2].min(1))
            slow.append(upright & (speed < .3))
            tall.append(upright)
            bend = turned[side+"UpLeg"] @ _between(joints[thigh][2]-joints[thigh][1], take.rest[side+"Leg"]) @ np.array(spec["bend"])
            # A bent leg shows where its knee points. The thigh only has to tell while the leg is straight.
            line, knee = (take.place[side+n]-take.place[side+"UpLeg"] for n in ("Foot", "Leg"))
            line = line/np.linalg.norm(line, axis=1, keepdims=True)
            aside, front = (v-line*(v*line).sum(1, keepdims=True) for v in (knee/np.linalg.norm(knee, axis=1, keepdims=True), bend))
            size = np.linalg.norm(aside, axis=1, keepdims=True)
            part = np.clip((size-.08)/.2, 0, 1)
            part = part*part*(3-2*part)
            bend = aside/np.maximum(size, 1e-6)*part+front/np.maximum(np.linalg.norm(front, axis=1, keepdims=True), 1e-6)*(1-part)
            self.feet[sides[True][side]] = dict(at=at, turn=turn, sole=sole, speed=speed, bend=bend, hip=hip)
        lowest, slow = np.array(lowest), np.array(slow)
        near = lowest[:, np.any(tall, 0)].min(0)
        floor = np.median(lowest[slow]) if slow.sum() > 10 else np.percentile(near, 10)
        floor = min(floor, np.percentile(near, 25))
        root[:, 2] -= floor
        for foot in self.feet.values():
            foot["at"][:, 2] -= floor
            self._plant(foot)
        # Bend the knees a little where a planted foot would be out of reach.
        drop = np.zeros(self.count)
        for limb, foot in self.feet.items():
            most = .997*rig.leg_length(limb)
            hip = root+(world[rig.root] @ (foot["hip"]-base))
            away = foot["at"]-hip
            flat = np.minimum(np.linalg.norm(away[:, :2], axis=1), most*.98)
            drop = np.maximum(drop, np.where(foot["down"] > .5, -away[:, 2]-np.sqrt(most**2-flat**2), 0))
        width = max(1, round(.05*self.rate))
        wide = np.max([np.roll(drop, k) for k in range(-width, width+1)], 0)
        root[:, 2] -= _smooth(np.clip(wide, 0, .12)[:, None], width/2)[:, 0]
        self.root = root
        facing = world[rig.root] @ np.array([0, -1., 0])
        self.yaw = np.unwrap(np.arctan2(facing[:, 0], -facing[:, 1]))
        travel = np.concatenate((root[:1, :2], root[:, :2], root[-1:, :2]))
        self.pace = np.linalg.norm(_smooth(travel[2:]-travel[:-2], .4*self.rate), axis=1)*self.rate/2      # Meters a second.
        self.scale, self.seconds = scale, (self.count-1)*seconds

    def _plant(self, foot):
        """Hold the ball of the foot still while it carries weight and keep the shoe above the ground."""
        at, turn = foot["at"], foot["turn"]
        ball = at+turn @ foot["sole"][0]
        low = np.stack([at+turn @ p for p in foot["sole"]], 1)[:, :, 2].min(1)
        down = (foot["speed"] < .55) & (low < .05)
        gap, least = round(.05*self.rate), round(.07*self.rate)
        runs = []
        for i in np.flatnonzero(down):
            if runs and i-runs[-1][1] <= gap:
                runs[-1][1] = i
            else:
                runs.append([i, i])
        # A foot that travels in between has taken another stand.
        runs = [(a, b+1) for a, b in runs if b-a >= least]
        shift, w = np.zeros((self.count, 3)), max(1, round(.18*self.rate))
        ends = []
        for a, b in runs:
            while b-a > 2*least and np.linalg.norm(ball[a:b, :2].max(0)-ball[a:b, :2].min(0)) > .09:
                cut = a+int(np.argmax(np.linalg.norm(ball[a:b, :2]-ball[a, :2], axis=1) > .05))
                cut = max(a+least, min(cut, b-least))
                pause = min(round(.1*self.rate), (cut-a)//2)        # Glide to the next stand instead of hopping.
                ends.append((a, cut-pause))
                a = min(cut+pause, b-1)
            ends.append((a, b))
        for a, b in ends:
            hold = np.array([*np.median(ball[a:b, :2], 0), 0])
            shift[a:b] = hold-ball[a:b]
            shift[a:b, 2] = -low[a:b]
        marks = [(None, 0), *ends, (self.count, None)]
        for (_, b), (a, _) in zip(marks, marks[1:]):
            before = shift[b-1].copy() if b else np.zeros(3)
            after = shift[a].copy() if a < self.count else np.zeros(3)
            size = a-b
            if size <= 0:
                continue
            t = np.arange(1, size+1)
            reach = min(w, size+1)
            fall = lambda u: 1-np.clip(u, 0, 1)**2*(3-2*np.clip(u, 0, 1))
            shift[b:a] = before*fall(t/reach)[:, None]+after*fall((size+1-t)/reach)[:, None]
        at += shift
        low = np.stack([at+turn @ p for p in foot["sole"]], 1)[:, :, 2].min(1)
        at[:, 2] += np.maximum(0, -low)
        foot["down"] = np.zeros(self.count)
        for a, b in ends:
            foot["down"][a:b] = 1

    def step(self, seconds):
        """Where the ankles are, seen from the hips. Tells which foot is in front and which is up."""
        i = min(self.count-1, max(0, round(seconds*self.rate)))
        back = _spin(-self.yaw[i])
        return np.concatenate([back @ (foot["at"][i]-self.root[i]) for _, foot in sorted(self.feet.items())])

    def at(self, seconds):
        """Everything at one moment, between the samples."""
        x = min(max(0., seconds*self.rate), self.count-1.001)
        i, t = int(x), x-int(x)
        mix = lambda rows: rows[i]*(1-t)+rows[i+1]*t
        return (mix(self.root), {n: _square(mix(r)) for n, r in self.local.items()},
                {n: (mix(f["at"]), _square(mix(f["turn"])), mix(f["bend"]), mix(f["down"])) for n, f in self.feet.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=15)
    find.add_argument("--seconds", type=float, help="only those that last at least this long")
    get = commands.add_parser("add")
    get.add_argument("film")
    get.add_argument("ids", nargs="+")
    a = parser.parse_args()
    try:
        answer = search(a.query, a.limit, a.seconds) if a.command == "search" else [add(a.film, key) for key in a.ids]
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(answer, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
