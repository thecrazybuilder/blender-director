"""Check the realistic look and Poly Haven assets inside a separate Blender process. No network or rendering."""
import json
import os
import sys
import tempfile
from math import degrees
from pathlib import Path

import bpy
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Only run this in a separate background process")
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import looks
import polyhaven


def fresh(end=1):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, end
    sc.render.fps, sc.render.fps_base = 24, 1
    return sc


def picture(path, kind):
    image = bpy.data.images.new("p", 4, 4)
    image.filepath_raw, image.file_format = str(path), kind
    image.save()


def note(place, kind, files, size=None):
    place.mkdir(parents=True, exist_ok=True)
    (place / "asset.json").write_text(json.dumps(dict(id=place.name, kind=kind, files=files, size_m=size)))


def assets(film):
    """Stand-ins with the same layout as real downloads."""
    home = film / polyhaven.FOLDER
    fresh()
    for name, at in (("Chair", (0, 0, 0)), ("Chair_b", (2, 0, 0)), ("Chair_LOD1", (0, 0, 0)), ("old draft", (0, 0, 0))):
        bpy.ops.mesh.primitive_cube_add(size=1, location=at)
        bpy.context.object.name = name
    draft = bpy.context.object
    draft.use_fake_user = True
    bpy.context.scene.collection.objects.unlink(draft)
    bpy.ops.object.light_add()
    note(home / "chair", "model", {"model.blend": ""})
    bpy.ops.wm.save_as_mainfile(filepath=str(home / "chair" / "model.blend"))
    fresh()
    note(home / "wall", "texture", {"color.png": "", "roughness.png": "", "normal.png": ""}, [2, 1])
    for name in ("color", "roughness", "normal"):
        picture(home / "wall" / f"{name}.png", "PNG")
    note(home / "forest", "sky", {"sky.hdr": ""})
    picture(home / "forest" / "sky.hdr", "HDR")


def scans():
    sc = fresh()
    one = polyhaven.model(sc, "chair", location=(1, 2, 0), turn=90, scale=2)
    parts = sorted(ob["part"] for ob in one.children)
    assert parts == ["Chair", "Chair_b"], parts  # No draft, low-detail copy or light.
    two = polyhaven.model(sc, "chair", part="chair_b")
    bpy.context.view_layer.update()
    b, = two.children
    assert b.matrix_world.translation.length < 1e-5, b.matrix_world.translation
    far = next(ob for ob in one.children if ob["part"] == "Chair_b")
    assert (far.matrix_world.translation - Vector((1, 6, 0))).length < 1e-4, far.matrix_world.translation
    assert b.data == far.data and len(bpy.data.scenes) == 1
    for wrong in (lambda: polyhaven.model(sc, "chair", part="table"), lambda: polyhaven.model(sc, "wall"),
                  lambda: polyhaven.sky("nothing")):
        try:
            wrong()
        except (ValueError, FileNotFoundError):
            continue
        raise AssertionError("Wrong asset accepted")
    # A 6 m wide, 3 m tall wall holds three repeats of a 2 m wide, 1 m tall scan in each direction.
    bpy.ops.mesh.primitive_plane_add(size=1)
    wall = bpy.context.object
    wall.scale = (6, 3, 1)
    polyhaven.cover(wall, "wall")
    uv = [d.vector for d in wall.data.uv_layers["Poly Haven"].uv]
    spans = [max(p[i] for p in uv) - min(p[i] for p in uv) for i in (0, 1)]
    assert abs(spans[0]-3) < 1e-4 and abs(spans[1]-3) < 1e-4, spans
    mat = wall.data.materials[0]
    links = {l.to_socket.name for l in mat.node_tree.links}
    assert {"Base Color", "Roughness", "Normal"} <= links, links


def look():
    sc = fresh()
    e = sc.eevee
    before = (e.use_raytracing, sc.render.use_motion_blur, e.taa_render_samples, sc.compositing_node_group)
    for sky in (None, polyhaven.sky("forest")):
        lights = looks.apply(sc, "realistic", sky=sky, sky_turn=90)
        tree = sc.compositing_node_group
        assert tree and tree.nodes["Group Output"].inputs[0].is_linked and e.use_raytracing and sc.render.use_motion_blur
        assert any(n.type == "TEX_ENVIRONMENT" for n in sc.world.node_tree.nodes) == bool(sky)
        assert len(lights) == 3
    looks.lens(sc, distortion=0, fringe=0, glow=0, vignette=0, noise=0)
    assert len(sc.compositing_node_group.nodes) == 3 and len(bpy.data.node_groups) == 1
    looks.apply(sc, "clay")
    assert (e.use_raytracing, sc.render.use_motion_blur, e.taa_render_samples, sc.compositing_node_group) == before
    looks.restore(sc)
    assert not bpy.data.node_groups
    mine = bpy.data.node_groups.new("Mine", "CompositorNodeTree")
    sc.compositing_node_group = mine
    looks.apply(sc, "realistic")
    looks.apply(sc, "realistic")
    looks.restore(sc)
    assert sc.compositing_node_group == mine and list(bpy.data.node_groups) == [mine]
    for bad in (dict(style="clay", sky="x.hdr"), dict(style="realistic", sky_strength=-1)):
        try:
            looks.apply(sc, **bad)
        except ValueError:
            continue
        raise AssertionError(f"Accepted {bad}")
    box = looks.mist(sc, .02, size=(4, 4, 2))
    looks.apply(sc, "clay")
    assert box.material_slots[0].material.name.startswith("Mist") and tuple(box.dimensions) == (4, 4, 2)


def hand():
    """Shake stays small, keeps the authored move and carries on across a cut."""
    def path(first, last, offset, amount=1):
        sc = fresh(last)
        cam = looks.camera(sc, target=(0, 0, 1))
        looks.shot(cam, first, target=(0, 0, 1), azimuth=0)
        looks.shot(cam, last, target=(0, 0, 1), azimuth=30)
        rows = []
        for shaken in (False, True):
            if shaken:
                looks.handheld(cam, first, last, amount, seed=3, offset=offset)
            for f in range(first, last+1):
                sc.frame_set(f)
                rows.append(cam.matrix_world.copy())
        half = len(rows) // 2
        return [(a.to_quaternion().rotation_difference(b.to_quaternion()), b.translation-a.translation)
                for a, b in zip(rows[:half], rows[half:])]
    whole, late = path(1, 48, 0), path(1, 24, 24)
    assert .05 < max(degrees(q.angle) for q, _ in whole) < 1.2, max(degrees(q.angle) for q, _ in whole)
    assert max(d.length for _, d in whole) < .03
    for (_, a), (_, b) in zip(whole[24:], late):
        assert (a-b).length < 1e-5
    assert max(degrees(q.angle) for q, _ in path(1, 24, 0, 0)) < .05


with tempfile.TemporaryDirectory() as folder:
    film = Path(folder).resolve()
    assets(film)
    here = os.getcwd()
    os.chdir(film)
    try:
        scans()
        look()
        hand()
    finally:
        os.chdir(here)
print("Passed realistic look, scanned asset and handheld camera checks.")
