"""Offline cache and render profile tests. No Blender process required."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import director as d
import preview


class PortabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "original project"
        self.root.mkdir()
        (self.root / "art").mkdir()
        (self.root / "art" / "grain.png").write_bytes(b"grain")
        (self.root / "stage.py").write_text("# stage")
        self.plan = d.newfilm(1, 1, 12, "256x144", "clay", "Portable")
        self.plan["assets"] = [r"art\grain.png"]
        self.shot = next(d.timeline(d.validate(self.plan)))
        self.source = d.source(self.root, self.shot)
        self.source.parent.mkdir()
        self.source.write_bytes(b"scene")
        d.save(self.source.with_suffix(".json"), {
            "recipe": d.recipe(self.root, self.plan, self.shot),
            "sha256": d.digest(self.source), "builder": "v1",
        })

    def test_relocated_scene_and_linked_media(self):
        self.assertEqual(self.plan["assets"], ["art/grain.png"])
        other = self.root.parent / "restored project"
        shutil.copytree(self.root, other)
        self.assertTrue(d.built(other, self.plan, self.shot, "v1"))
        self.assertFalse(d.built(other, self.plan, self.shot, "v2"))
        self.assertTrue(d.built(other, self.plan, self.shot))
        first = d.cache(self.root, self.plan, self.shot, False, 320)
        second = d.cache(other, self.plan, self.shot, False, 320)
        self.assertEqual(first.relative_to(self.root), second.relative_to(other))

        def deps(folder):
            return preview.dependency_fingerprints(
                d.source(folder, self.shot), [folder / "art" / "grain.png"])

        other_file = other / "art" / "grain.png"
        os.utime(other_file, (1, 1))
        self.assertEqual(deps(self.root), deps(other))
        restored = other_file.with_suffix(".new")
        restored.write_bytes(b"paint")
        os.utime(restored, (1, 1))
        restored.replace(other_file)
        self.assertNotEqual(deps(self.root), deps(other))
        self.assertFalse(d.built(other, self.plan, self.shot, "v1"))

    def test_preserve_manual_edits(self):
        self.source.write_bytes(b"hand animated")
        with mock.patch.object(d, "blender_digest", return_value="v2"):
            with self.assertRaisesRegex(ValueError, "edited outside Director"):
                d.build(self.root, self.plan, [self.shot], force=True)
        self.assertEqual(self.source.read_bytes(), b"hand animated")

    def test_render_profile_and_build_invalidation(self):
        with mock.patch.object(d, "blender_digest", return_value="v1"):
            with mock.patch.dict(os.environ, BLENDER_DIRECTOR_RENDER_ID="gpu"):
                cache_dir = d.cache(self.root, self.plan, self.shot, False, 320)
                stamp = d.renderer_stamp()
            with mock.patch.dict(os.environ, BLENDER_DIRECTOR_RENDER_ID="cpu"):
                self.assertNotEqual(stamp, d.renderer_stamp())
                self.assertNotEqual(cache_dir, d.cache(self.root, self.plan, self.shot, False, 320))
        with mock.patch.object(d, "blender_digest", return_value="v2"):
            with mock.patch.dict(os.environ, BLENDER_DIRECTOR_RENDER_ID="gpu"):
                self.assertNotEqual(stamp, d.renderer_stamp())
        cache_dir.mkdir(parents=True)
        movie = cache_dir / "movie.mp4"
        movie.write_bytes(b"verified")
        d.save(cache_dir / "verified.json", {"movie.mp4": d.digest(movie), "renderer": stamp})
        self.assertTrue(d.ready(cache_dir, stamp))
        self.assertFalse(d.ready(cache_dir, "different blender build"))
        self.assertTrue(d.ready(cache_dir))  # FFmpeg-only assembly
        movie.write_bytes(b"edited")
        self.assertFalse(d.ready(cache_dir))

    def test_linux_path_and_explicit_override(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, BLENDER_BIN=""):
            with mock.patch.object(shutil, "which", return_value=None):
                self.assertEqual(d.blender_binary(), "blender")
                self.assertIsNone(d.blender_digest())
                with self.assertRaisesRegex(FileNotFoundError, "BLENDER_BIN"):
                    d.require_blender()
            with mock.patch.dict(os.environ, BLENDER_BIN="/opt/render/blender"):
                self.assertEqual(d.blender_binary(), "/opt/render/blender")

    def test_windows_finds_the_newest_installed_blender(self):
        with tempfile.TemporaryDirectory() as tmp:
            for version in ("5.2", "5.10", "5.9"):
                exe = Path(tmp)/"Blender Foundation"/f"Blender {version}"/"blender.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
            with mock.patch.object(sys, "platform", "win32"), mock.patch.object(shutil, "which", return_value=None), \
                    mock.patch.dict(os.environ, BLENDER_BIN="", ProgramFiles=tmp):
                self.assertEqual(Path(d.blender_binary()).parent.name, "Blender 5.10")
            with mock.patch.object(sys, "platform", "win32"), mock.patch.object(shutil, "which", return_value=None), \
                    mock.patch.dict(os.environ, BLENDER_BIN="", ProgramFiles=str(Path(tmp)/"empty")):
                self.assertEqual(d.blender_binary(), "blender")

    def test_mac_apps_see_homebrew_after_their_own_path(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.dict(os.environ, PATH=os.pathsep.join(["/usr/bin", "/usr/local/bin"])):
            d.add_homebrew()
            d.add_homebrew()
            self.assertEqual(os.environ["PATH"].split(os.pathsep), ["/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"])
        with mock.patch.object(sys, "platform", "linux"), mock.patch.dict(os.environ, PATH="/usr/bin"):
            d.add_homebrew()
            self.assertEqual(os.environ["PATH"], "/usr/bin")


if __name__ == "__main__":
    unittest.main()
