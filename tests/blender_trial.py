"""Render a few frames of a small film in Blender and look at the sheet. Takes about a minute without a graphics card."""
import json
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import media  # noqa: E402
import trial  # noqa: E402
import subprocess  # noqa: E402

STAGE = """
import bpy, looks

def build(scene, shot, film):
    bpy.ops.mesh.primitive_plane_add(size=20)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, .5))
    box = bpy.context.object
    red = bpy.data.materials.new('Red')
    red.diffuse_color = (.8, .05, .03, 1)
    red.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = red.diffuse_color
    box.data.materials.append(red)
    for f, x in ((scene.frame_start, -1.5), (scene.frame_end, 1.5)):
        box.location.x = x
        box.keyframe_insert('location', frame=f)
    looks.camera(scene, target=(0, 0, .5), lens=40, height=3)
    looks.apply(scene, shot['style'], target=(0, 0, .5))
"""


def red_at(sheet, columns):
    """Where the red box is in every picture of a sheet, from 0 at the left to 1 at the right."""
    raw = subprocess.check_output([*media.command(), "-i", str(sheet), "-vf", f"scale={240*columns}:80", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
    out = []
    for k in range(columns):
        found = [x for y in range(20, 60, 3) for x in range(6, 234, 2)
                 for r, g, b in [raw[3*(y*240*columns+k*240+x):][:3]] if r > 90 and r > 1.7*g and r > 1.7*b]
        out.append(sum(found)/len(found)/240 if found else None)
    return out


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    film = dict(version=1, title="Box", fps=24, width=640, height=360, style="cinematic", engine="cycles",
                shots=[dict(id="a", frames=24, action="slides"), dict(id="b", frames=12, action="slides fast")])
    (root/"film.json").write_text(json.dumps(film))
    (root/"stage.py").write_text(STAGE)
    answer = trial.trial(root, ids="a", at=[1, 12, 24], width=240)
    print(json.dumps(answer))
    shot, = answer["shots"]
    assert shot["frames"] == [1, 12, 24] and shot["engine"] == "cycles" and answer["minutes_for_these_shots"] > 0 and "minutes" in answer["whole_film"], answer
    places = red_at(answer["sheet"], 3)
    print("box at", places)
    assert None not in places and places[0]+.1 < places[1] < places[2]-.1, places
    assert "faults" not in answer, answer
    # Many frames come in rows of four.
    many = trial.trial(root, ids="a", at=[1, 4, 8, 12, 16, 20, 23, 24], width=160)
    probe = subprocess.check_output([*media.command(), "-i", many["sheet"], "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"])
    assert len(probe) < 4*170*2*140, len(probe)
    assert None not in red_at(many["sheet"], 4), "Every place in the first row is filled"
    (root/"stage.py").write_text(STAGE.replace("(.8, .05, .03, 1)", "(1, 1, 1, 1)").replace("height=3)", "height=3)\n    scene.camera.data.clip_end = 1"))
    fault, = trial.trial(root, ids="b", at=[1, 12], width=240)["faults"]
    assert fault["shot"] == "b" and fault["frames"] == [1, 12] and "flat" in fault["fault"], fault
    for wrong, words in ((dict(at=[1]), "Choose one shot"), (dict(ids="a", at=[25]), "runs from frame 1 to 24"), (dict(width=333), "even width"), (dict(ids="x"), "Unknown shot")):
        try:
            trial.trial(root, **wrong)
        except ValueError as error:
            assert words in str(error), error
        else:
            raise AssertionError(f"{wrong} should be refused")
print("Passed quick frames")
