"""Finished characters by the artists of Blender Studio, ready to act. Free for any use if the film credits them (CC BY).

    studio_cast.py search ["funny old man"]
    studio_cast.py add FILM ellie

Search and add run outside Blender. Add downloads one character into the film, checks it, saves the credit and draws a
picture. Stage code then calls studio_cast.actor(scene, "ellie"), so rendering works offline. Standard library only.
"""
from functools import cache
from pathlib import Path, PurePosixPath
import argparse
import hashlib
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

SITE = "https://studio.blender.org"
AGENT = "asset-downloader/1.0"
LICENSE = "CC BY 4.0, https://creativecommons.org/licenses/by/4.0/"
FOLDER = PurePosixPath("assets/cast")
SUFFIXES = {".blend", ".png", ".jpg", ".jpeg", ".exr", ".tif", ".tiff"}
LIMIT = 400 * 1024**2


@cache
def catalog():
    return json.loads(Path(__file__).with_name("studio_cast.json").read_text(encoding="utf-8"))["characters"]


def _summary(key):
    one = catalog()[key]
    return dict(id=key, name=one["title"], about=one["about"], height_m=one["height"], megabytes=round(one["size"]/1e6), page=SITE+one["page"])


def search(query=""):
    """The characters, those that fit the words best first."""
    words = {w.rstrip("s") for w in re.findall(r"[a-z]{3,}", query.lower())}
    rows = [(sum(w in f"{key} {one['title']} {one['about']}".lower() for w in words), key) for key, one in catalog().items()]
    rows.sort(key=lambda r: -r[0])
    return dict(characters=[_summary(key) for _, key in rows], fit=[key for hits, key in rows if hits],
                note="Pick one of these whenever it can play the part. Build a character only if none can.", license=LICENSE+". Name the artists wherever the film is shown.")


def credit(key):
    one = catalog()[key]
    return f"{one['title']}: {one.get('credit', one['title']+' Rig (CC) Blender Foundation | studio.blender.org')}, {SITE}{one['page']}, {LICENSE}. Posed and lit for this film."


def _download(url, size, digest, target):
    """Save a file that has to be exactly the one we know."""
    if urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(SITE).hostname:
        raise ValueError("Unexpected download address")
    for wait in (1, 3, None):
        try:
            found, total = hashlib.sha256(), 0
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=60) as answer, target.open("wb") as out:
                if urllib.parse.urlsplit(answer.geturl())[:2] != urllib.parse.urlsplit(SITE)[:2]:
                    raise ValueError("The server sent an unexpected download address")
                while block := answer.read(1 << 20):
                    total += len(block)
                    if total > size:
                        break
                    found.update(block)
                    out.write(block)
            if total == size and found.hexdigest() == digest:
                return
            raise OSError("The file is not the one we know. The artists may have replaced it" if total >= size else "The download stopped early")
        except OSError as error:
            if wait is None:
                raise ValueError(f"The download failed. Try again, or choose another character. {error}") from None
            time.sleep(wait)


def _unpack(archive, inside, target):
    """Only the character and the pictures beside it, never anything that could run."""
    folder = PurePosixPath(inside).parent
    with zipfile.ZipFile(archive) as source:
        for info in source.infolist():
            path = PurePosixPath(info.filename)
            if info.is_dir() or folder not in path.parents or path.suffix.lower() not in SUFFIXES or path.suffix == ".blend" and str(path) != inside:
                continue
            own = path.relative_to(folder)
            if ".." in own.parts or info.file_size > LIMIT:
                raise ValueError("The archive holds something unexpected")
            place = target / ("character.blend" if str(path) == inside else own)
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(source.read(info))


def add(film, key, picture=True):
    """Save a character in the film with its license, and draw a picture. A second call does nothing new."""
    film = Path(film).resolve()
    if key not in catalog():
        raise ValueError(f"No character called {key}. Choose from {', '.join(catalog())}")
    home, one = film / FOLDER, catalog()[key]
    if home.resolve() != home:
        raise ValueError("Symlinks are not allowed inside a film")
    home.mkdir(parents=True, exist_ok=True)
    place = home / key
    if not (place / "character.blend").is_file():
        # Everything arrives beside its place and moves there when complete, so an interruption leaves nothing half done.
        with tempfile.TemporaryDirectory(dir=home, prefix=".adding-", ignore_cleanup_errors=True) as temp:
            fresh, packed = Path(temp) / "new", Path(temp) / "file"
            fresh.mkdir()
            _download(SITE+one["file"], one["size"], one["sha256"], packed)
            if "inside" in one:
                _unpack(packed, one["inside"], fresh)
            else:
                packed.replace(fresh / "character.blend")
            if not (fresh / "character.blend").is_file():
                raise ValueError("The archive does not hold the character")
            fresh.replace(place)
    note = dict(_summary(key), use=f"studio_cast.actor(scene, {key!r})", license=LICENSE, credit=credit(key), sha256=one["sha256"])
    (home / f"{key}.json").write_text(json.dumps(note, indent=1, ensure_ascii=False), encoding="utf-8")
    credits(film)
    answer = dict(note, tell="This character is free if its artists are named. The line is saved in CREDITS.txt. Give it to the user together with the film.")
    if picture:
        try:
            answer["picture"] = str(draw(film, key))
        except (ValueError, OSError, subprocess.TimeoutExpired) as error:
            answer["no_picture"] = f"{one['title']} is saved, but the picture failed. {error}"
    return answer


def draw(film, key):
    """The whole body and the main expressions, with their names."""
    out = Path(film).resolve() / FOLDER / f"{key}.jpg"
    if out.is_file():
        return out
    run = subprocess.run([os.getenv("BLENDER_BIN", "blender"), "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1", "-P",
                          str(Path(__file__).with_name("studio_cast_rig.py")), "--", str(Path(film).resolve()), key, str(out)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    if run.returncode or not out.is_file():
        lines = [line for line in (run.stdout+run.stderr).splitlines() if "Error" in line and "EGL" not in line and "script failed" not in line]    # Harmless without a screen.
        why = "The system stopped it, most likely because memory ran out. Close other programs or renders and try again" if run.returncode in (-9, 137) else lines[-1] if lines else ""
        raise ValueError(f"Blender could not draw {key}. {why}")
    return out


def saved(film):
    """The characters kept in a film."""
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((Path(film) / FOLDER).glob("[!.]*.json"))]


def credits(film):
    """The names that have to appear wherever the film is shown, also saved in CREDITS.txt."""
    lines = [note["credit"] for note in saved(film)]
    if lines:
        (Path(film) / "CREDITS.txt").write_text("Characters\n\n"+"\n".join(lines)+"\n", encoding="utf-8")
    return lines


def paths(film):
    """Every file of the saved characters, relative to the film, for packaging."""
    home = Path(film) / FOLDER
    return [p.relative_to(film).as_posix() for p in sorted(home.rglob("*")) if p.is_file() and p.suffix != ".jpg" or p.is_file() and p.parent != home
            if not any(part.startswith(".") for part in p.relative_to(home).parts)]


def actor(scene, key, name=None, height=None, film=None):
    """Bring in a saved character, standing at the center and facing -Y. See references/studio-cast.md.

    height      meters, to make it larger or smaller than the artists did
    name        for a second one of the same kind, such as actor(scene, "sprite", name="Moss")"""
    from studio_cast_rig import Player
    file = Path(film or Path.cwd()) / FOLDER / key / "character.blend"
    if key not in catalog() or not file.is_file():
        raise FileNotFoundError(f"{key} is not in this film yet. Run: studio_cast.py add FILM {key}")
    return Player(scene, name or catalog()[key]["title"], file, catalog()[key], height)


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = cli.add_subparsers(dest="action", required=True)
    find = sub.add_parser("search", help="list the characters, those that fit the words first")
    find.add_argument("query", nargs="?", default="")
    new = sub.add_parser("add", help="save a character in a film")
    new.add_argument("film", type=Path)
    new.add_argument("id")
    new.add_argument("--no-picture", action="store_true")
    args = cli.parse_args()
    try:
        answer = search(args.query) if args.action == "search" else add(args.film, args.id, not args.no_picture)
    except (ValueError, FileNotFoundError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(answer, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
