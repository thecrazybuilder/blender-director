"""Render a few frames of a film as one picture, before spending time on a whole draft.

    trial.py FILM                               first, middle and last frame of every shot
    trial.py FILM --ids s040 --at 12,30,41      chosen frames of one shot, counted as in the shot
    trial.py FILM --ids s040 --beside CLIP      the same moments of a reference clip above each row
    trial.py FILM --ids s040 --final            with the light, samples and motion blur of the final film

Also tells how long the film would take to render on this computer, and what a viewer may notice first: see faults.py.
"""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
SLOW = 4                                         # Seconds for a frame, from where it is worth timing the other renderer.
MOST = 48                                        # Pictures on a sheet


def _inside(cfg):
    """Runs in Blender, with the scene open."""
    import bpy
    import fabric
    import faults
    import looks
    import preview
    scene, times = bpy.context.scene, []
    r = scene.render
    ratio = r.resolution_y/r.resolution_x
    size = cfg["width"], 2*round(cfg["width"]*ratio/2)
    if cfg["engine"]:
        looks.engine(scene, cfg["engine"])
    if not cfg["final"]:
        preview.draft(scene)
    r.resolution_percentage, r.resolution_x, r.resolution_y = 100, *size
    r.use_sequencer, r.use_persistent_data = False, True
    r.image_settings.media_type, r.image_settings.file_format, r.image_settings.color_mode = "IMAGE", "PNG", "RGB"

    ready = scene.frame_start-1
    cloth_time, cloth_frames = 0., 0

    def draw(frame, name):
        nonlocal ready, cloth_time, cloth_frames
        before = time.time()
        ready, worked = fabric.ready(scene, cfg["frames"], frame, ready)
        cloth_time += time.time()-before
        cloth_frames += worked
        scene.frame_set(frame)
        r.filepath = str(Path(cfg["out"])/name)
        before = time.time()
        bpy.ops.render.render(write_still=True)
        return time.time()-before
    for k, frame in enumerate(cfg["frames"]):
        times.append(draw(frame, f"{k:03d}.png"))
    fabric.rest(scene)                           # The checks jump between frames, and cloth cannot.
    seen = faults.inspect(scene, cfg["frames"], [str(Path(cfg["out"])/f"{k:03d}.png") for k in range(len(times))], cfg["style"])
    # The first frame also pays for loading the scene.
    cloth_seconds = cloth_time/cloth_frames if cloth_frames else 0
    result = dict(faults=seen, size=size, engine=r.engine, seconds=min(times[1:] or times)+cloth_seconds, first=times[0])
    if result["seconds"] > SLOW and r.engine == "BLENDER_EEVEE" and not cfg["engine"] and looks.works_in_cycles(scene):
        looks.engine(scene, "cycles")
        if not cfg["final"]:
            preview.draft(scene)
        ready = scene.frame_start-1  # fabric.rest disabled the cloth modifiers for inspection.
        draw(cfg["frames"][0], "other.png")
        result["cycles"] = draw(cfg["frames"][-1], "other.png")+cloth_seconds
    (Path(cfg["out"])/"result.json").write_text(json.dumps(result))


def _fit(picture, width, height, wanted):
    """Center a picture of another shape between black bars, or cut its top and bottom."""
    row, spare = width*3, abs(wanted-height)//2
    if height >= wanted:
        return picture[spare*row:(spare+wanted)*row]
    return bytes(spare*row)+picture+bytes((wanted-height-spare)*row)


def trial(root, ids=None, at=None, each=3, width=480, final=False, beside=None, start=0., engine=None, out=None):
    """Build the chosen shots, render some of their frames and return what was found, with the path of the sheet."""
    import director
    import faults
    import grade
    import media
    import review
    root = director.project(root)
    f = director.validate(director.load(root/"film.json"))
    shots = director.select(f, ids)
    if at and len(shots) > 1:
        raise ValueError("Choose one shot with ids when you give frame numbers")
    if width % 2 or not 160 <= width <= 1920 or not 1 <= each <= 12:
        raise ValueError("Use an even width from 160 to 1920 and 1 to 12 frames of each shot")
    rows = []
    for s in shots:
        a, n = s["start"], s["frames"]
        frames = sorted(set(at)) if at else sorted({a+round((n-1)*(k/(each-1) if each > 1 else .5)) for k in range(each)})
        if frames[0] < a or frames[-1] > a+n-1:
            raise ValueError(f"Shot {s['id']} runs from frame {a} to {a+n-1}")
        rows.append((s, frames))
    pictures = sum(len(frames) for _, frames in rows)*(2 if beside else 1)
    if pictures > MOST:
        raise ValueError(f"That makes {pictures} pictures and a sheet holds {MOST}. Choose fewer shots with ids, or fewer frames")
    out = Path(out or root/"progress"/"trial.jpg")
    out.unlink(missing_ok=True)                  # After a failure an old picture would look like the new one.
    director.build(root, f, shots)
    longest = max(len(frames) for _, frames in rows)
    columns = longest if longest < 5 else 3 if longest in (5, 6, 9) else 4      # A long row of small pictures shows nothing.
    flaws, height, cells, labels, found, total = [], None, [], [], [], 0
    with tempfile.TemporaryDirectory(dir=root) as temp:
        for s, frames in rows:
            here = Path(temp)/s["id"]
            here.mkdir()
            cfg = here/"job.json"
            cfg.write_text(json.dumps(dict(frames=frames, width=width, final=final, engine=engine, style=s["style"], out=str(here))))
            job = subprocess.run([director.require_blender(), "-b", "--factory-startup", "--disable-autoexec", str(director.source(root, s)),
                                  "--python-exit-code", "1", "-P", __file__, "--", str(cfg)], capture_output=True, text=True)
            if job.returncode or not (here/"result.json").is_file():
                raise RuntimeError(f"Blender could not render {s['id']}:\n"+"\n".join((job.stdout+job.stderr).strip().splitlines()[-15:]))
            result = json.loads((here/"result.json").read_text())
            wide, high = result["size"]
            if height not in (None, high):
                raise ValueError("The shots have different picture shapes. Choose one shot at a time")
            height = high
            colors = grade.filters(grade.of(f, s))
            strip = [subprocess.check_output([*media.command(), "-i", str(here/f"{k:03d}.png"), *(["-vf", colors] if colors else []), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
                     for k in range(len(frames))]
            shown = None
            if beside:
                movie, _, fps, aspect, _ = review.probe(beside)
                own = 2*round(wide/aspect/2)
                moments = [round((start+(s["offset"]+frame-s["start"])/f["fps"])*fps) for frame in frames]
                shown = review.tiles(movie, moments, fps, wide, own)
                shown = [_fit(shown[m], wide, own, high) for m in moments]
            for k in range(0, len(frames), columns):
                part = frames[k:k+columns]
                blank = columns-len(part)
                for sign, pictures in (("R", shown), ("D", strip)) if beside else (("D", strip),):
                    cells += pictures[k:k+columns]+[None]*blank
                    labels += [f"{sign}{frame}" for frame in part]+["0"]*blank
            row = dict(shot=s["id"], frames=frames, engine=result["engine"].split("_")[-1].lower(), seconds_per_frame=round(result["seconds"], 1))
            if "cycles" in result:
                row["seconds_per_frame_in_cycles"] = round(result["cycles"], 1)
            found.append(row)
            flaws += faults.gather(s["id"], [tuple(flaw) for flaw in result["faults"]])
            total += result["first"]+result["seconds"]*(s["frames"]-1)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(review.compose(cells, labels, width, height, columns))
    answer = dict(sheet=str(out), width=width, quality="final" if final else "draft", shots=found,
                  minutes_for_these_shots=max(.1, round(total/60, 1)))
    # More pixels take longer in proportion. The other shots count like the average of these.
    wanted = f["width"] if final else 640
    everything = total/sum(s["frames"] for s, _ in rows)*sum(s["frames"] for s in f["shots"])
    answer["whole_film"] = f"about {max(1, round(everything*max(1, wanted/width)**2/60))} minutes to render the {'final' if final else 'draft'} at {wanted} pixels wide"
    if flaws:
        answer["faults"] = flaws
    slow = [row for row in found if row.get("seconds_per_frame_in_cycles", 1e9) < .6*row["seconds_per_frame"]]
    if slow:
        answer["advice"] = (f"Cycles draws {slow[0]['shot']} in {slow[0]['seconds_per_frame_in_cycles']} s instead of {slow[0]['seconds_per_frame']} s. "
                            'Set "engine": "cycles" in film.json and look at the picture again.')
    return answer


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("film")
    ap.add_argument("--ids", help="shots, separated by commas")
    ap.add_argument("--at", type=lambda text: [int(x) for x in text.split(",")], help="frames of one shot, separated by commas")
    ap.add_argument("--each", type=int, default=3, help="frames of each shot (default 3)")
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--final", action="store_true", help="final quality, for the light and the real render time")
    ap.add_argument("--beside", help="reference clip with the same timing")
    ap.add_argument("--start", type=float, default=0., help="where the film begins in the clip, in seconds")
    ap.add_argument("--engine", choices=("eevee", "cycles"), help="try a renderer without changing the film")
    ap.add_argument("--out", help="JPEG to write (default progress/trial.jpg in the film)")
    a = vars(ap.parse_args())
    try:
        print(json.dumps(trial(a.pop("film"), **a), indent=1))
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as e:
        sys.exit(str(e))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        _inside(json.loads(Path(sys.argv[sys.argv.index("--")+1]).read_text()))
    else:
        main()
