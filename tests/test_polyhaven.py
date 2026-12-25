"""Poly Haven search and downloads against a stand-in service. No network or Blender needed."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import director
import job
import polyhaven

DL = "https://dl.polyhaven.org/file/"
DATA = {name: name.encode() * 50 for name in ("chair.blend", "chair_diff.jpg", "wall_diff.jpg", "wall_nor.jpg", "sky.hdr")}


def record(name, **extra):
    return dict(url=DL + name, size=len(DATA[name]), md5=hashlib.md5(DATA[name]).hexdigest(), **extra)


INFO = {
    "chair": dict(type=2, name="Old Chair", tags=["seat"], categories=["furniture"], dimensions=[500, 600, 900],
                  authors={"Ann": "All"}, polycount=900, download_count=5, description="A worn wooden chair"),
    "wooden_chair": dict(type=2, name="Wooden Chair", tags=[], categories=[], authors={}, download_count=1),
    "wall": dict(type=1, name="Brick Wall", tags=["brick"], categories=["wall"], dimensions=[2000, 2000], authors={}),
    "forest": dict(type=0, name="Forest", tags=["trees"], categories=["outdoor"], authors={}),
}
FILES = {
    "chair": {"blend": {"1k": {"blend": record("chair.blend", include={"textures/chair_diff.jpg": record("chair_diff.jpg")})}}},
    "wall": {"Diffuse": {"1k": {"jpg": record("wall_diff.jpg")}}, "nor_gl": {"1k": {"jpg": record("wall_nor.jpg")}}},
    "forest": {"hdri": {"1k": {"hdr": record("sky.hdr")}}},
}


class Answer(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class PolyHaven(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.film = Path(tmp.name).resolve() / "film"
        self.film.mkdir()
        self.asked = []
        self.data = dict(DATA)
        self.files = json.loads(json.dumps(FILES))
        polyhaven._catalog.clear()
        patch = mock.patch("urllib.request.urlopen", self.serve)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, request, timeout):
        url = request.full_url
        self.asked.append(url)
        self.assertEqual(request.get_header("User-agent"), polyhaven.AGENT)
        name = url.rsplit("/", 1)[-1]
        if url.startswith(DL):
            return Answer(self.data[name], url)
        if "assets?type=" in url:
            kind = dict(hdris=0, textures=1, models=2)[url.split("=")[1]]
            body = {k: v for k, v in INFO.items() if v["type"] == kind}
        else:
            body = (INFO if "/info/" in url else self.files)[name]
        return Answer(json.dumps(body).encode(), url)

    def test_search_puts_the_best_match_first(self):
        found = polyhaven.search("wooden chairs")
        self.assertEqual([a["id"] for a in found["assets"]], ["wooden_chair", "chair"])
        self.assertEqual(found["assets"][1]["size_m"], [.5, .6, .9])
        self.assertIn("Powered by Poly Haven", found["credit"])
        polyhaven.search("chair")
        self.assertEqual(len(self.asked), 1)  # The list is kept, not requested for every search.
        for bad in ("", "?!"):
            with self.assertRaises(ValueError):
                polyhaven.search(bad)

    def test_add_saves_a_checked_copy_once(self):
        first = polyhaven.add(self.film, "chair")
        place = self.film / "assets/polyhaven/chair"
        self.assertEqual((place / "model.blend").read_bytes(), DATA["chair.blend"])
        self.assertEqual((place / "textures/chair_diff.jpg").read_bytes(), DATA["chair_diff.jpg"])
        self.assertTrue(first["added"])
        self.assertEqual((first["license"], first["authors"]), ("CC0", ["Ann"]))
        self.assertIn("polyhaven.model(scene, 'chair'", first["use"])
        asked = len(self.asked)
        self.assertFalse(polyhaven.add(self.film, "chair")["added"])
        self.assertEqual(len(self.asked), asked)
        self.assertIn("cover(", polyhaven.add(self.film, "wall")["use"])
        self.assertIn("sky=", polyhaven.add(self.film, "forest")["use"])
        self.assertEqual([p.name for p in (self.film / "assets/polyhaven").iterdir() if p.name.startswith(".")], [])

    def test_bad_downloads_leave_nothing_behind(self):
        self.data["chair_diff.jpg"] = b"damaged"
        with self.assertRaisesRegex(ValueError, "damaged"):
            polyhaven.add(self.film, "chair")
        self.assertEqual(list((self.film / "assets/polyhaven").iterdir()), [])
        for change in ({"../../escape.jpg": record("chair_diff.jpg")}, {"textures/run.py": record("chair_diff.jpg")}):
            self.files["chair"]["blend"]["1k"]["blend"]["include"] = change
            with self.assertRaisesRegex(ValueError, "Unexpected file name"):
                polyhaven.add(self.film, "chair")
        self.files["forest"]["hdri"]["1k"]["hdr"]["url"] = "https://example.com/sky.hdr"
        with self.assertRaisesRegex(ValueError, "unexpected download address"):
            polyhaven.add(self.film, "forest")
        for wrong in ("../chair", "a/b", ""):
            with self.assertRaises(ValueError):
                polyhaven.add(self.film, wrong)
        with self.assertRaisesRegex(ValueError, "no 4k version"):
            polyhaven.add(self.film, "wall", "4k")

    def test_a_failed_upgrade_keeps_the_old_copy(self):
        polyhaven.add(self.film, "forest")
        self.files["forest"]["hdri"]["2k"] = {"hdr": {**record("sky.hdr"), "md5": "0" * 32}}
        with self.assertRaises(ValueError):
            polyhaven.add(self.film, "forest", "2k")
        self.assertEqual(polyhaven.saved(self.film)[0]["resolution"], "1k")

    def test_only_shots_that_use_an_asset_are_rebuilt(self):
        film = dict(title="T", fps=24, width=640, height=360, style="realistic", assets=[],
                    shots=[dict(id="a", frames=2, script="a.py"), dict(id="b", frames=2, script="b.py")])
        (self.film / "film.json").write_text(json.dumps(film))
        (self.film / "a.py").write_text("import polyhaven\ndef build(s, shot, f): polyhaven.model(s, 'chair')\n")
        (self.film / "b.py").write_text("def build(s, shot, f): pass\n")
        f = director.validate(film)
        before = [director.recipe(self.film, f, s) for s in f["shots"]]
        polyhaven.add(self.film, "chair")
        after = [director.recipe(self.film, f, s) for s in f["shots"]]
        self.assertNotEqual(before[0], after[0])
        self.assertEqual(before[1], after[1])
        # The project archive carries the assets and their license details.
        self.assertLessEqual({"assets/polyhaven/chair/asset.json", "assets/polyhaven/chair/model.blend",
                              "assets/polyhaven/chair/textures/chair_diff.jpg"}, set(job.collect(self.film, f)))


if __name__ == "__main__":
    unittest.main()
