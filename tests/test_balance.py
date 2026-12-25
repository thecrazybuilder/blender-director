"""Synthetic, aligned stems. No Blender or assets required."""
from array import array
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

SCRIPTS = Path(__file__).resolve().parents[1] / "blender-director" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import balance
import media

media.share()


def wav(path, values):
    with wave.open(str(path), "wb") as f:
        f.setparams((2, 2, balance.RATE, len(values)//2, "NONE", ""))
        f.writeframes(array("h", values).tobytes())


class PlanTests(unittest.TestCase):
    def test_guardrails(self):
        base = dict(fps=24, frames=48, stems={"music": {"path": "score.wav"}})
        window = dict(start=1, end=4, stem="music")
        for w in [dict(start=0), dict(end=49), dict(expect_peak=8), dict(against="music"),
                  dict(gain_db=1), dict(gain_db=float("nan")), dict(min_db=3, max_db=-3)]:
            with self.subTest(w=w), self.assertRaises(ValueError):
                balance.prepare(dict(base, windows=[dict(window, **w)]))
        base["stems"]["music"]["gain_db"] = 2
        with self.assertRaisesRegex(ValueError, "locked"):
            balance.prepare(base)
        base["stems"]["music"]["locked"] = False
        cues = [dict(window, gain_db=1), dict(window, start=4, end=20, gain_db=-2)]
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            balance.prepare(dict(base, windows=cues))


@unittest.skipUnless(os.getenv(media.SHARED), "Requires FFmpeg")
class AudioTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mix = self.root / "new.wav"
        self.n = balance.RATE * 2
        self.plan = dict(fps=24, frames=48,
                         stems={"score": {"path": "score.wav"},
                                "voice": {"path": "voice.wav", "locked": False}},
                         windows=[dict(name="Greeting", start=23, end=27, stem="voice",
                                       against="score", min_db=-3)])
        wav(self.root / "score.wav", [2048, -2048] * self.n)
        wav(self.root / "voice.wav", [1024, 1024] * self.n)

    def test_compare_reference_and_track(self):
        self.plan["stems"]["voice"]["reference"] = "reference.wav"
        wav(self.root / "reference.wav", [2048, 2048] * self.n)
        report = balance.analyze(self.plan, self.root)
        w = report["windows"][0]
        self.assertAlmostEqual(w["relative_db"], -6.02, places=2)
        self.assertAlmostEqual(w["reference_delta_db"], -6.02, places=2)
        self.assertCountEqual(w["flags"], ["below_minimum", "reference_mismatch"])
        self.assertTrue(report["stems"]["score"]["locked"])
        self.assertFalse(self.mix.exists())
        self.plan["stems"]["voice"]["gain_db"] = 6.02
        self.plan["windows"][0]["max_db"] = -1
        r = balance.analyze(self.plan, self.root)
        self.assertEqual(r["windows"][0]["flags"], ["above_maximum"])
        self.assertAlmostEqual(r["windows"][0]["relative_db"], 0, places=2)

    def test_cue_changes_only_its_range_and_keeps_locked_signal(self):
        self.plan["windows"][0]["gain_db"] = 6.0206
        originals = {p: p.read_bytes() for p in self.root.glob("*.wav")}
        report = balance.analyze(self.plan, self.root, mix=self.mix)
        self.assertFalse(report["windows"][0]["flags"])
        self.assertTrue(report["within_ceiling"])
        for p, b in originals.items():
            self.assertEqual(b, p.read_bytes())
        stream = subprocess.check_output([media.ffmpeg(), "-v", "error", "-i", self.mix,
                                          "-f", "s16le", "-"])
        mixed = array("h", stream)
        self.assertEqual(len(mixed), self.n * 2)
        # Opposite polarity isolates the locked score by subtracting channels.
        self.assertTrue(all(l-r == 4096 for l, r in zip(mixed[::2], mixed[1::2])))
        left = mixed[::2]
        self.assertEqual(left[:44000], array("h", [3072])*44000)
        self.assertEqual(left[54000:], array("h", [3072])*(self.n-54000))
        self.assertEqual(left[44000], 3072)
        self.assertTrue(3072 < left[44120] < 4096)
        self.assertEqual(left[47999], 4096)
        self.assertEqual(left[48000], 4096)
        self.assertEqual(left[53999], 3072)
        with self.assertRaises(FileExistsError):
            balance.analyze(self.plan, self.root, mix=self.mix)

    def test_timing_and_silence(self):
        # A robot's relay clicks 12 ms after frame 25. The soundtrack has a
        # louder event earlier in the window, irrelevant to the relay timing.
        a = array("h", [0, 0]) * self.n
        a[2*(48000 + 576)+1] = -7000
        wav(self.root / "voice.wav", a)
        a[2*45800] = 24000
        wav(self.root / "score.wav", a)
        w = dict(stem="voice", start=23, end=27, expect_peak=25, tolerance_ms=10)
        self.plan["windows"] = [dict(w, name="Click"), dict(w, name="Loose", tolerance_ms=14),
                                dict(stem="voice", start=1, end=12, expect_peak=3, against="score")]
        report = balance.analyze(self.plan, self.root)
        silent, click, loose = report["windows"]
        self.assertEqual(click["peak_offset_ms"], 12)
        self.assertEqual(click["after"]["peak_frame"], 25)
        self.assertEqual(click["flags"], ["peak_off_time"])
        self.assertFalse(loose["flags"])
        self.assertIsNone(silent["peak_offset_ms"])
        self.assertIsNone(silent["relative_db"])
        self.assertCountEqual(silent["flags"], ["silent_target", "silent_comparison"])

    def test_no_overloaded_or_truncated_output(self):
        self.plan["stems"]["voice"]["gain_db"] = 30
        self.assertFalse(balance.analyze(self.plan, self.root)["within_ceiling"])
        with self.assertRaisesRegex(ValueError, "ceiling"):
            balance.analyze(self.plan, self.root, mix=self.mix)
        self.assertFalse(self.mix.exists())
        self.plan["stems"]["voice"]["gain_db"] = 0
        wav(self.root / "voice.wav", [0, 0] * (self.n - 1))
        with self.assertRaisesRegex(ValueError, "ends early"):
            balance.analyze(self.plan, self.root, mix=self.mix)
        self.assertFalse(self.mix.exists())

    def test_cli_rounded_frame_boundary(self):
        self.plan["fps"], self.plan["frames"] = 29, 58
        self.plan["windows"] = [dict(stem="voice", start=4, end=4, expect_peak=4)]
        (self.root / "plan.json").write_text(json.dumps(self.plan))
        cmd = [sys.executable, str(SCRIPTS / "balance.py"), "plan.json",
               "--report", "notes.json", "--mix", self.mix.name]
        subprocess.run(cmd, check=True, cwd=self.root)
        w = json.loads((self.root / "notes.json").read_text())["windows"][0]
        self.assertEqual(w["after"]["peak_frame"], 4)
        self.assertEqual(w["peak_offset_ms"], 0)
        self.assertTrue(self.mix.is_file())


if __name__ == "__main__":
    unittest.main()
