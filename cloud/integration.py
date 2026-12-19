"""Opt-in development check. Run in a clean checkout, never on production scenes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "blender-director" / "scripts"))
import director as d
import review
import sound


def check():
    out = ROOT / "test-results"
    out.mkdir(exist_ok=False)
    movie = out / "cobalt.mp4"
    with TemporaryDirectory() as temp:
        project = Path(temp) / "first"
        shutil.copytree(ROOT / "examples" / "spinning-top", project,
                        ignore=shutil.ignore_patterns("cache", "scenes", "*.blend", "__pycache__"))
        plan = d.validate(d.load(project / "film.json"))
        sound.phrase(project / "score.wav", 1, [(.03, 64, .16, .6, -.4), (.53, 71, .16, .6, .4)])
        plan["mix"] = "score.wav"
        d.save(project / "film.json", plan)
        shots = list(d.timeline(plan))
        d.build(project, plan, shots)
        d.render(project, plan, shots[:1], True, 256, True)
        # Move to a second path with different mtimes, as when restoring a checkpoint.
        next_root = Path(temp) / "restored"
        shutil.copytree(project, next_root, copy_function=shutil.copyfile)
        if d.status(next_root, plan, True, 256)["counts"] != {"ready": 1, "to_render": 1}:
            raise RuntimeError("First shot did not survive relocation")
        first = d.cache(next_root, plan, shots[0], True, 256) / "verified.json"
        before = first.stat().st_mtime_ns
        d.build(next_root, plan, shots)
        d.render(next_root, plan, shots, True, 256, True)
        if first.stat().st_mtime_ns != before or d.status(next_root, plan, True, 256)["counts"] != {"ready": 2}:
            raise RuntimeError("Shot reuse failed")
        d.assemble(next_root, plan, True, 256, movie)
        report = review.scan(movie, [1, 7])
        if (report["frames"], report["fps"], report["audio_streams"]) != (12, 12, 1):
            raise RuntimeError("Wrong frame count, frame rate or missing soundtrack")
        tiles = review.tiles(movie, [0, 5, 6, 11], 12, 128, 72)
        for a, b in ((0, 5), (6, 11)):
            if sum(abs(x-y) for x,y in zip(tiles[a],tiles[b])) / len(tiles[a]) < .15:
                raise RuntimeError(f"Motion missing from frames {a+1} to {b+1}")
        if report["totals"]["black_runs"]:
            raise RuntimeError("Unexpected black frame")
        report.update(movie=movie.name, commit=os.environ.get("GITHUB_SHA"), reused_shots=1,
                      blender=subprocess.check_output([d.require_blender(), "--version"], text=True).splitlines()[0])
        (out / "overview.jpg").write_bytes(review.sheet(movie, range(1, 13), width=256, columns=4))
        d.save(out / "review.json", report)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    check()
