"""Choosing and saving finished characters against a stand-in server. No network or Blender needed."""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import director  # noqa: E402
import job  # noqa: E402
import studio_cast  # noqa: E402

BLEND = b"BLENDER-v502 not a real one"


def packed(**files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


class Answer(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.geturl = lambda: url


class StudioCast(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.film = Path(temp.name).resolve()/"film"
        self.film.mkdir()
        self.files, self.asked, self.moved = {}, [], None
        patches = (mock.patch.object(studio_cast.urllib.request, "urlopen", self.open), mock.patch.object(studio_cast.time, "sleep"))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def open(self, request, timeout):
        self.asked.append(request)
        path = request.full_url.removeprefix(studio_cast.SITE)
        return Answer(self.files[path], self.moved or request.full_url)

    def known(self, data, **more):
        """A catalog with one character, whose file is this data."""
        one = dict(title="Moss", about="a small green gnome", height=.4, page="/characters/moss/v1/", file="/download/moss", size=len(data),
                   sha256=hashlib.sha256(data).hexdigest(), group="CH-moss", **more)
        self.files["/download/moss"] = data
        patch = mock.patch.object(studio_cast, "catalog", lambda: {"moss": one})
        patch.start()
        self.addCleanup(patch.stop)

    def plan(self, *lines):
        """A film with one shot for each line of stage code."""
        shots = [dict(id=f"s{k}", frames=2, action="Waits", script=f"s{k}.py") for k in range(len(lines))]
        for shot, line in zip(shots, lines):
            (self.film/shot["script"]).write_text(f"def build(scene, shot, film):\n    {line}\n")
        plan = dict(version=1, title="One", fps=24, width=64, height=36, style="cinematic", assets=[], shots=shots)
        (self.film/"film.json").write_text(json.dumps(plan))
        return plan

    def test_every_character_is_complete(self):
        for key, one in studio_cast.catalog().items():
            self.assertRegex(key, r"^[a-z][a-z-]+$")
            self.assertTrue({"title", "about", "height", "page", "file", "size", "sha256", "group"} <= one.keys(), key)
            self.assertRegex(one["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(one["file"].startswith("/") and one["page"].startswith("/characters/"), key)
        guide = (Path(studio_cast.__file__).parents[1]/"references"/"studio-cast.md").read_text(encoding="utf-8")
        for key, one in studio_cast.catalog().items():
            self.assertIn(f"| `{key}` |", guide)
            self.assertIn(f"{one['height']} m", guide)

    def test_search_puts_the_best_first(self):
        found = studio_cast.search("an old wizard with a beard")
        self.assertEqual(found["characters"][0]["id"], "elder-sprite")
        self.assertEqual(len(found["characters"]), len(studio_cast.catalog()))
        self.assertEqual(studio_cast.search("submarine")["fit"], [])
        self.assertIn("CC BY", found["license"])

    def test_add_keeps_the_file_and_the_credit(self):
        self.known(BLEND)
        note = studio_cast.add(self.film, "moss", picture=False)
        self.assertEqual((self.film/"assets/cast/moss/character.blend").read_bytes(), BLEND)
        for text in (note["credit"], (self.film/"CREDITS.txt").read_text(encoding="utf-8")):
            self.assertIn("Blender Foundation", text)
            self.assertIn("creativecommons.org/licenses/by/4.0", text)
        self.assertEqual(self.asked[0].get_header("User-agent"), "asset-downloader/1.0")
        studio_cast.add(self.film, "moss", picture=False)
        self.assertEqual(len(self.asked), 1)            # The second time nothing is downloaded.
        self.assertEqual(sorted(studio_cast.paths(self.film)), ["assets/cast/moss.json", "assets/cast/moss/character.blend"])
        self.assertEqual([p.name for p in (self.film/"assets/cast").iterdir() if p.name.startswith(".")], [])

    def add_second(self):
        catalog = studio_cast.catalog()
        catalog["fern"] = dict(catalog["moss"], title="Fern", page="/characters/fern/v1/")
        with mock.patch.object(studio_cast, "catalog", return_value=catalog):
            return studio_cast.add(self.film, "fern", picture=False)

    def test_generated_credits_track_multiple_characters(self):
        self.known(BLEND)
        moss = studio_cast.add(self.film, "moss", picture=False)
        fern = self.add_second()
        self.add_second()
        lines = (self.film/"CREDITS.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines, ["Characters", "", fern["credit"], moss["credit"]])

    def test_authored_credits_survive_add_export_and_archive(self):
        self.known(BLEND)
        source = self.film/"CREDITS.txt"
        original = "Voices by Zoë\r\nAnimation by Teo".encode("utf-8")
        source.write_bytes(original)
        note = studio_cast.add(self.film, "moss", picture=False)
        self.assertIn("assets/cast/moss.json", note["tell"])
        plan = self.plan("pass")
        plan["assets"] = ["CREDITS.txt"]
        director.save(self.film/"film.json", plan)
        inputs = job.collect(self.film, plan)
        out = self.film/"delivery"
        out.mkdir()
        delivered = studio_cast.export_credits(self.film, out)
        self.assertEqual(delivered, out/"CREDITS.txt")
        self.assertTrue(delivered.read_bytes().startswith(original))
        self.assertIn(note["credit"], delivered.read_text(encoding="utf-8"))
        self.assertEqual(source.read_bytes(), original)
        job.archive(self.film, inputs, out/"project.zip")
        with zipfile.ZipFile(out/"project.zip") as archive:
            self.assertEqual(archive.read("film/CREDITS.txt"), original)

    def test_edited_credits_survive_more_characters_and_repeated_exports(self):
        self.known(BLEND)
        moss = studio_cast.add(self.film, "moss", picture=False)
        source = self.film/"CREDITS.txt"
        original = source.read_bytes()+b"\r\nVoice cast by Lee\n"
        source.write_bytes(original)
        fern = self.add_second()
        self.assertIn("assets/cast/fern.json", fern["tell"])
        self.assertEqual(source.read_bytes(), original)
        plan = self.plan("pass")
        self.assertEqual(job.collect(self.film, plan)["CREDITS.txt"], director.digest(source))
        out = self.film/"delivery"
        out.mkdir()
        delivered = studio_cast.export_credits(self.film, out)
        self.assertTrue(delivered.read_bytes().startswith(original))
        self.assertEqual(delivered.read_text(encoding="utf-8").splitlines().count("Characters"), 1)
        for note in (moss, fern):
            self.assertEqual(delivered.read_text(encoding="utf-8").count(note["credit"]), 1)
        edited = delivered.read_bytes()+b"With thanks to Bea\n"
        delivered.write_bytes(edited)
        self.assertEqual(studio_cast.export_credits(self.film, out), delivered)
        self.assertEqual(delivered.read_bytes(), edited)
        delivered.write_bytes(b"A custom credit roll")
        for _ in range(2):
            separate = studio_cast.export_credits(self.film, out)
            self.assertEqual(separate, out/"CHARACTER_CREDITS.txt")
            self.assertEqual(delivered.read_bytes(), b"A custom credit roll")
            for note in (moss, fern):
                self.assertEqual(separate.read_text(encoding="utf-8").count(note["credit"]), 1)
        self.assertEqual(source.read_bytes(), original)

    def test_a_changed_or_cut_file_is_refused(self):
        self.known(BLEND)
        for data in (BLEND[:-3], BLEND+b"more", b"X"*len(BLEND)):
            self.files["/download/moss"] = data
            with self.assertRaisesRegex(ValueError, "download failed"):
                studio_cast.add(self.film, "moss", picture=False)
        self.assertEqual(list((self.film/"assets/cast").iterdir()), [])

    def test_other_servers_are_refused(self):
        self.known(BLEND)
        self.moved = "https://example.com/moss"
        with self.assertRaisesRegex(ValueError, "unexpected"):
            studio_cast.add(self.film, "moss", picture=False)

    def test_archives_give_only_the_character_and_its_pictures(self):
        self.known(packed(**{"Moss v1/moss.blend": BLEND, "Moss v1/maps/skin.png": b"png", "Moss v1/run.py": b"bad", "Moss v1/other.blend": b"no",
                             "readme.txt": b"hello"}), inside="Moss v1/moss.blend")
        studio_cast.add(self.film, "moss", picture=False)
        home = self.film/"assets/cast/moss"
        self.assertEqual(sorted(p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()), ["character.blend", "maps/skin.png"])

    def test_archives_cannot_leave_their_folder(self):
        self.known(packed(**{"Moss/moss.blend": BLEND, "Moss/../../../out.png": b"x"}), inside="Moss/moss.blend")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            studio_cast.add(self.film, "moss", picture=False)
        self.assertEqual([p.name for p in self.film.parent.iterdir()], ["film"])

    def test_wrong_names_and_missing_files_say_what_to_do(self):
        with self.assertRaisesRegex(ValueError, "ellie"):
            studio_cast.add(self.film, "nobody")
        with mock.patch.dict(sys.modules, studio_cast_rig=mock.Mock()), self.assertRaisesRegex(FileNotFoundError, "add FILM ellie"):
            studio_cast.actor(None, "ellie", film=self.film)

    def test_links_out_of_the_film_are_refused(self):
        outside = self.film.parent/"outside"
        outside.mkdir()
        (self.film/"assets").mkdir()
        os.symlink(outside, self.film/"assets/cast")
        with self.assertRaisesRegex(ValueError, "Symlinks"):
            studio_cast.add(self.film, "ellie", picture=False)

    def test_a_failed_picture_keeps_the_character(self):
        self.known(BLEND)
        run = mock.Mock(returncode=1, stdout="ValueError: too dark\nError: script failed, file: x\n", stderr="")
        with mock.patch.object(director, "require_blender", return_value="/installed/Blender"), \
                mock.patch.object(studio_cast.subprocess, "run", return_value=run) as preview:
            note = studio_cast.add(self.film, "moss")
        self.assertEqual(preview.call_args.args[0][0], "/installed/Blender")
        self.assertIn("too dark", note["no_picture"])
        self.assertTrue((self.film/"assets/cast/moss/character.blend").is_file())

    def test_a_new_character_rebuilds_only_shots_that_use_it(self):
        self.known(BLEND)
        studio_cast.add(self.film, "moss", picture=False)
        plan = self.plan("who = studio_cast.actor(scene, 'moss')", "pass")
        self.assertEqual([[k for k, _ in director.downloads(self.film, plan, shot)] for shot in plan["shots"]], [["cast/moss"], []])

    def test_packages_hold_the_character(self):
        self.known(BLEND)
        studio_cast.add(self.film, "moss", picture=False)
        kept = [str(x) for x in job.collect(self.film, self.plan("pass"))]
        self.assertTrue(any(x.endswith("moss/character.blend") for x in kept), kept)


if __name__ == "__main__":
    unittest.main()
