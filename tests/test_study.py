import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import director  # noqa: E402
import media  # noqa: E402
import study  # noqa: E402

FPS = 24


def film(path, *parts, joins=()):
    """Join FFmpeg sources of (source, filters, frames) into one film. Joins maps a part to the frames it is blended into."""
    inputs, chains, last, at = [], [], None, 0
    joins = dict(joins)
    for k, (source, filters, frames) in enumerate(parts):
        inputs += ["-f", "lavfi", "-i", source]
        chains.append(f"[{k}]{filters+',' if filters else ''}fps={FPS},trim=end_frame={frames},settb=1/{FPS},setpts=N,format=yuv420p,setsar=1[p{k}]")
        if last is None:
            last, at = f"p{k}", frames
        elif k in joins:
            at -= joins[k]
            chains.append(f"[{last}][p{k}]xfade=transition=fade:duration={joins[k]/FPS}:offset={at/FPS}[j{k}]")
            last, at = f"j{k}", at+frames
        else:
            chains.append(f"[{last}][p{k}]concat=n=2:v=1,settb=1/{FPS},setpts=N[j{k}]")
            last, at = f"j{k}", at+frames
    subprocess.run([*media.command("-y"), *inputs, "-filter_complex", ";".join(chains), "-map", f"[{last}]", "-r", str(FPS), "-c:v", "libx264",
                    "-crf", "16", "-preset", "veryfast", str(path)], check=True)
    return path


# A busy still picture. The seed changes it.
def still(seed, size="640x360"):
    return (f"color=gray:s=40x24:r={FPS},noise=alls=90:all_seed={seed}:allf=p,trim=end_frame=1,loop=-1:1,scale={size.replace('x', ':')}:flags=bicubic,"
            "format=yuv420p")


class StudyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)

    def starts(self, path):
        return [(r["first"], r["begins"]) for r in study.clip(path, self.home/"out")["shots"]]

    def test_cuts_in_light_and_dark(self):
        dark = "eq=brightness=-0.42:contrast=0.25"
        path = film(self.home/"a.mp4", (still(1), "", 30), (still(2), dark, 24), (still(3), dark, 24), (still(4), "", 30))
        self.assertEqual(self.starts(path), [(1, "start"), (31, "cut"), (55, "cut"), (79, "cut")])

    def test_corrected_cuts_and_bright_sheets(self):
        dark = "eq=brightness=-0.42:contrast=0.25"
        path = film(self.home/"a.mp4", (still(1), dark, 30), (still(2), dark, 24))
        found = study.clip(path, self.home/"out", add=[11, 42], drop=[32])
        self.assertEqual([(r["first"], r["last"]) for r in found["shots"]], [(1, 10), (11, 41), (42, 54)])
        self.assertEqual([s["frames"] for s in json.loads((self.home/"out"/"plan.json").read_text())["shots"]], [10, 31, 13])
        self.assertIn("brighter than it is", found["note"])
        own, sheet = (subprocess.check_output([*media.command(), "-i", str(p), "-frames:v", "1", "-vf", f"{crop}scale=1:1,format=gray", "-f", "rawvideo", "pipe:1"])[0]
                      for p, crop in ((path, ""), (found["sheets"][0], "crop=300:170:4:4,")))
        self.assertGreater(sheet, 1.4*own)
        with self.assertRaisesRegex(ValueError, "No shot begins near frame 20. They begin at 1, 31"):
            study.clip(path, self.home/"out", drop=[20])
        with self.assertRaisesRegex(ValueError, "has 54 frames"):
            study.compare(path, path, self.home/"out", add=[55])

    def test_black_pause_and_fades(self):
        path = film(self.home/"b.mp4", (still(1), "fade=t=out:st=1:d=0.8:c=black", 48), ("color=black:s=640x360", "", 20),
                    (still(2), "fade=t=in:st=0:d=1", 60))
        rows = study.clip(path, self.home/"out")["shots"]
        self.assertEqual([r["begins"] for r in rows], ["start", "black", "from black"])
        self.assertAlmostEqual(rows[2]["fade_in_seconds"], .8, delta=.25)
        self.assertGreater(rows[0]["fade_out_seconds"], .3)
        plan = json.loads((self.home/"out"/"plan.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(s["frames"] for s in plan["shots"]), 128)
        self.assertTrue(plan["shots"][0]["fade"][1] > .3 and plan["shots"][2]["fade"][0] > .5, plan)
        director.validate(plan)

    def test_dissolve(self):
        path = film(self.home/"c.mp4", (still(1), "", 60), (still(2), "", 60), joins={1: 18}.items())
        found = self.starts(path)
        self.assertEqual([kind for _, kind in found], ["start", "dissolve"])
        self.assertAlmostEqual(found[1][0], 52, delta=5)
        rows = study.clip(path, self.home/"out")["shots"]
        self.assertAlmostEqual(rows[1]["dissolve_seconds"], 18/24, delta=.2)
        plan = director.validate(json.loads((self.home/"out"/"plan.json").read_text(encoding="utf-8")))
        self.assertEqual(director.length(plan), 102)
        self.assertAlmostEqual(plan["shots"][1]["dissolve"], 18/24, delta=.2)

    def test_short_dissolve_with_movement(self):
        pan = "crop=560:315:x='min(n,70)':y=20,scale=640:360"
        path = film(self.home/"c2.mp4", (still(1), pan, 60), (still(2), pan+",hue=h=70:s=2", 60), joins={1: 8}.items())
        found = self.starts(path)
        self.assertEqual([kind for _, kind in found], ["start", "dissolve"])
        self.assertAlmostEqual(found[1][0], 57, delta=4)
        self.assertAlmostEqual(study.clip(path, self.home/"out")["shots"][1]["dissolve_seconds"], 8/24, delta=.17)

    def test_cut_into_a_hurry(self):
        # After the cut every frame differs strongly from the one before, as in a fast chase. Only the colors tell.
        rush = f"color=0x804020:s=40x24:r={FPS},noise=alls=60:allf=t+p,scale=640:360:flags=bicubic,format=yuv420p"
        path = film(self.home/"r.mp4", (still(1), "eq=brightness=0.3", 40), (rush, "", 40))
        self.assertEqual(self.starts(path), [(1, "start"), (41, "cut")])

    def test_something_passing_the_lens_is_no_cut(self):
        cover = "drawbox=enable='between(n,30,32)':color=black:t=fill"
        self.assertEqual(self.starts(film(self.home/"d.mp4", (still(1), cover, 72))), [(1, "start")])

    def test_camera_moves(self):
        wide = still(5, "1280x720")
        path = film(self.home/"e.mp4", (wide, "crop=640:360:x='200+n*3':y=180", 48), (wide, "crop=640:360:300:200", 48),
                    (wide, "zoompan=z='1.2+on*.008':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d=1:s=640x360:fps=24", 48))
        pan, hold, push = (r["camera"] for r in study.clip(path, self.home/"out")["shots"])
        self.assertAlmostEqual(pan["right"], 47*3/640, delta=.05)
        self.assertEqual(hold["note"], "holds still")
        self.assertGreater(push["closer"], .15)
        self.assertLess(abs(push["right"]), .04)

    def test_repeating_stripes_do_not_drift(self):
        def stripes(shift):
            return bytes(200 if (x-shift)%8 < 4 else 40 for x in range(study.W))*study.H
        clip = SimpleNamespace(luma=[stripes(0), stripes(0), stripes(1)])
        self.assertEqual(study._shift(clip, 0, 1), (0, 0, 0))
        self.assertEqual(study._shift(clip, 0, 2), (-1/study.W, 0, 0))

    def test_uniform_frames_share_layout_but_keep_brightness(self):
        white = film(self.home/"white.mp4", ("color=white:s=160x90", "", 24))
        gray = film(self.home/"gray.mp4", ("color=gray:s=160x90", "", 24))
        same = study.compare(white, white, self.home/"same")
        self.assertEqual(same["likeness"], 100)
        self.assertEqual(same["shots"][0]["differences"], [])
        changed = study.compare(white, gray, self.home/"gray")
        notes = " ".join(changed["shots"][0]["differences"])
        self.assertIn("darker", notes)
        self.assertNotIn("different places", notes)

    def test_compare_partial_shot_and_missing_rows(self):
        ref = film(self.home/"ref.mp4", (still(1), "", 48), (still(2), "", 24))
        half = film(self.home/"half.mp4", (still(1), "", 24))
        with mock.patch.object(study, "_sheet", wraps=study._sheet) as sheet:
            found = study.compare(ref, half, self.home/"half")
        first, second = found["shots"]
        self.assertEqual(first["missing_seconds"], 1)
        self.assertIn("ends during", first["differences"][0])
        self.assertEqual(first["likeness"], 50)
        self.assertEqual(second["likeness"], 0)
        self.assertEqual(second["missing_seconds"], 1)
        self.assertEqual(found["likeness"], 33)
        self.assertCountEqual(found["fix_first"], [1, 2])
        cells = sheet.call_args.args[0]
        self.assertEqual(len(cells), 16)
        self.assertEqual([c[1] if c else None for c in cells[:8]], [9, 25, 41, None, 9, None, None, None])
        self.assertIsNotNone(cells[8])
        self.assertEqual(cells[12:], [None]*4)

    def test_compare_fragment_before_first_sample(self):
        ref = film(self.home/"whole.mp4", (still(1, "160x90"), "", 240))
        head = film(self.home/"head.mp4", (still(1, "160x90"), "", 24))
        with mock.patch.object(study, "_sheet", wraps=study._sheet) as sheet:
            found = study.compare(ref, head, self.home/"fragment")
        self.assertEqual(found["shots"][0]["missing_seconds"], 9)
        self.assertEqual(found["likeness"], 10)
        self.assertEqual(found["fix_first"], [1])
        cells = sheet.call_args.args[0]
        self.assertEqual([c[1] if c else None for c in cells], [1, 91, 151, 211, 1, None, None, None])

    def test_rate_conversion_keeps_the_next_cut_out_of_a_still_shot(self):
        ref = film(self.home/"cut.mp4", (still(1), "", 24), (still(2), "", 24))
        draft = self.home/"slow.mp4"
        subprocess.run(media.command("-i", ref, "-vf", "fps=12", "-c:v", "libx264", "-crf", 0, draft), check=True)
        found = study.compare(ref, draft, self.home/"converted")
        self.assertEqual(len(found["shots"]), 2)
        for shot in found["shots"]:
            self.assertEqual(shot["missing_seconds"], 0)
            self.assertNotIn("motion", " ".join(shot["differences"]))
            self.assertGreaterEqual(shot["likeness"], 98)

    def test_compare_tolerates_rate_conversion_rounding(self):
        ref = film(self.home/"full.mp4", ("color=white:s=160x90", "", 25))
        draft = self.home/"rounded.mp4"
        subprocess.run(media.command("-f", "lavfi", "-i", "color=white:s=160x90:r=12:d=1", "-c:v", "libx264", draft), check=True)
        found = study.compare(ref, draft, self.home/"rounded")
        self.assertEqual(found["likeness"], 100)
        self.assertEqual(found["shots"][0]["missing_seconds"], 0)

    def test_compare_names_the_difference(self):
        same = film(self.home/"f.mp4", (still(1), "", 36), (still(2), "", 36))
        self.assertGreaterEqual(study.compare(same, same, self.home/"x")["likeness"], 99)
        other = film(self.home/"g.mp4", (still(1), "", 36), (still(2), "eq=brightness=-0.3", 36))
        found = study.compare(same, other, self.home/"y")
        self.assertEqual(found["fix_first"][0], 2)
        self.assertIn("darker", " ".join(found["shots"][1]["differences"]))
        self.assertGreater(found["shots"][0]["likeness"], 97)
        self.assertTrue(Path(found["sheets"][0]).is_file())
        short = film(self.home/"h.mp4", (still(1), "", 30))
        self.assertIn("ends before", " ".join(study.compare(same, short, self.home/"z")["shots"][1]["differences"]))

    def test_refuses_what_it_cannot_study(self):
        path = film(self.home/"i.mp4", (still(1), "", 24))
        for start, seconds in ((-1, None), (5, None), (0, -1)):
            with self.assertRaises(ValueError):
                study.clip(path, self.home/"out", start, seconds)


if __name__ == "__main__":
    unittest.main()
