"""Synthetic translation, occlusion and ambiguity checks for local reference tracks."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "blender-director" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import media
import track_refs
from reference_motion import Guide

media.share()


def picture(*markers, light=0):
    img = bytearray([30+light]) * (96*64)
    for x, y in markers:
        for j in range(-3, 4):
            for i in range(-3, 4):
                img[96*(y+j)+x+i] = 50+((7*i+29*j+i*j) % 160)+light
    return bytes(img)


def observe(frames, **seeds):
    data = b"".join(b"P5\n96 64\n255\n"+f for f in frames)
    return track_refs._measure(BytesIO(data), seeds, len(frames), 10, 5, 10)


class TrackingTests(unittest.TestCase):
    def test_independent_points_and_lost_patch(self):
        frames = [picture((20, 20), (65, 40)), picture((23, 22), (64, 42), light=25),
                  picture((62, 44)), picture((22, 20), (61, 46))]
        report = observe(frames, hand=[20, 20], parcel=[65, 40], wall=[45, 10])
        self.assertEqual(report["samples"], [
            {"t": 0., "points": {"hand": [20, 20], "parcel": [65, 40]}},
            {"t": .1, "points": {"hand": [23, 22], "parcel": [64, 42]}},
            {"t": .2, "points": {"parcel": [62, 44]}},
            {"t": .3, "points": {"parcel": [61, 46]}}])
        self.assertEqual(report["lost"]["wall"], {"t": 0., "reason": "no texture"})
        self.assertEqual(report["lost"]["hand"]["t"], .2)
        guide = Guide(dict(space="image", **report), fps=20, start=1, scale=.01)
        self.assertEqual(guide.place("hand", 2, (0, 0, 1)), (.015, 0, .99))
        with self.assertRaisesRegex(ValueError, "Missing"):
            guide.offset("hand", 4)

    def test_ambiguous_search_or_limit(self):
        start = picture((40, 30))
        for next_frame, reason in [(picture((32, 30), (48, 30)), "ambiguous match"),
                                   (picture((50, 30)), "search limit")]:
            report = observe([start, next_frame], hub=[40, 30])
            self.assertEqual(report["samples"][-1]["points"], {})
            self.assertEqual(report["lost"]["hub"]["reason"], reason)

    def test_unreliable_reverse_match(self):
        report = observe([picture((32, 30), (48, 30)), picture((40, 30))], dot=[32, 30])
        self.assertEqual(report["lost"]["dot"]["reason"], "reverse match failed")

    def test_boundaries(self):
        for bad in ([], [10.3, 9], [3, 4], [True, 9], [99, 10]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                observe([picture()]*2, head=bad)
        for params in ({"duration": 11}, {"duration": .01}, {"start": -1}, {"search": 0},
                       {"duration": 9, "fps": 100}, {"radius": 50}, {"fps": 3.5}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                track_refs.track("unused", {"pin": [20, 20]}, **params)


@unittest.skipUnless(os.getenv(media.SHARED), "Requires FFmpeg")
class ClipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clip = self.root / "motion test.mkv"
        data = b"".join(picture((12+i*2, 18+i)) for i in range(12))
        subprocess.run([media.ffmpeg(), "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray",
                        "-s", "96x64", "-r", "12", "-i", "pipe:0",
                        "-c:v", "ffv1", str(self.clip)], input=data, check=True)

    def test_seek_and_resample(self):
        report = track_refs.track(self.clip, {"wing": [18, 21]}, start=.25, duration=.5, fps=6)
        self.assertEqual((report["source"], report["space"]), ("motion test.mkv", "image"))
        self.assertEqual((report["width"], report["height"]), (96, 64))
        self.assertEqual(report["source_start"], .25)
        self.assertEqual(report["lost"], {})
        self.assertEqual([s["points"]["wing"] for s in report["samples"]], [[18, 21], [22, 23], [26, 25]])
        self.assertEqual(Guide(report, fps=24, scale=.01).offset("wing", 9), (.08, 0., -.04))
        with self.assertRaisesRegex(ValueError, "ended early"):
            track_refs.track(self.clip, {"wing": [12, 18]}, duration=2., fps=12)

    def test_partial_track_cli_and_no_overwrite(self):
        points = self.root / "points.json"
        output = self.root / "track.json"
        points.write_text(json.dumps({"belt": [12, 18], "floor": [40, 50]}))
        cmd = [sys.executable, str(SCRIPTS/"track_refs.py"), str(self.clip), "--seeds",
               str(points), "--duration", "1", "--fps", "12", "--out", str(output)]
        result = subprocess.run(cmd, capture_output=True)
        self.assertEqual(result.returncode, 1, result.stderr)
        raw = output.read_bytes()
        report = json.loads(raw)
        self.assertIn("floor", report["lost"])
        self.assertEqual(report["samples"][-1]["points"]["belt"], [34, 29])
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual(output.read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
