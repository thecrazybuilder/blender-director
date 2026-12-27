"""Choosing and saving people against a stand-in server. No network or Blender needed."""
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import director  # noqa: E402
import job  # noqa: E402
import people  # noqa: E402


ARCHIVES = {}                                   # Path on the stand-in server: zip file


class Server(http.server.BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *_):
        pass

    def do_HEAD(self):
        self.answer(body=False)

    def do_GET(self):
        self.answer(body=True)

    def answer(self, body):
        data = ARCHIVES.get(self.path)
        self.seen.append((self.command, self.path, self.headers.get("Range"), self.headers.get("User-Agent")))
        if data is None:
            self.send_error(404)
            return
        first, last, status = 0, len(data)-1, 200
        if self.headers.get("Range") and not self.path.endswith("whole"):
            first, last = (int(n) for n in self.headers["Range"].removeprefix("bytes=").split("-"))
            status = 206
        self.send_response(status)
        self.send_header("Content-Length", str(last-first+1))
        self.end_headers()
        if body:
            self.wfile.write(data[first:last+1])


def pack(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


class PeopleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.check = staticmethod(people._trusted)
        for name, value in (("BODY", base+"/body"), ("PACK", base+"/{0}"), ("_trusted", lambda url: None)):
            stand_in = mock.patch.object(people, name, value)
            stand_in.start()
            cls.addClassCleanup(stand_in.stop)
        ARCHIVES.clear()
        body = {"data/3dobjs/base.obj": "v 0 0 0\n", "data/rigs/standard/weights.default.json": "{}"}
        for sex in (0, .3, 1):
            for age in (1, 8, 20, 40, 90):
                for build in (0, .5, .8, 1):
                    for tall in (.2, .5, .9):
                        for name in people._macros(sex, age, dict(european=.5, asian=.3, african=.2), build, build, tall, .6):
                            body[f"data/targets/{name}.target.gz"] = name
        for race in people.RACES.values():
            for unit in people.UNITS:
                body[f"data/targets/expression/units/{race}/{unit}.target.gz"] = unit
        for group, names in people.catalog()["shapes"].items():
            for name, ends in names.items():
                for amount in ((-1., 1.) if "|" in ends else (1.,)):
                    for path in people._details({name: amount}):
                        body[f"data/targets/{path}.target.gz"] = path
        packs = {"makehuman_system_assets": {f"{p}/part.obj": p for p in people.ALWAYS.values()}}
        for color in people.catalog()["eyes"]:
            packs["makehuman_system_assets"] |= {f"eyes/materials/{color}.mhmat": color, f"eyes/materials/{color}_eye.png": color}
        for _, pack_name, path, _ in people.catalog()["items"].values():
            packs.setdefault(pack_name, {}).update({f"{path}/part.obj": path, f"{path}/part.png": "x"*500, f"{path}/part.thumb": "no", f"{path}/run.py": "no"})
        ARCHIVES["/body"] = pack(body)
        ARCHIVES.update({f"/{name}": pack(files) for name, files in packs.items()})

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.film = Path(temp.name).resolve()/"film"
        self.film.mkdir()
        Server.seen.clear()

    def make(self, name="mira", **more):
        return people.make(self.film, name, preview=False, **more)

    def test_search(self):
        self.assertEqual(people.search("long braids")["parts"][0]["id"], "braid")
        self.assertTrue(all(p["kind"] == "shoes" for p in people.search("", "shoes")["parts"]))
        for words, found in (("brown leather pants", "leather_trousers"), ("vest", "tank_top"), ("mustache", "strand_moustache")):
            self.assertEqual(people.search(words)["parts"][0]["id"], found)
        nose = people.search("nose", "shape")["parts"]
        self.assertIn("nose-hump", [p["id"] for p in nose])
        self.assertIn("-1 is", nose[0]["about"])
        with self.assertRaisesRegex(ValueError, "kind"):
            people.search("x", "cars")

    def test_catalog_is_complete(self):
        for name, (kind, pack_name, path, about) in people.catalog()["items"].items():
            self.assertIn(kind, people.KINDS, name)
            self.assertRegex(name, r"^[a-z0-9_]+$")
            self.assertTrue((name.startswith("strand_") or pack_name and "/" in path) and len(about) > 3, name)

    def test_haircuts(self):
        for name in (*people.CUTS, *people.BEARDS):
            self.assertIn("length", people._cut(name))
        answer = self.make(hair="strand_bob=4a2620", cut={"length": "jaw", "fringe": .05, "mess": .7}, beard="strand_stubble")
        self.assertIn("person", answer)
        details = people.saved(self.film)[0]
        self.assertEqual((details["hair"]["cut"]["length"], details["hair"]["cut"]["mess"], details["hair"]["color"]), ("jaw", .7, "4a2620"))
        self.assertEqual(details["beard"]["color"], "4a2620")
        self.assertEqual([p for p in details["parts"] if p["kind"] in ("hair", "beard")], [])
        self.make(age=80, hair="strand_pixie")
        self.assertEqual(people.saved(self.film)[0]["hair"]["color"], "8f8a86")
        for more, says in ((dict(cut={"length": "knee"}), "one of brow"), (dict(cut={"length": 3}), "meters"), (dict(cut={"lenght": 1}), "has no lenght"),
                           (dict(cut={"mess": 2}), "0 to 1 for mess"), (dict(cut={"comb": "sideways"}), "for comb")):
            with self.assertRaisesRegex(ValueError, says):
                self.make(hair="strand_bob", **more)
        with self.assertRaisesRegex(ValueError, "strand_bob"):
            self.make(hair="messy_bob", cut={"mess": .5})
        with self.assertRaisesRegex(ValueError, "strand_bob"):
            self.make(hair="none", cut={"mess": .5})
        self.assertIn("strand_shoulder", self.make()["added"])
        self.assertNotIn("hair", (self.make(gender="man", hair="none"), people.saved(self.film)[0])[1])
        self.assertEqual(people.search("short messy", "hair")["parts"][0]["id"], "strand_messy_short")

    def test_saves_only_what_the_person_needs(self):
        answer = self.make(age=24, hair="messy_bob", hair_color="#4A2620", wear=["tank_top=8a8578", "slim_trousers", "leather_boots"], shape={"nose-hump": -.5, "eye-scale": .3})
        home = self.film/people.FOLDER
        self.assertEqual(answer["wears"], ["tank_top", "slim_trousers", "leather_boots"])
        self.assertNotIn("added", answer)
        self.assertTrue((home/"parts/leather_boots/part.png").is_file())
        self.assertEqual({p.suffix for p in home.rglob("*") if p.is_file()} - {".obj", ".png", ".gz", ".json", ".mhmat"}, set())
        details = people.saved(self.film)[0]
        self.assertEqual(details["shapes"]["nose/nose-hump-decr"], .5)
        self.assertEqual((details["shapes"]["eyes/l-eye-scale-incr"], details["shapes"]["eyes/r-eye-scale-incr"]), (.3, .3))
        self.assertEqual({p["kind"]: p.get("color") for p in details["parts"]}["hair"], "4a2620")
        self.assertEqual({p["kind"]: p.get("color") for p in details["parts"]}["brows"], "4a2620")
        self.assertIn("CC0", details["credit"])
        # Requests carry no trace of the user, and only read parts of the archives.
        self.assertEqual({agent for *_, agent in Server.seen}, {people.AGENT})
        self.assertTrue(all(r for method, _, r, _ in Server.seen if method == "GET"))
        Server.seen.clear()
        self.make(age=24, hair="messy_bob", wear=["tank_top", "slim_trousers", "leather_boots"])
        self.assertEqual(Server.seen, [])
        if os.name != "nt":
            self.assertTrue((home/"parts/leather_boots/part.png").stat().st_mode & 0o044)

    def test_everybody_is_dressed(self):
        for gender in ("woman", "man"):
            for wear, more in (([], 2), (["fedora", "gloves"], 2), (["plain_tshirt_w"], 1), (["denim_shorts"], 1), (["summer_dress"], 0)):
                kinds = {people.catalog()["items"][k][0] for k in self.make(gender=gender, wear=wear)["wears"]}
                self.assertTrue("full" in kinds or {"top", "bottom"} <= kinds, wear)
                self.assertEqual(len(self.make(gender=gender, wear=wear)["wears"]), len(wear)+more)

    def test_ages_and_mixes(self):
        for age in (1, 3, 8, 14, 25, 60, 90):
            answer = self.make(age=age, gender=.4, looks="asian=1 european=1", build=.8, muscle=.8)
            self.assertTrue(.6 < answer["height_m"] < 1.8)
        shapes = people._macros(0, 25, {"european": 1.}, .5, .5, .5, .5)
        self.assertEqual(shapes, {"macrodetails/caucasian-female-young": 1., "macrodetails/universal-female-young-averagemuscle-averageweight": 1.})
        self.assertGreater(self.make(age=30, height=1.9)["height_m"], 1.89)

    def test_cartoon(self):
        read = lambda: json.loads((self.film/"assets/people/mira.json").read_text())
        self.make()
        self.assertNotIn("cartoon", read())
        self.make(cartoon=1)
        self.assertEqual(read()["cartoon"], 1)

    @mock.patch.object(director, "require_blender", return_value="/Applications/Blender.app/Contents/MacOS/Blender")
    def test_out_of_memory_is_said_plainly(self, binary):
        self.make()
        noise = "EGL Error (0x3009): EGL_BAD_MATCH: Arguments are inconsistent"
        for code, says in ((-9, "memory ran out"), (1, "Error: no such hair")):
            with mock.patch.object(people.subprocess, "run", return_value=mock.Mock(returncode=code, stdout="Error: no such hair\n", stderr=noise)) as run:
                with self.assertRaisesRegex(ValueError, says):
                    people.picture(self.film, "mira")
                self.assertEqual(run.call_args.args[0][0], binary.return_value)

    def test_helpful_refusals(self):
        for more, says in ((dict(hair="long_hair"), "long_"), (dict(wear=["bob"]), "called bob"), (dict(wear=["fedora", "fedora"]), "once"),
                           (dict(age=0), "age"), (dict(looks="martian"), "Mix looks"), (dict(looks="asian=x"), "name=number"), (dict(build=2), "build"), (dict(cartoon=2), "cartoon"),
                           (dict(hair_color="red"), "hex"), (dict(eyes="pink"), "Choose eyes"), (dict(shape={"nose": 1}), "Close: "),
                           (dict(shape={"nose-hump": 3}), "-1 to 1"), (dict(shape={"nose-hump": "big"}), "-1 to 1"), (dict(height=17), "meters")):
            with self.assertRaisesRegex(ValueError, says):
                self.make(**more)
        for name in ("Mira", "../x", "body", ""):
            with self.assertRaisesRegex(ValueError, "Name the person"):
                self.make(name)

    def test_interrupted_or_moved_downloads(self):
        with mock.patch.object(people.time, "sleep"), mock.patch.dict(ARCHIVES, {"/hair01": b"broken"}), self.assertRaisesRegex(ValueError, "Try again"):
            self.make(hair="bun")
        self.assertEqual(people.saved(self.film), [])
        read = zipfile.ZipFile.read

        def dies(archive, info, *more):                 # The connection drops halfway through an item.
            if info.filename.endswith("part.png") and "bun" in info.filename:
                raise OSError("gone")
            return read(archive, info, *more)
        with mock.patch.object(people.time, "sleep"), mock.patch.object(zipfile.ZipFile, "read", dies), self.assertRaisesRegex(ValueError, "Try again"):
            self.make(hair="bun")
        self.assertFalse((self.film/people.FOLDER/"parts/bun").exists())
        with mock.patch.dict(ARCHIVES, {"/hair01": pack({"hair/other/part.obj": "x"})}), self.assertRaisesRegex(ValueError, "Choose another"):
            self.make(hair="bun")
        with mock.patch.object(people, "_trusted", self.check), self.assertRaisesRegex(ValueError, "unexpected download address"):
            self.make("other", hair="afro")
        self.check("https://files2.makehumancommunity.org/x")
        for url in ("http://files2.makehumancommunity.org/x", "https://example.org/x", "file:///etc/passwd"):
            with self.assertRaises(ValueError):
                self.check(url)
        self.make(hair="bun")
        self.assertEqual([p for p in (self.film/people.FOLDER).rglob(".*")], [])

    def test_a_failed_picture_keeps_the_person(self):
        with mock.patch.object(people, "picture", side_effect=ValueError("no graphics")):
            answer = people.make(self.film, "ann", hair="bun")
        self.assertIn("no graphics", answer["no_picture"])
        self.assertEqual(people.saved(self.film)[0]["name"], "ann")

    def test_packaging_and_rebuilds(self):
        film = director.newfilm(2, 1, 24, "640x360", "realistic", "T")
        for k, shot in enumerate(film["shots"]):
            shot["script"] = f"{'ab'[k]}.py"
        director.save(self.film/"film.json", film)
        (self.film/"a.py").write_text("import people\ndef build(s, shot, f): people.person(s, 'mira')\n")
        (self.film/"b.py").write_text("def build(s, shot, f): pass\n")
        before = [director.recipe(self.film, film, s) for s in film["shots"]]
        self.make(hair="bun")
        (self.film/people.FOLDER/"mira.jpg").write_bytes(b"x")
        after = [director.recipe(self.film, film, s) for s in film["shots"]]
        self.assertNotEqual(before[0], after[0])
        self.assertEqual(before[1], after[1])
        files = set(job.collect(self.film, film))
        self.assertLessEqual({"assets/people/mira.json", "assets/people/parts/bun/part.obj", "assets/people/body/base.obj"}, files)
        self.assertNotIn("assets/people/mira.jpg", files)
        self.make(hair="afro")                          # The old hair stays on disk but is no longer needed.
        self.assertNotIn("assets/people/parts/bun/part.obj", job.collect(self.film, film))
        self.assertEqual(json.loads((self.film/people.FOLDER/"mira.json").read_text())["name"], "mira")


if __name__ == "__main__":
    unittest.main()
