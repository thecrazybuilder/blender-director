"""Realistic people from parts by the MakeHuman artists. The parts are CC0, free for any use.

    people.py search "short messy hair" [--kind hair]
    people.py make FILM NAME --gender woman --age 24 --hair messy_bob --hair-color 4a2620 --wear tank_top=8a8578 slim_trousers

Search and make run outside Blender. Make downloads only the chosen parts into the film and draws a picture of the
person. Stage code then calls people.person(scene, "name"), so rendering works offline. Standard library only.
"""
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path, PurePosixPath
import argparse
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile

BODY = ("https://extensions.blender.org/download/sha256:c075b3e9b94b8e5556a5f03f4653602d02ea306de08126e8f55ed6dee28a2dad/"
        "add-on-mpfb-v2.0.18.zip")
PACK = "https://files2.makehumancommunity.org/asset_packs/{0}/{0}_cc0.zip"
HOSTS = {"extensions.blender.org", "files.makehumancommunity.org", "files1.makehumancommunity.org", "files2.makehumancommunity.org"}
AGENT = "asset-downloader/1.0"
CREDIT = "People made with MakeHuman parts, https://static.makehumancommunity.org. The parts are CC0, free for any use."
FOLDER = PurePosixPath("assets/people")
SUFFIXES = {".obj", ".mhclo", ".mhmat", ".png", ".jpg", ".jpeg"}
LIMIT = 80 * 1024**2                    # No single part comes close to this.
CLOTHES = ("top", "bottom", "full", "shoes", "hat", "glasses", "gloves")
KINDS = ("hair", "beard", *CLOTHES, "skin", "brows", "lashes")
RACES = {"european": "caucasian", "african": "african", "asian": "asian"}
# Every person has these, and clothes that cover the chest and hips.
ALWAYS = {"eyeballs": "eyes/high-poly", "teeth": "teeth/teeth_base", "tongue": "tongue/tongue01"}
UNITS = ("eye-left-closure eye-left-opened-up eye-left-slit eye-right-closure eye-right-opened-up eye-right-slit eyebrows-left-down "
         "eyebrows-left-extern-up eyebrows-left-inner-up eyebrows-left-up eyebrows-right-down eyebrows-right-extern-up "
         "eyebrows-right-inner-up eyebrows-right-up mouth-compression mouth-corner-puller mouth-depression-retraction mouth-depression "
         "mouth-elevation mouth-eversion mouth-open mouth-parling mouth-part-later mouth-protusion mouth-pursing mouth-retraction "
         "mouth-upward-retraction neck-platysma nose-compression nose-depression nose-left-dilatation nose-left-elevation "
         "nose-right-dilatation nose-right-elevation").split()
# Haircuts that grow strand by strand. hair.py reads them, and cut= changes any of these choices.
CUT = dict(length="chin", fringe=None, fringe_way="straight", comb="part", part=.35, side=1, tie=None, volume=.35, mess=.25, layers=.1, curl=0.,
           locks=.6, sides=1., face=.3, strands=24000, thick=.00005)
CUTS = {
    "strand_bob": ("straight, to the chin, side parting", dict(mess=.12, locks=.5)),
    "strand_choppy_bob": ("uneven bob to the jaw with a side fringe and messy tips", dict(length="chin", fringe="cheek", fringe_way="side", mess=.65, layers=.25, volume=.3, locks=.8)),
    "strand_fringe_bob": ("to the neck, straight fringe to the brows", dict(length="neck", fringe="brow", part=0, mess=.15)),
    "strand_pixie": ("short and soft, combed to the side", dict(length=.075, sides=.5, fringe=.085, fringe_way="side", mess=.5, volume=.35)),
    "strand_shoulder": ("to the shoulders, light layers", dict(length="shoulders", mess=.3, layers=.25)),
    "strand_long": ("long and straight, to the chest", dict(length="chest", mess=.2, layers=.2)),
    "strand_waves": ("long loose waves", dict(length="chest", curl=.32, mess=.35, layers=.3, volume=.5, locks=.8)),
    "strand_ponytail": ("tied at the back of the head", dict(length="shoulders", tie="middle", mess=.15, volume=.1, layers=0)),
    "strand_high_ponytail": ("tied high", dict(length="neck", tie="high", mess=.15, volume=.1, layers=0)),
    "strand_curls": ("full, springy curls to the jaw", dict(length="jaw", comb="up", curl=.62, mess=.5, layers=.6, volume=.5, locks=.9)),
    "strand_afro": ("round, tight curls", dict(length=.075, comb="up", curl=1., mess=.4, volume=.9, locks=.3, strands=16000)),
    "strand_side_part": ("short sides, longer top combed to the side", dict(length=.085, sides=.2, part=.6, mess=.3, volume=.6, locks=.7)),
    "strand_swept_back": ("short sides, top combed back", dict(length=.11, sides=.2, comb="back", mess=.3, volume=.6, locks=.7)),
    "strand_messy_short": ("short and tousled", dict(length=.06, sides=.5, comb="forward", mess=.9, volume=.55, locks=.8)),
    "strand_crop": ("very short", dict(length=.022, sides=.45, comb="forward", mess=.3, volume=.2, locks=.2)),
    "strand_buzz": ("shaved to a few millimeters", dict(length=.006, sides=.8, comb="up", mess=.1, volume=0, locks=0, strands=30000)),
}
BEARD = {**CUT, "comb": "beard", "area": "full", "strands": 9000, "thick": .00006, "locks": .35, "volume": .12, "mess": .35, "sides": .45}
BEARDS = {
    "strand_stubble": ("a few days without shaving", dict(length=.0045, locks=0, mess=.2, sides=.9, strands=11000)),
    "strand_short_beard": ("trimmed close", dict(length=.012, locks=.1)),
    "strand_full_beard": ("full, a hand's width below the chin", dict(length=.045, sides=.3, volume=.25, locks=.5, strands=14000)),
    "strand_long_beard": ("long and wild", dict(length=.16, sides=.2, volume=.35, mess=.7, locks=.7, curl=.2, strands=16000)),
    "strand_goatee": ("around the mouth and chin", dict(length=.016, area="chin", strands=5000)),
    "strand_moustache": ("upper lip only", dict(length=.014, area="lip", sides=1., strands=2200)),
}
SAME = {"pant": "trouser", "slack": "trouser", "vest": "tank", "singlet": "tank", "undershirt": "tank", "jumper": "sweater", "pullover": "sweater",
        "tee": "tshirt", "coat": "jacket", "trainer": "sneaker", "sandal": "flat", "gown": "dress", "armour": "armor", "cloak": "robe", "tie": "suit",
        "blond": "hair", "fringe": "bang", "mustache": "moustache", "spectacle": "glass", "eyeglass": "glass", "bald": "buzz"}
LEVELS = ("brow", "eyes", "cheek", "ear", "jaw", "chin", "neck", "shoulders", "chest", "back", "waist")


@cache
def catalog():
    parts = json.loads(Path(__file__).with_name("people.json").read_text(encoding="utf-8"))
    parts["items"] = {**{k: ("hair", "", "", "real strands, "+about) for k, (about, _) in CUTS.items()},
                      **{k: ("beard", "", "", "real strands, "+about) for k, (about, _) in BEARDS.items()}, **parts["items"]}
    return parts


def search(query="", kind=None, limit=20):
    """Hair, clothes, skins and more that match the words, or everything of one kind."""
    if kind and kind not in (*KINDS, "shape"):
        raise ValueError(f"Choose a kind from {', '.join((*KINDS, 'shape'))}")
    rows = []
    labels = {key: f"{key} {sort} {about}".lower().replace("_", " ") for key, (sort, _, _, about) in catalog()["items"].items()}
    words = {SAME.get(w.rstrip("s"), w.rstrip("s")) for w in re.findall(r"[a-z0-9]+", query.lower())}
    rare = {w: 1/max(1, sum(w in label for label in labels.values()))**.5 for w in words}       # A word that fits few things says more.
    if kind == "shape":
        for group, names in catalog()["shapes"].items():
            for name, ends in names.items():
                hits = sum(w in f"{group} {name}" for w in words)
                if hits or not words:
                    low, _, high = ends.strip("*").partition("|")
                    rows.append((hits, dict(id=name, about=f"-1 is {low}, 1 is {high}" if high else "0 to 1")))
    else:
        for key, (sort, _, _, about) in catalog()["items"].items():
            hits = sum(rare[w] for w in words if w in labels[key])
            if (hits or not words) and kind in (None, sort):
                rows.append((hits+.2*key.startswith("strand_"), dict(id=key, kind=sort, about=about)))      # Real strands first.
    rows.sort(key=lambda r: -r[0])
    return dict(matches=len(rows), parts=[row for _, row in rows[:limit]], credit=CREDIT)


# Outside Blender

def _trusted(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise ValueError("The server sent an unexpected download address")


class _Remote(io.RawIOBase):
    """A file on a server that is read piece by piece, so one item does not cost a whole archive."""

    def __init__(self, url):
        self.url, self.at = url, 0
        with self._open("HEAD") as answer:
            self.size = int(answer.headers["Content-Length"])
            self.url = answer.geturl()

    def _open(self, method="GET", **headers):
        _trusted(self.url)
        answer = urllib.request.urlopen(urllib.request.Request(self.url, method=method, headers={"User-Agent": AGENT, **headers}), timeout=45)
        try:
            _trusted(answer.geturl())   # Also after a redirect.
        except ValueError:
            answer.close()
            raise
        return answer

    def readable(self):
        return True

    seekable = readable

    def tell(self):
        return self.at

    def seek(self, offset, whence=0):
        self.at = (0, self.at, self.size)[whence]+offset
        return self.at

    def readinto(self, buffer):
        last = min(self.size, self.at+len(buffer))-1
        if last < self.at:
            return 0
        with self._open(Range=f"bytes={self.at}-{last}") as answer:
            if answer.status != 206:
                raise ValueError("The server does not send parts of files at the moment. Try again later.")
            data = answer.read(len(buffer))
        buffer[:len(data)] = data
        self.at += len(data)
        return len(data)


def _archive(url):
    return zipfile.ZipFile(io.BufferedReader(_Remote(url), 1 << 17))


def _fetch(url, jobs):
    """Save chosen files of an archive as {name in the archive or folder/: target}. Returns bytes saved."""
    total = 0
    with _archive(url) as source:
        for wanted, target in jobs.items():
            folder = wanted.endswith("/")                   # Items are flat folders.
            found = [i for i in source.infolist() if not i.is_dir() and (i.filename == wanted if not folder else
                     i.filename.startswith(wanted) and PurePosixPath(i.filename).suffix.lower() in SUFFIXES)]
            if not found:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            # Everything arrives beside its place and moves there when complete, so an interruption leaves nothing half done.
            with tempfile.TemporaryDirectory(dir=target.parent, prefix=".part-", ignore_cleanup_errors=True) as temp:
                fresh = Path(temp) / "new"
                fresh.mkdir()
                for info in found:
                    name = PurePosixPath(info.filename).name
                    if info.file_size > LIMIT:
                        raise ValueError(f"{name} is unexpectedly large")
                    data = source.read(info)                # Checks that it arrived undamaged.
                    (fresh / name).write_bytes(data)
                    total += len(data)
                try:
                    os.replace(fresh if folder else fresh / name, target)
                except OSError:
                    if not target.exists():                 # Another person with the same clothes may have been quicker.
                        raise
    return total


def _patiently(url, jobs):
    for wait in (1, 3, None):
        try:
            return _fetch(url, {k: t for k, t in jobs.items() if not t.exists()})
        except (OSError, zipfile.BadZipFile):
            if wait is None:
                raise
            time.sleep(wait)


def _mix(value, *steps):
    """Split a slider between the two named shapes around it."""
    for (low, a), (high, b) in zip(steps, steps[1:]):
        if value <= high:
            t = min(1., max(0., (value-low)/(high-low)))
            return {k: w for k, w in ((a, 1-t), (b, t)) if w > .001 and k}
    return {steps[-1][1]: 1.}


def _macros(gender, age, looks, build, muscle, tall, proportions):
    """The artists' body shapes that add up to this person, as {path: amount}."""
    genders = _mix(gender, (0, "female"), (1, "male"))
    ages = _mix(age, (1, "baby"), (11, "child"), (25, "young"), (90, "old"))
    muscles = _mix(muscle, (0, "minmuscle"), (.5, "averagemuscle"), (1, "maxmuscle"))
    weights = _mix(build, (0, "minweight"), (.5, "averageweight"), (1, "maxweight"))
    out = {}

    def add(name, amount):
        out[name] = out.get(name, 0)+amount
    for g, a in ((g, a) for g in genders for a in ages):
        both = genders[g]*ages[a]
        for race, part in looks.items():
            add(f"{RACES[race]}-{g}-{a}", both*part)
        for m, w in ((m, w) for m in muscles for w in weights):
            amount = both*muscles[m]*weights[w]
            if a == "baby" and "average" not in (m[:7], w[:7]):
                m, w = "averagemuscle", "averageweight"         # The artists made fewer shapes for the very young.
            add(f"universal-{g}-{a}-{m}-{w}", amount)
            for p, part in _mix(proportions, (0, "uncommonproportions"), (.5, ""), (1, "idealproportions")).items() if a != "baby" else ():
                add(f"proportions/{g}-{a}-{m}-{w}-{p}", amount*part)
            for h, part in _mix(tall, (0, "minheight"), (.5, ""), (1, "maxheight")).items():
                add(f"height/{g}-{a}-{m}-{w}-{h}", amount*part)
    return {f"macrodetails/{name}": round(v, 4) for name, v in out.items() if v > .002}


def _details(shape):
    out, groups = {}, catalog()["shapes"]
    for name, amount in (shape or {}).items():
        group = next((g for g, names in groups.items() if name in names), None)
        if not group:
            close = [n for names in groups.values() for n in names if any(w in n for w in name.split("-") if len(w) > 2)]
            raise ValueError(f"No shape called {name}. " + (f"Close: {', '.join(close[:12])}" if close else "Find names with search(kind='shape')."))
        ends = groups[group][name]                      # A star marks shapes with a left and a right half.
        low, _, high = ends.strip("*").partition("|")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not -1 <= amount <= 1 or (not high and amount < 0):
            raise ValueError(f"Use {'-1' if high else '0'} to 1 for {name}")
        stem = name.removesuffix("-"+high) if high else name
        for side in ("l-", "r-") if "*" in ends else ("",):
            out[f"{group}/{side}{stem}"+(f"-{high if amount > 0 else low}" if high else "")] = round(abs(amount), 4)
    return out


def _pairs(rows):
    """'asian=.5' becomes {'asian': .5}, and 'asian' alone counts as 1."""
    try:
        return {k: float(v or 1) for k, _, v in (row.partition("=") for row in rows)}
    except ValueError:
        raise ValueError(f"Write amounts as name=number, for example asian=.5. Got {' '.join(rows)}") from None


def _color(text):
    if not re.fullmatch(r"#?[0-9a-fA-F]{6}", text or ""):
        raise ValueError(f"Write colors as six hex digits, for example 5a2a22. Got {text}")
    return text.lstrip("#").lower()


def _cut(name, changes=None):
    """A haircut from CUTS, or a beard, with a few choices changed."""
    if name in BEARDS:
        return {**BEARD, **BEARDS[name][1]}
    changes = dict(changes or {})
    if changes and name not in CUTS:
        raise ValueError(f"cut changes hair made of strands. Choose hair from {', '.join(CUTS)}")
    if name not in CUTS:
        return None
    if set(changes)-set(CUT):
        raise ValueError(f"A cut has no {', '.join(sorted(set(changes)-set(CUT)))}. Use {', '.join(CUT)}")
    cut = {**CUT, **CUTS[name][1], **changes}
    options = {"comb": ("part", "back", "forward", "up"), "tie": (None, "low", "middle", "high"), "fringe_way": ("straight", "side"), "side": (1, -1)}
    for key, allowed in options.items():
        if cut[key] not in allowed:
            raise ValueError(f"Use {', '.join(str(a) for a in allowed)} for {key}")
    for key in ("length", "fringe"):
        value = cut[key]
        if isinstance(value, str) and value not in LEVELS or isinstance(value, (int, float)) and not .004 <= value <= .6 or value is None and key == "length":
            raise ValueError(f"Use meters from .004 to .6 or one of {', '.join(LEVELS)} for {key}")
    for key, low, high in (("part", 0, 1), ("volume", 0, 1), ("mess", 0, 1), ("layers", 0, 1), ("curl", 0, 1), ("locks", 0, 1), ("sides", 0, 1), ("face", 0, 1),
                           ("strands", 500, 80000), ("thick", .00002, .0002)):
        if not isinstance(cut[key], (int, float)) or not low <= cut[key] <= high:
            raise ValueError(f"Use {low} to {high} for {key}")
    return cut


def _part(entry, *kinds):
    """'boots=5a4030' becomes a catalog item with a color."""
    key, _, color = entry.partition("=")
    items = catalog()["items"]
    if key not in items or items[key][0] not in kinds:
        close = [p["id"] for p in search(key.replace("_", " "))["parts"] if p["kind"] in kinds][:6]
        raise ValueError(f"No {' or '.join(kinds)} called {key}. " + (f"Close: {', '.join(close)}" if close else "Look with search()."))
    return dict(id=key, kind=items[key][0], **({"color": _color(color)} if color else {}))


def make(film, name, *, gender="woman", age=30, looks="european", height=None, build=.5, muscle=.5, proportions=.6, skin=None, hair=None,
         cut=None, hair_color=None, eyes="brown", brows="natural_brows", lashes=None, beard=None, wear=(), shape=None, cartoon=0., preview=True):
    """Save a person in a film. The same call again only updates what changed.

    gender      woman, man, or a number from 0 (woman) to 1 (man)
    looks       european, african, asian, or a mix such as "asian=.5 european=.5"
    height      meters. An ordinary height for the age otherwise.
    build       0 thin, .5 average, 1 heavy
    muscle      0 weak, .5 average, 1 strong
    cut         changes to a strand_ haircut, such as {"length": "jaw", "fringe": "brow", "mess": .6}. See CUT and CUTS.
    wear        clothes from search(), each with an optional color, such as "leather_boots=5a4030"
    cartoon     0 for a real person, 1 for one from an animated film: a large head, big round eyes, a small nose, thin limbs and painted skin
    shape       {name: amount} for details such as {"nose-scale-horiz": -.4}. Names come from search(kind="shape")."""
    film = Path(film).resolve()
    home = film / FOLDER
    if home.resolve() != home:
        raise ValueError("Symlinks are not allowed inside a film")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,40}", name) or name in ("parts", "body"):
        raise ValueError("Name the person with small letters, digits, - or _, for example mira")
    sex = {"woman": 0., "girl": 0., "man": 1., "boy": 1.}.get(gender, gender)
    if isinstance(sex, str) or not 0 <= sex <= 1:
        raise ValueError("Use woman, man, or a number from 0 to 1 for gender")
    if isinstance(looks, str):
        looks = _pairs(looks.split())
    looks = dict(looks)
    if not looks or set(looks)-set(RACES) or min(looks.values()) < 0 or not sum(looks.values()):
        raise ValueError(f"Mix looks from {', '.join(RACES)}")
    looks = {k: v/sum(looks.values()) for k, v in looks.items() if v}
    if not 1 <= age <= 90:
        raise ValueError("Use an age from 1 to 90")
    for label, value in (("build", build), ("muscle", muscle), ("proportions", proportions), ("cartoon", cartoon)):
        if not 0 <= value <= 1:
            raise ValueError(f"Use 0 to 1 for {label}")
    if eyes not in catalog()["eyes"]:
        raise ValueError(f"Choose eyes from {', '.join(catalog()['eyes'])}")
    main, who = max(looks, key=looks.get), "man" if sex >= .5 else "woman"
    size = min(1., .45+.55*((age-1)/16)**.8) if age < 17 else 1.
    usual = (1.65+.13*sex)*size
    if height and not .5*usual < height < 1.5*usual:
        raise ValueError(f"Use a height in meters. About {usual:.2f} is usual here.")
    tall = min(1., max(0., .5+((height or usual)/usual-1)/.30))

    parts = [_part(entry, *CLOTHES) for entry in wear]
    kinds = [p["kind"] for p in parts]
    if len({p["id"] for p in parts}) < len(parts):
        raise ValueError("Name each piece of clothing once")
    added = [d for d, covers in ((f"plain_tshirt_{who[0]}=6c7680", ("top", "full")), ("loose_trousers=3a3d42" if who == "man" else "slim_trousers", ("bottom", "full")))
             if not set(covers) & set(kinds)]
    parts += [_part(entry, *CLOTHES) for entry in added]
    parts.append(_part(skin or f"{'young' if age < 42 else 'middleage' if age < 62 else 'old'}_{main}_{who}", "skin"))
    parts.append(_part(brows, "brows"))
    parts.append(_part(lashes or ("natural_lashes" if who == "woman" else "fine_lashes"), "lashes"))
    usual_color = "8f8a86" if age > 64 else {"european": "4a3224", "african": "14100e", "asian": "15110f"}[main]
    grown = None
    if not hair:                                        # Nobody is bald because someone forgot to mention hair.
        hair = "strand_buzz" if age < 3 else {"african": ("strand_curls", "strand_buzz")}.get(main, ("strand_shoulder", "strand_side_part"))[who == "man"]
        added.append(hair)
    if hair != "none":
        part = _part(hair, "hair")
        grown = _cut(part["id"], cut)
        if grown:
            grown = {"cut": grown, "color": part.get("color") or _color(hair_color or usual_color)}
        else:
            parts.append(part)
    elif cut:
        raise ValueError(f"Choose hair for the cut, one of {', '.join(CUTS)}")
    whiskers = None
    if beard:
        part = _part(beard, "beard")
        whiskers = _cut(part["id"])
        if whiskers:
            whiskers = {"cut": whiskers, "color": part.get("color") or (_color(hair_color) if hair_color else grown["color"] if grown else usual_color)}
        else:
            parts.append(part)
    if hair_color:
        for p in parts:
            if p["kind"] in ("hair", "beard", "brows"):
                p.setdefault("color", _color(hair_color))
    shapes = {**_macros(sex, age, looks, build, muscle, tall, proportions), **_details(shape)}

    # Only fetch what the film does not have yet.
    jobs, items = {}, catalog()["items"]

    def want(url, inside, target, there):
        if not there.exists():
            jobs.setdefault(url, {})[inside] = target
    body = home / "body"
    race = RACES[main]
    want(BODY, "data/3dobjs/base.obj", body/"base.obj", body/"base.obj")
    want(BODY, "data/rigs/standard/weights.default.json", body/"weights.json", body/"weights.json")
    for path in (*shapes, *(f"expression/units/{race}/{unit}" for unit in UNITS)):
        file = body / "targets" / (path+".target.gz")
        want(BODY, f"data/targets/{path}.target.gz", file, file)
    for key, inside in ALWAYS.items():
        want(PACK.format("makehuman_system_assets"), inside+"/", home/"parts"/key, home/"parts"/key)
    for ending in (".mhmat", "_eye.png"):
        file = home / "parts" / "eyes" / (eyes+ending)
        want(PACK.format("makehuman_system_assets"), f"eyes/materials/{eyes}{ending}", file, file)
    for p in parts:
        _, pack, inside, _ = items[p["id"]]
        want(PACK.format(pack), inside+"/", home/"parts"/p["id"], home/"parts"/p["id"])
    try:
        shares = [(url, dict(list(files.items())[k::n])) for url, files in jobs.items() for n in [-(-len(files)//12)] for k in range(n)]
        with ThreadPoolExecutor(8) as pool:
            saved_bytes = sum(pool.map(lambda share: _patiently(*share), shares))
    except (OSError, zipfile.BadZipFile) as error:
        raise ValueError(f"The download stopped. Try again. {error}") from None
    missing = [str(t.relative_to(home)) for job in jobs.values() for t in job.values() if not t.exists()]
    if missing:
        raise ValueError(f"The server no longer has {', '.join(missing[:3])}. Choose another part.")
    details = dict(name=name, gender=gender, age=age, looks=main, height=round(height or usual, 3), eyes=eyes, shapes=shapes, parts=parts, **({"hair": grown} if grown else {}), **({"beard": whiskers} if whiskers else {}), **({"cartoon": cartoon} if cartoon else {}),
                   license="CC0", credit=CREDIT)
    (home / f"{name}.json").write_text(json.dumps(details, indent=1), encoding="utf-8")
    answer = dict(person=name, height_m=details["height"], wears=[p["id"] for p in parts if p["kind"] in CLOTHES],
                  megabytes=round(saved_bytes/1e6, 1), use=f"people.person(scene, {name!r})", credit=CREDIT)
    if added:
        answer["added"] = "Nobody goes without hair, a top and something below. Added "+", ".join(e.partition("=")[0] for e in added)+"."
    if preview:
        try:
            answer["picture"] = str(picture(film, name))
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            answer["no_picture"] = f"{name} is saved, but the picture failed. {error}"
    return answer


def picture(film, name):
    """Draw the face, the whole body and the main expressions of a saved person."""
    import director
    film = Path(film).resolve()
    out = film / FOLDER / f"{name}.jpg"
    run = subprocess.run([director.require_blender(), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P",
                          str(Path(__file__).with_name("people_rig.py")), "--", str(film), name, str(out)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    if run.returncode or not out.is_file():
        lines = [line for line in (run.stdout+run.stderr).splitlines() if "Error" in line and "EGL" not in line and "script failed" not in line]    # Harmless without a screen.
        why = "The system stopped it, most likely because memory ran out. Close other programs or renders and try again" if run.returncode in (-9, 137) else lines[-1] if lines else ""
        raise ValueError(f"Blender could not draw {name}. {why}")
    return out


def saved(film):
    """The people kept in a film."""
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((Path(film) / FOLDER).glob("[!.]*.json"))]


def paths(film):
    """Every file of the saved people, relative to the film, for packaging."""
    home = Path(film) / FOLDER
    people = saved(film)
    if not people:
        return []
    used = {p["id"] for person in people for p in person["parts"]} | set(ALWAYS) | {"eyes"}
    files = [p for p in sorted(home.rglob("*")) if p.is_file() and not p.name.startswith(".") and p.suffix != ".jpg"
             or p.is_file() and "parts" in p.relative_to(home).parts]
    keep = [p for p in files if p.relative_to(home).parts[0] != "parts" or p.relative_to(home).parts[1] in used]
    return [p.relative_to(film).as_posix() for p in keep]


# Inside Blender. The stage runner starts in the film folder.

def person(scene, name, film=None, cloth=True):
    """Bring in a saved person, standing at the center and facing -Y. See references/people.md for posing.

    Clothes fold and swing in the picture. Use cloth=False for people far away or in a crowd, which saves about a third of a second a frame."""
    from people_rig import Person
    return Person(scene, name, Path(film or Path.cwd()) / FOLDER, cloth)


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="action", required=True)
    find = sub.add_parser("search", help="find hair, clothes, skins and body shapes")
    find.add_argument("query", nargs="?", default="")
    find.add_argument("--kind", choices=(*KINDS, "shape"))
    find.add_argument("--limit", type=int, default=20)
    new = sub.add_parser("make", help="save a person in a film")
    new.add_argument("film", type=Path)
    new.add_argument("name")
    new.add_argument("--gender", default="woman", help="woman, man, or 0 to 1")
    new.add_argument("--age", type=float, default=30)
    new.add_argument("--looks", nargs="+", default=["european"], help="european, african, asian, or a mix such as asian=.5 european=.5")
    new.add_argument("--height", type=float, help="meters")
    for label, about, usual in (("build", "0 thin to 1 heavy", .5), ("muscle", "0 weak to 1 strong", .5), ("proportions", "0 to 1", .6), ("cartoon", "0 for a real person to 1 for one from an animated film", 0.)):
        new.add_argument("--"+label, type=float, default=usual, help=about)
    new.add_argument("--cut", nargs="+", default=[], metavar="CHOICE=VALUE", help="change a strand_ haircut: "+", ".join(f"{k}={v}" for k, v in CUT.items()))
    for label in ("skin", "hair", "hair-color", "beard", "lashes"):
        new.add_argument("--"+label)
    new.add_argument("--eyes", default="brown")
    new.add_argument("--brows", default="natural_brows")
    new.add_argument("--wear", nargs="+", default=[], metavar="ID[=COLOR]")
    new.add_argument("--shape", nargs="+", default=[], metavar="NAME=AMOUNT")
    new.add_argument("--no-preview", action="store_true")
    args = vars(cli.parse_args())
    try:
        if args.pop("action") == "search":
            answer = search(args["query"], args["kind"], args["limit"])
        else:
            args["looks"], args["shape"] = _pairs(args["looks"]), _pairs(args["shape"])
            args["cut"] = {k: float(v) if re.fullmatch(r"-?[\d.]+", v) else None if v == "none" else v for k, _, v in (e.partition("=") for e in args["cut"])}
            if re.fullmatch(r"[\d.]+", args["gender"]):
                args["gender"] = float(args["gender"])
            args["preview"] = not args.pop("no_preview")
            answer = make(args.pop("film"), args.pop("name"), **args)
    except (ValueError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(answer, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
