"""Opt-in check with real Blender. A helper that caches a material works for every shot in one batch."""
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import director as d

CAST = """import bpy
_red = None
def red():
    global _red
    if _red is None: _red = bpy.data.materials.new('red')
    return _red
"""
STAGE = """import bpy, looks
from props import cast
def build(scene, shot, film):
    bpy.ops.mesh.primitive_cube_add()
    bpy.context.object.data.materials.append(cast.red())
    looks.camera(scene)
    looks.apply(scene, shot['style'])
"""

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    film = d.create(root, seconds=1, shot=.25, fps=12, size="64x36", style="clay")
    (root/"props").mkdir()
    (root/"props"/"cast.py").write_text(CAST)
    (root/"stage.py").write_text(STAGE)
    shots = list(d.timeline(film))
    d.build(root, film, shots)
    assert len(shots) == 4 and all(d.built(root, film, s) for s in shots)
print("Built four shots in one batch with a caching helper.")
