"""Exercise the review editor using tiny local videos with known event times."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import compare_clips


def pulse(path, fps, first, length, size, sar):
    # Turn from dark to bright at the anchor, then return to dark.
    pixels = b"".join(bytes([208 if first <= i < first + length else 16]) * (size[0]*size[1])
                      for i in range(first + fps))
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                    "-s", f"{size[0]}x{size[1]}", "-framerate", str(fps), "-i", "pipe:0",
                    "-f", "lavfi", "-i", "anullsrc=r=48000", "-vf", "setsar="+sar,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)],
                   input=pixels, check=True)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class Clips(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.left, cls.right = cls.root / "first clip.mp4", cls.root / "draft.mp4"
        pulse(cls.left, 24, 60, 12, (80, 60), "3/2")
        pulse(cls.right, 30, 45, 8, (60, 120), "1/1")

    def test_muted_aligned_events_and_aspect(self):
        out = self.root / "review" / "pair.mp4"
        cmd = [sys.executable, compare_clips.__file__, str(self.left), str(self.right),
               "--reference-at", "2.5", "--draft-at", "1.5", "--before", ".5", "--after", ".5",
               "--speed", "2", "--out", str(out), "--height", "96"]
        report = json.loads(subprocess.check_output(cmd))
        self.assertEqual(report["fps"], "30")
        self.assertEqual(report["event_seconds"], .5)
        self.assertEqual(report["reference"]["start"], 1.5)
        self.assertEqual(report["reference"]["end"], 3.5)
        self.assertEqual(report["draft"]["start"], 1)
        streams = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-of", "json", "-show_streams", str(out)]))["streams"]
        self.assertEqual(len(streams), 1)
        self.assertEqual((streams[0]["width"], streams[0]["height"], streams[0]["nb_frames"]),
                         (240, 96, "30"))
        raw = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", str(out),
                                       "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"])
        for x in (96, 216):
            lit = [i for i, px in enumerate(raw[48*240 + x::240*96]) if px > 100]
            self.assertEqual(lit[0], 15)
            self.assertIn(len(lit), (7, 8))

    def test_fractional_rate_and_time_ranges(self):
        out = self.root / "fractional.mp4"
        report = compare_clips.compare(self.left, self.right, out, reference_at=2.5,
                                       draft_at=1.5, before=.5, after=.5, fps="30000/1001")
        self.assertEqual(report["frames"], 28)
        self.assertEqual(report["reference"]["speed"], 1)
        self.assertAlmostEqual(report["event_seconds"], 14*1001/30000)
        self.assertAlmostEqual(report["draft"]["start"], 1.5 - report["event_seconds"])

    def test_audio_overhang_cannot_extend_missing_video(self):
        short = self.root / "one-second-picture.mkv"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                        "-i", "color=red:d=1:s=80x60:r=30", "-f", "lavfi", "-i", "anullsrc=d=5",
                        "-c:v", "libx264", "-c:a", "pcm_s16le", str(short)], check=True)
        out = self.root / "overrun.mp4"
        with self.assertRaises(ValueError):
            compare_clips.compare(short, self.right, out, reference_at=.75, draft_at=1.5,
                                  before=.5, after=.5, height=96)
        self.assertFalse(out.exists())

    def test_refuse_bad_ranges_and_overwrite(self):
        out = self.root / "invalid.mp4"
        params = dict(reference_at=2.5, draft_at=1.5, before=.5, after=.5)
        for bad in ({"before": 1.6}, {"speed": 3}, {"after": .001}, {"before": -.1},
                    {"speed": 0}, {"reference_at": float("nan")}, {"fps": 0}, {"height": 35}):
            with self.subTest(bad), self.assertRaises(ValueError):
                compare_clips.compare(self.left, self.right, out, **(params | bad))
        self.assertFalse(out.exists())
        before = self.left.read_bytes()
        with self.assertRaises(ValueError):
            compare_clips.compare(self.left, self.right, self.left, **params)
        self.assertEqual(before, self.left.read_bytes())


if __name__ == "__main__":
    unittest.main()
