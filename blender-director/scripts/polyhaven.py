"""Free CC0 models, surface textures and skies from Poly Haven, https://polyhaven.com

    polyhaven.py search "wooden chair" [--kind model|texture|sky]
    polyhaven.py add FILM ASSET_ID [--resolution 1k]

Search and add run outside Blender and use the network. Stage code then loads the saved copies with
model(), cover() and sky(), so rendering works offline. Standard library only. Python 3.11+.
"""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import re
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.polyhaven.com/"
HOSTS = {"api.polyhaven.com", "dl.polyhaven.org"}
AGENT = "BlenderDirector/2.0"  # Poly Haven asks every app to identify itself.
CREDIT = "Powered by Poly Haven, https://polyhaven.com. Assets are CC0, free for any use."
KINDS = {"model": "models", "texture": "textures", "sky": "hdris"}
RESOLUTIONS = ("1k", "2k", "4k")
FOLDER = PurePosixPath("assets/polyhaven")
SUFFIXES = {".blend", ".jpg", ".jpeg", ".png", ".exr", ".hdr"}
LIMIT = 600 * 1024**2
_catalog = {}


# Outside Blender

def _check_address(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        raise ValueError("Poly Haven sent an unexpected download address")


def _open(url):
    _check_address(url)
    answer = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=30)
    try:
        _check_address(answer.geturl())  # Also after a redirect.
    except ValueError:
        answer.close()
        raise
    return answer


def _json(path):
    try:
        with _open(API + path) as answer:
            data = answer.read(32 * 1024**2 + 1)
    except urllib.error.HTTPError as error:
        if error.code in (400, 404):
            raise ValueError("Poly Haven does not have that asset. Use an id from the search results.") from None
        raise ValueError(f"Poly Haven answered with error {error.code}. Try again later.") from None
    except OSError as error:
        raise ValueError(f"Could not reach Poly Haven. Check the internet connection. {error}") from None
    if len(data) > 32 * 1024**2:
        raise ValueError("Poly Haven sent an unexpectedly large answer")
    return json.loads(data)


def _assets(kind):
    if kind not in KINDS:
        raise ValueError(f"Choose a kind from {', '.join(KINDS)}")
    saved = _catalog.get(kind)
    if not saved or time.monotonic() - saved[0] > 3600:
        saved = _catalog[kind] = time.monotonic(), _json("assets?type=" + KINDS[kind])
    return saved[1]


def _metres(row):
    return [round(x / 1000, 2) for x in row.get("dimensions") or []]


def search(query, kind="model", limit=10):
    """Rank assets by how many of the words they match, then by popularity."""
    words = {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", query.lower())}
    if not words:
        raise ValueError("Describe the object, surface or place in a few words")
    rows = []
    for key, row in _assets(kind).items():
        name = f"{key} {row.get('name', '')}".lower()
        labels = " ".join([*row.get("tags", []), *row.get("categories", []), str(row.get("category", ""))]).lower()
        about = str(row.get("description", "")).lower()
        score = sum(4 if w in name else 2 if w in labels else 1 if w in about else 0 for w in words)
        hits = sum(w in name or w in labels or w in about for w in words)
        if hits:
            rows.append((hits, score, row.get("download_count", 0), key, row))
    rows.sort(key=lambda r: r[:3], reverse=True)
    found = []
    for _, _, _, key, row in rows[:limit]:
        item = dict(id=key, name=row.get("name", key), about=str(row.get("description", ""))[:240],
                    page="https://polyhaven.com/a/" + key)
        if kind != "sky" and _metres(row):
            item["size_m"] = _metres(row)
        if kind == "model" and row.get("polycount"):
            item["polygons"] = row["polycount"]
        found.append(item)
    return dict(kind=kind, matches=len(rows), assets=found, credit=CREDIT)


def _files(kind, files, resolution):
    """Choose what to download as {relative path: file record}."""
    def pick(level):
        if resolution not in level:
            raise ValueError(f"This asset has no {resolution} version. Available: {', '.join(sorted(level))}")
        return level[resolution]
    if kind == "sky":
        record = pick(files["hdri"])["hdr"]
        return {"sky.hdr": record}
    if kind == "model":
        record = pick(files["blend"])["blend"]
        return {"model.blend": record, **record.get("include", {})}
    maps = {"color": next((k for k in files if re.match(r"(?i)diff|col", k)), None),
            "roughness": "Rough", "normal": "nor_gl", "metal": "Metal", "height": "Displacement"}
    if not maps["color"]:
        raise ValueError("This surface has no color image. Choose another.")
    chosen = {}
    for role, key in maps.items():
        if key in files:
            formats = pick(files[key])
            suffix = next((x for x in ("jpg", "png") if x in formats), None)
            if suffix:
                chosen[f"{role}.{suffix}"] = formats[suffix]
    return chosen


def _download(record, path):
    digest = hashlib.md5(usedforsecurity=False)
    size = 0
    with _open(record["url"]) as answer, path.open("wb") as out:
        while block := answer.read(1024**2):
            size += len(block)
            if size > LIMIT:
                raise ValueError("The download is too large")
            digest.update(block)
            out.write(block)
    if digest.hexdigest() != record["md5"]:
        raise ValueError(f"{path.name} arrived damaged. Try again.")


def add(film, asset, resolution="1k"):
    """Save one asset in the film with its license details. A second call with the same choice does nothing."""
    film = Path(film).resolve()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", asset):
        raise ValueError("Use an id from the search results")
    if resolution not in RESOLUTIONS:
        raise ValueError(f"Choose a resolution from {', '.join(RESOLUTIONS)}")
    home = film / FOLDER
    if home.resolve() != home:
        raise ValueError("Symlinks are not allowed inside a film")
    place = home / asset
    note = place / "asset.json"
    if note.is_file():
        details = json.loads(note.read_text(encoding="utf-8"))
        if details["resolution"] == resolution and all((place / name).is_file() for name in details["files"]):
            return _summary(details, new=False)
    info = _json("info/" + asset)
    kind = {0: "sky", 1: "texture", 2: "model"}[info["type"]]
    chosen = _files(kind, _json("files/" + asset), resolution)
    for name in chosen:
        rel = PurePosixPath(name)
        if rel.is_absolute() or ".." in rel.parts or "\\" in name or ":" in name or rel.suffix.lower() not in SUFFIXES:
            raise ValueError(f"Unexpected file name from Poly Haven: {name}")
    total = sum(record["size"] for record in chosen.values())
    if total > LIMIT:
        raise ValueError(f"This version is {total / 1e6:.0f} MB. Choose a lower resolution.")
    home.mkdir(parents=True, exist_ok=True)
    details = dict(id=asset, kind=kind, name=info["name"], resolution=resolution, size_m=_metres(info),
                   authors=sorted(info.get("authors", {})), license="CC0", page="https://polyhaven.com/a/" + asset,
                   megabytes=round(total / 1e6, 1), files={name: record["md5"] for name, record in chosen.items()})
    # Download beside the final folder, then swap, so an interruption never leaves a partial asset.
    with tempfile.TemporaryDirectory(dir=home, prefix=".adding-") as temp:
        fresh = Path(temp) / "asset"
        for name, record in chosen.items():
            target = fresh / name
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                _download(record, target)
            except OSError as error:
                raise ValueError(f"The download stopped. Try again. {error}") from None
        (fresh / "asset.json").write_text(json.dumps(details, indent=2, ensure_ascii=False), encoding="utf-8")
        if place.exists():
            shutil.move(place, Path(temp) / "old")
        shutil.move(fresh, place)
    return _summary(details, new=True)


USE = {"model": "polyhaven.model(scene, {0!r}, location=(0, 0, 0), turn=0)",
       "texture": "polyhaven.cover(floor, {0!r})",
       "sky": "looks.apply(scene, 'realistic', sky=polyhaven.sky({0!r}))"}


def _summary(details, new):
    keep = ("id", "kind", "name", "resolution", "size_m", "authors", "license", "page", "megabytes")
    return dict(added=new, **{k: details[k] for k in keep}, use=USE[details["kind"]].format(details["id"]),
                credit=CREDIT)


def saved(film):
    """Details of each asset kept in a film."""
    notes = sorted((Path(film) / FOLDER).glob("[!.]*/asset.json"))
    return [json.loads(note.read_text(encoding="utf-8")) for note in notes]


def paths(film):
    """Every file of the saved assets, relative to the film, for packaging."""
    return [(FOLDER / row["id"] / name).as_posix() for row in saved(film) for name in ("asset.json", *row["files"])]


# Inside Blender. The stage runner starts in the film folder.

def _place(asset, kind):
    place = Path.cwd() / FOLDER / asset
    note = place / "asset.json"
    if not note.is_file():
        raise FileNotFoundError(f"{asset} is not in this film. Add it first with the add_asset tool or polyhaven.py add.")
    details = json.loads(note.read_text(encoding="utf-8"))
    if details["kind"] != kind:
        raise ValueError(f"{asset} is a {details['kind']}. Use " + USE[details["kind"]].format(asset))
    return place, details


def model(scene, asset, location=(0, 0, 0), turn=0., scale=1., part=None):
    """Place a scanned model at real size. Turn is in degrees. Returns an empty that moves the whole model.
    Some assets hold several variants side by side. Pass part='name' to keep only matching objects."""
    import bpy
    from math import radians
    place, _ = _place(asset, "model")
    originals = [ob for ob in bpy.data.objects if ob.get("poly_haven") == asset]
    if not originals:
        with bpy.data.libraries.load(str(place / "model.blend"), link=False) as (source, wanted):
            wanted.scenes = list(source.scenes)
        # Files can hold unused drafts outside their scene. Keep only what the author left visible in it.
        found = {ob: None for sc in wanted.scenes for ob in sc.view_layers[0].objects}
        originals = [ob for ob in found if ob.type not in ("CAMERA", "LIGHT") and not ob.hide_render
                     and not re.search(r"(?i)lod[1-9]", ob.name)]
        for ob in originals:
            ob["poly_haven"], ob["part"] = asset, ob.name
            ob.use_fake_user = True
        for sc in wanted.scenes:
            bpy.data.scenes.remove(sc)
    chosen = [ob for ob in originals if not part or part.lower() in ob["part"].lower()]
    if not chosen:
        raise ValueError(f"{asset} has no part named {part!r}. Parts: {', '.join(sorted(ob['part'] for ob in originals))}")
    holder = bpy.data.objects.new(asset, None)
    scene.collection.objects.link(holder)
    holder.empty_display_size = .1
    copies = {ob: ob.copy() for ob in chosen}
    for ob, copy in copies.items():
        del copy["poly_haven"]
        copy.use_fake_user = False
        scene.collection.objects.link(copy)
        copy.parent = copies.get(ob.parent, holder)
        if ob.parent and ob.parent not in copies:
            copy.matrix_parent_inverse.identity()
    if part:  # Bring a single variant back to the middle of its asset.
        tops = [c for c in copies.values() if c.parent == holder]
        for axis in (0, 1):
            middle = sum(c.location[axis] for c in tops) / len(tops)
            for c in tops:
                c.location[axis] -= middle
    holder.location, holder.rotation_euler.z = location, radians(turn)
    holder.scale = (scale,) * 3
    return holder


def surface(asset):
    """One shared material built from a scanned surface. cover() also gives the object matching coordinates."""
    import bpy
    place, details = _place(asset, "texture")
    name = "Poly Haven • " + asset
    if found := bpy.data.materials.get(name):
        return found
    mat = bpy.data.materials.new(name)
    if not mat.node_tree:
        mat.use_nodes = True
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    shader = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map, uv.location = "Poly Haven", (-900, 0)
    images = {}
    for y, file in enumerate(details["files"]):
        node = nodes.new("ShaderNodeTexImage")
        node.location = (-650, 300 - 280*y)
        node.image = bpy.data.images.load(str(place / file), check_existing=True)
        role = file.partition(".")[0]
        if role != "color":
            node.image.colorspace_settings.name = "Non-Color"
        link(uv.outputs[0], node.inputs[0])
        images[role] = node.outputs[0]
    for role, socket in (("color", "Base Color"), ("roughness", "Roughness"), ("metal", "Metallic")):
        if role in images:
            link(images[role], shader.inputs[socket])
    if "normal" in images:
        normal = nodes.new("ShaderNodeNormalMap")
        normal.uv_map, normal.location = "Poly Haven", (-300, -300)
        link(images["normal"], normal.inputs["Color"])
        link(normal.outputs[0], shader.inputs["Normal"])
    elif "height" in images:
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Distance"].default_value, bump.location = .01, (-300, -300)
        link(images["height"], bump.inputs["Height"])
        link(bump.outputs[0], shader.inputs["Normal"])
    return mat


def cover(ob, asset, turn=0., size=None):
    """Cover a mesh with a scanned surface at real size. Size overrides the width of one repeat in metres."""
    import bpy
    import numpy as np
    from math import cos, radians, sin
    if ob.type != "MESH":
        raise ValueError(f"{ob.name} is not a mesh. Convert it first.")
    _, details = _place(asset, "texture")
    width, height = (size, size) if size else (details["size_m"] or [1, 1])[:2]
    bpy.context.view_layer.update()
    stretch = [abs(s) if abs(s) > 1e-4 else 1 for s in ob.matrix_world.to_scale()]
    mesh = ob.data
    layer = mesh.uv_layers.get("Poly Haven") or mesh.uv_layers.new(name="Poly Haven")
    c, s = cos(radians(turn)), sin(radians(turn))
    points, normals = np.empty(3*len(mesh.vertices), np.float32), np.empty(3*len(mesh.polygons), np.float32)
    corners, sizes = np.empty(len(mesh.loops), np.int32), np.empty(len(mesh.polygons), np.int32)
    mesh.vertices.foreach_get("co", points)
    mesh.polygons.foreach_get("normal", normals)
    mesh.polygons.foreach_get("loop_total", sizes)
    mesh.loops.foreach_get("vertex_index", corners)
    # Project from the side each face points to. Walls keep the texture upright.
    side = np.repeat(np.argmax(np.abs(normals.reshape(-1, 3))/stretch, 1), sizes)
    points = (points.reshape(-1, 3)*stretch)[corners]
    u, v = (np.take_along_axis(points, np.array(axes)[side][:, None], 1)[:, 0] for axes in ((1, 0, 0), (2, 2, 1)))
    layer.uv.foreach_set("vector", np.stack([(u*c-v*s)/width, (u*s+v*c)/height], 1).astype(np.float32).ravel())
    mesh.materials.clear()
    mesh.materials.append(surface(asset))
    return ob


def sky(asset):
    """The path of a saved sky, for looks.apply(scene, 'realistic', sky=...)."""
    return str(_place(asset, "sky")[0] / "sky.hdr")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    find = sub.add_parser("search")
    find.add_argument("query")
    find.add_argument("--kind", choices=list(KINDS), default="model")
    find.add_argument("--limit", type=int, default=10)
    get = sub.add_parser("add")
    get.add_argument("film", type=Path)
    get.add_argument("asset")
    get.add_argument("--resolution", choices=RESOLUTIONS, default="1k")
    a = p.parse_args()
    if a.command == "search":
        answer = search(a.query, a.kind, a.limit)
    else:
        if not (a.film / "film.json").is_file():
            p.error(f"No film.json in {a.film}. Give the folder of the film. For a new film, first run: director.py init {a.film} --seconds 10 --shot 5")
        answer = add(a.film, a.asset, a.resolution)
    print(json.dumps(answer, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        raise SystemExit(str(error))
