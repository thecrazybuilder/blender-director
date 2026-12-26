from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import director  # noqa: E402
import grade  # noqa: E402
import media  # noqa: E402


def movie(path, picture, frames=12):
    subprocess.run(media.command("-f", "lavfi", "-i", f"{picture}:s=128x72:r=12:d={frames/12}", "-frames:v", frames, "-pix_fmt", "yuv420p", "-c:v", "libx264",
                                 "-crf", 15, "-preset", "veryfast", path), check=True)


def middle(path, start=0, seconds=1):
    levels, colorful = grade._levels(path, start, seconds)
    return [side[4] for side in levels], colorful


class GradeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()

    def test_rejects_unusable_grades(self):
        for bad in ({"brightnes": .1}, {"contrast": 3}, {"warmth": "a"}, {"curves": {"red": [[0, 0]]}}, {"curves": {"red": [[0, .5], [1, .2]]}},
                    {"curves": {"cyan": [[0, 0], [1, 1]]}}):
            with self.assertRaises(ValueError):
                grade.check(bad)
        self.assertEqual(grade.filters({}), "")
        self.assertEqual(grade.of({"grade": {"warmth": .1}}, {"grade": {"contrast": .2}}), {"warmth": .1, "contrast": .2})

    def test_curves_rise_and_stay_in_range(self):
        at = grade._curve([[0, 0], [.1, .3], [.2, .31], [1, 1]])
        values = [at(k/200) for k in range(201)]
        self.assertTrue(all(a <= b+1e-9 for a, b in zip(values, values[1:])))
        self.assertAlmostEqual(at(.1), .3)
        curves = grade.fit([[.0]*9, [.9]*9, [.01, .05, .1, .2, .3, .4, .5, .6, .7]], [[.01, .05, .1, .2, .3, .4, .5, .6, .7]]*3)
        grade.check({"curves": curves})
        self.assertLessEqual(max(abs(a-b) for a, b in curves["blue"][1:-1]), .001)

    def test_a_shot_fades_in_and_out(self):
        movie(self.root/"a.mp4", "color=c=white")
        shot = dict(id="a", frames=12, fade=[.5, .25])
        subprocess.run(media.command("-y", "-i", self.root/"a.mp4", "-vf", director.fades(shot, 12), self.root/"b.mp4"), check=True)
        light = [sum(middle(self.root/"b.mp4", k/12, .08)[0])/3 for k in range(12)]
        self.assertTrue(light[0] < .1 < light[3] < .9 < light[7] and light[11] < .5, light)
        self.assertEqual(director.fades(dict(id="a", frames=12), 12), "")
        for wrong in ([1], [.8, .8], [-1, 0], 2, ["1", 0]):
            with self.assertRaises(ValueError):
                director.fades(dict(id="a", frames=12, fade=wrong), 12)

    def test_words_do_what_they_say(self):
        movie(self.root/"a.mp4", "gradients=c0=0x302820:c1=0xb0a090:x0=0:y0=0:x1=128:y1=0:nb_colors=2:seed=1:speed=0.00001")
        before, colorful = middle(self.root/"a.mp4")

        def graded(**settings):
            subprocess.run(media.command("-y", "-i", self.root/"a.mp4", "-vf", grade.filters(settings)+",format=yuv420p", "-crf", 12, self.root/"b.mp4"), check=True)
            return middle(self.root/"b.mp4")
        self.assertGreater(sum(graded(brightness=.3)[0]), sum(before)+.1)
        warm = graded(warmth=.3)[0]
        self.assertGreater(warm[0]-warm[2], before[0]-before[2]+.05)
        self.assertLess(graded(saturation=.2)[1], .5*colorful)
        same = graded(contrast=.0001)[0]
        self.assertLess(max(abs(a-b) for a, b in zip(same, before)), .02)

    def test_matches_a_clip_and_joins_without_rendering(self):
        """Two shots of the wrong color end up close to the clip, in one movie, and keep their finished renders."""
        movie(self.root/"one.mp4", "gradients=c0=0x101820:c1=0x405060:x0=0:y0=0:x1=128:y1=0:nb_colors=2:seed=1:speed=0.00001")
        movie(self.root/"two.mp4", "gradients=c0=0x4c4030:c1=0xd8b8a0:x0=0:y0=0:x1=128:y1=0:nb_colors=2:seed=1:speed=0.00001")
        (self.root/"list.txt").write_text("file 'one.mp4'\nfile 'two.mp4'\n")
        subprocess.run(media.command("-f", "concat", "-i", self.root/"list.txt", "-c", "copy", self.root/"clip.mp4"), check=True)
        film = director.newfilm(2, 1, 12, "128x72", "custom", "Two")
        film["shots"][0]["blend"], film["shots"][1]["blend"] = "one.blend", "two.blend"
        for name in ("one", "two"):
            (self.root/f"{name}.blend").write_bytes(name.encode())
        director.save(self.root/"film.json", film)
        with mock.patch.object(director, "renderer_stamp", lambda: "x"):
            for s, picture in zip(director.timeline(film), ("0x181818:c1=0x707070", "0x404040:c1=0xc0c0c0")):
                d = director.cache(self.root, film, s, False, 640)
                d.mkdir(parents=True)
                movie(d/"movie.mp4", f"gradients=c0={picture}:x0=0:y0=0:x1=128:y1=0:nb_colors=2:seed=1:speed=0.00001")
                director.save(d/"verified.json", {"movie.mp4": director.digest(d/"movie.mp4"), "renderer": "x"})
            places = [director.cache(self.root, film, s, False, 640) for s in director.timeline(film)]
            answer = grade.match(self.root, self.root/"clip.mp4", strength=1)
            self.assertEqual([r["shot"] for r in answer["shots"]], ["s0001", "s0002"])
            film = director.validate(json.loads((self.root/"film.json").read_text()))
            self.assertEqual(places, [director.cache(self.root, film, s, False, 640) for s in director.timeline(film)], "A grade must not ask for a new render")
            director.assemble(self.root, film, False, 640, self.root/"out.mp4")
        for start in (0, 1):
            (want, _), (got, _), (raw, _) = (middle(p, a, 1) for p, a in ((self.root/"clip.mp4", start), (self.root/"out.mp4", start), (places[start]/"movie.mp4", 0)))
            self.assertLess(max(abs(a-b) for a, b in zip(want, got)), .06, (want, got, raw))
            self.assertGreater(max(abs(a-b) for a, b in zip(want, raw)), .06)
        grade.clear(self.root)
        self.assertNotIn("grade", (self.root/"film.json").read_text())


if __name__ == "__main__":
    unittest.main()
