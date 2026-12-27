"""Exercise the actual frame journal and encoder without launching Blender."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import media
import preview

media.share()


def png(value):
    def block(name, data):
        return (struct.pack(">I", len(data)) + name + data +
                struct.pack(">I", zlib.crc32(name + data)))
    header = struct.pack(">IIBBBBB", 32, 16, 8, 2, 0, 0, 0)
    pixels = (b"\0" + bytes([value, 10, 42])*32)*16
    return (b"\x89PNG\r\n\x1a\n" + block(b"IHDR", header) +
            block(b"IDAT", zlib.compress(pixels)) + block(b"IEND", b""))


class Recovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.cache = root / ".frames-sample"
        self.cache.mkdir()
        self.args = SimpleNamespace(out=root, blend=root / "test.blend", final=False, purge_frames=False)
        self.args.blend.write_bytes(b"source")
        self.cfg = dict(start=21, end=26, frames=6, rate="24", fps=24, width=32, height=16,
                        pixel_aspect=1, audio="mute", cache=self.cache.name,
                        source_sha256=preview.digest(self.args.blend))
        self.calls = []

    def path(self, n):
        return preview.frame_path(self.cache, n)

    def render(self, temp):
        todo = preview.failed_frames(self.cache, self.cfg)
        self.calls.append(todo)
        with (self.cache / "frames.log").open("a") as fp:
            for n in todo:
                self.path(n).write_bytes(png(n))
                print(n, preview.digest(self.path(n)), file=fp)
        settings = dict(self.cfg, reused_frames=6-len(todo))
        (temp / "settings.json").write_text(json.dumps(settings))

    @unittest.skipIf(os.name == "nt", "Windows cannot tell")
    def test_a_render_ends_with_the_program_that_wanted_it(self):
        scripts = str(Path(preview.__file__).parent)
        inner = f"import sys, os, time; sys.path.insert(0, {scripts!r}); import preview\nparent = os.getppid(); print('up', flush=True)\n" \
                "for _ in range(200):\n    if preview.deserted(parent): break\n    time.sleep(.05)\nelse: raise SystemExit('still here')\nprint('left', flush=True)\n"
        outer = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {inner!r}])"
        job = subprocess.Popen(["sleep", "60"])
        for wanted in ("starter", "job"):
            env = dict(os.environ, BLENDER_DIRECTOR_JOB=str(job.pid) if wanted == "job" else "")
            with subprocess.Popen([sys.executable, "-c", outer], stdout=subprocess.PIPE, text=True, env=env) as middle:
                self.assertEqual(middle.stdout.readline(), "up\n")
                self.assertFalse(preview.deserted(os.getppid()))
                gone = middle if wanted == "starter" else job
                gone.kill()
                gone.wait()
                self.assertEqual(middle.stdout.readline(), "left\n", wanted)

    @unittest.skipUnless(os.getenv(media.SHARED), "requires FFmpeg")
    def test_repair_first_last_truncated_changed_and_encode(self):
        def first_pass_loses_frames(temp):
            self.render(temp)
            if len(self.calls) == 1:
                self.path(21).unlink()
                self.path(23).write_bytes(png(23)[:-20])
                self.path(24).write_bytes(png(99))
                self.path(26).unlink()
        preview.produce(self.args, first_pass_loses_frames)
        self.assertEqual(self.calls, [list(range(21, 27)), [21, 23, 24, 26]])
        meta = json.loads((self.args.out / 'preview.json').read_text())
        self.assertEqual(meta['reused_frames'], 2)
        self.assertEqual(meta['frame_repairs'], [{'phase': 'preflight', 'frames': [21, 23, 24, 26]}])
        self.assertEqual(int(preview.probe(self.args.out / 'movie.mp4')[0]['nb_frames']), 6)

    def test_late_gap_during_encode(self):
        attempts = []
        def encode(args, temp, cfg):
            attempts.append(temp)
            if len(attempts) == 1:
                self.path(22).unlink()
                (temp / "movie.mp4").write_bytes(b"partial")
                raise subprocess.CalledProcessError(1, 'ffmpeg')
            self.assertFalse((temp / "movie.mp4").exists())
            self.assertEqual(cfg['frame_repairs'], [{'phase': 'encoding', 'frames': [22]}])
        with patch.object(preview, 'export', side_effect=encode):
            preview.produce(self.args, self.render)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.calls[1], [22])

    @unittest.skipUnless(os.getenv(media.SHARED), "requires FFmpeg")
    def test_valid_replacement_after_preflight(self):
        ffmpeg = preview.ffmpeg
        def replace_then_encode(*args):
            if len(self.calls) == 1:
                self.path(22).write_bytes(png(88))
            self.assertFalse((self.args.out / "movie.mp4").exists())
            ffmpeg(*args)
        with patch.object(preview, "ffmpeg", side_effect=replace_then_encode):
            preview.produce(self.args, self.render)
        self.assertEqual(self.calls, [list(range(21, 27)), [22]])
        self.assertEqual(self.path(22).read_bytes(), png(22))
        meta = json.loads((self.args.out / "preview.json").read_text())
        self.assertEqual(meta["frame_repairs"], [{"phase": "encoding", "frames": [22]}])

    def test_changed_inputs_stop_before_repair(self):
        def change_input(temp):
            if self.calls:
                preview.check_repair_cache(temp, self.args.out / ".frames-changed")
            self.render(temp)
            self.path(21).unlink()
        with self.assertRaisesRegex(RuntimeError, "inputs changed"):
            preview.produce(self.args, change_input)
        self.assertEqual(len(self.calls), 1)

    def test_persistent_gaps_stop_before_export(self):
        def lose_one(temp):
            self.render(temp)
            self.path(25).unlink()
        with patch.object(preview, 'export') as export:
            with self.assertRaisesRegex(RuntimeError, '25'):
                preview.produce(self.args, lose_one)
            export.assert_not_called()
        self.assertEqual(len(self.calls), 1+preview.MAX_REPAIRS)
        self.assertEqual(preview.failed_frames(self.cache, self.cfg), [25])

    def test_wrong_size_even_with_matching_checksum(self):
        self.render(self.args.out)
        self.assertEqual(preview.failed_frames(self.cache, dict(self.cfg, width=36)), list(range(21, 27)))

    def test_dont_retry_unrelated_failure(self):
        with patch.object(preview, 'export', side_effect=RuntimeError('audio problem')):
            with self.assertRaisesRegex(RuntimeError, 'audio problem'):
                preview.produce(self.args, self.render)
        self.assertEqual(len(self.calls), 1)

    def test_refuse_changed_scene_and_symlink(self):
        def change_scene(temp):
            self.render(temp)
            self.path(26).unlink()
            self.args.blend.write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, 'Scene changed'):
            preview.produce(self.args, change_scene)
        self.path(26).symlink_to(self.path(25))
        with self.assertRaisesRegex(ValueError, 'symlink'):
            preview.failed_frames(self.cache, self.cfg)
        self.assertEqual(self.path(25).read_bytes(), png(25))


if __name__ == '__main__':
    unittest.main()
