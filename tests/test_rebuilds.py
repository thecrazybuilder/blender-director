"""What does and does not rebuild a shot, and helper modules that share a name with the tools."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import director as d
import job

PLAIN = "import looks\ndef build(scene, shot, film):\n    label = shot['style'].title()\n    obj.offset = 1\n"


class Rebuilds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.film = d.newfilm(30, 10, 24, "640x360", "clay", "First title")

    def changed(self, edit):
        """Which shots get a new recipe after an edit."""
        def recipes():
            return [d.recipe(self.root, self.film, s) for s in d.timeline(self.film)]
        before = recipes()
        edit()
        return [a != b for a, b in zip(before, recipes())]

    def retitle(self):
        self.film["title"] += "!"

    def lengthen(self):
        self.film["shots"][0]["frames"] += 1

    def test_unused_title_and_position_do_not_rebuild(self):
        (self.root/"stage.py").write_text(PLAIN)
        self.assertEqual(self.changed(self.retitle), [False]*3)
        self.assertEqual(self.changed(self.lengthen), [True, False, False])

    def test_used_title_and_position_do_rebuild(self):
        (self.root/"stage.py").write_text(PLAIN + "    t = shot['offset']; card(film.get('title'))\n")
        self.assertEqual(self.changed(self.retitle), [True]*3)
        self.assertEqual(self.changed(self.lengthen), [True]*3)

    def test_use_inside_helpers_counts_even_if_undeclared(self):
        (self.root/"stage.py").write_text("from sets import clock\n"+PLAIN)
        (self.root/"sets").mkdir()
        (self.root/"sets"/"clock.py").write_text("def now(shot, offset=0): return offset\n")
        self.assertEqual(self.changed(self.lengthen), [True]*3)

    def test_a_helper_counts_from_the_moment_something_leads_to_it(self):
        write = lambda name, text: lambda: (self.root/name).write_text(text)
        (self.root/"stage.py").write_text("import kit\n"+PLAIN)
        (self.root/"kit.py").write_text("import runpy\nmore = runpy.run_path('props/chairs.py')\n")
        (self.root/"s2.py").write_text("import importlib\nset_ = importlib.import_module('hall')\n")
        (self.root/"props").mkdir()
        (self.root/"props"/"chairs.py").write_text("")
        (self.root/"hall").mkdir()
        (self.root/"hall"/"__init__.py").write_text("")
        self.film["shots"][1]["script"] = "s2.py"
        self.assertEqual(self.changed(write("kit.py", "import runpy\nmore = runpy.run_path('props/chairs.py')\nx = 1\n")), [True, False, True])
        self.assertEqual(self.changed(write("props/chairs.py", "seats = 4\n")), [True, False, True])
        self.assertEqual(self.changed(write("hall/__init__.py", "wide = 9\n")), [False, True, False])
        self.assertEqual(self.changed(write("look_at_it.py", "print('title', 'offset')\n")), [False]*3)
        d.save(self.root/"film.json", self.film)
        self.assertEqual(set(job.collect(self.root, self.film)) & {"kit.py", "props/chairs.py", "hall/__init__.py", "look_at_it.py"},
                         {"kit.py", "props/chairs.py", "hall/__init__.py"})

    def test_only_the_shot_that_uses_its_position_rebuilds(self):
        (self.root/"stage.py").write_text(PLAIN)
        (self.root/"long_take.py").write_text("def build(scene, shot, film): shot['offset']\n")
        self.film["shots"][2]["script"] = "long_take.py"
        self.assertEqual(self.changed(self.lengthen), [True, False, True])

    def test_supplied_scenes_ignore_both(self):
        for s in self.film["shots"]:
            s["blend"] = "take.blend"
        self.assertEqual(self.changed(self.retitle), [False]*3)
        self.assertEqual(self.changed(self.lengthen), [True, False, False])

    def test_stage_never_sees_a_value_that_would_not_rebuild_it(self):
        (self.root/"stage.py").write_text(PLAIN)
        shot, film = d.stage_inputs(self.root, self.film, list(d.timeline(self.film))[1])
        self.assertNotIn("offset", shot)
        self.assertNotIn("title", film)
        self.assertEqual(shot["id"], "s0002")

    def build(self):
        with mock.patch.object(d, "run") as run, mock.patch.object(d, "require_blender", return_value="blender"), \
                mock.patch.object(d, "blender_digest", return_value="v1"):
            d.build(self.root, self.film, list(d.timeline(self.film)))
        return run.called

    def test_clashing_helper_is_refused_by_name(self):
        (self.root/"stage.py").write_text("import bpy, looks, sound\n" + PLAIN)
        (self.root/"sound.py").write_text("def thunder(): pass\n")
        with self.assertRaisesRegex(ValueError, r"sound\.py.*rename"):
            self.build()

    def test_unimported_or_distinct_names_are_fine(self):
        (self.root/"stage.py").write_text("import storm\n" + PLAIN)
        (self.root/"sound.py").write_text("print('run by hand')\n")
        (self.root/"storm.py").write_text("")
        self.assertTrue(self.build())


if __name__ == "__main__":
    unittest.main()
