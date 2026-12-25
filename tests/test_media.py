"""Media facts read through FFmpeg alone. Compared with FFprobe too when it is installed."""
from fractions import Fraction
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director/scripts"))
import media

media.share()
VIDEO = ("-f", "lavfi", "-i", "testsrc2=s=128x72:r={}:d={}")
TONE = ("-f", "lavfi", "-i", "sine=r=48000:d={}")
X264 = ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast")


@unittest.skipUnless(media.os.getenv(media.SHARED), "requires FFmpeg")
class Probe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def make(self, name, *args):
        path = self.dir/name
        subprocess.run([media.ffmpeg(), "-nostdin", "-v", "error", "-y", *args, str(path)], check=True)
        return path

    def test_a_film_with_sound(self):
        for rate, seconds, frames in (("24", 2, 48), ("24000/1001", 2.002, 48), ("30000/1001", 1.001, 30), ("25", 3.4, 85), ("60", 1, 60)):
            movie = self.make(rate.replace("/", "-")+".mp4", *(a.format(rate, seconds) for a in VIDEO), *(a.format(seconds) for a in TONE),
                              *X264, "-c:a", "aac", "-ac", "2")
            v, a = media.probe(movie)["streams"]
            self.assertEqual((v["codec_type"], v["codec_name"], v["width"], v["height"], v["nb_frames"]), ("video", "h264", 128, 72, str(frames)))
            self.assertAlmostEqual(float(Fraction(v["avg_frame_rate"])), float(Fraction(rate)), 4)
            self.assertAlmostEqual(float(v["duration"]), seconds, 3)
            self.assertEqual((a["codec_name"], a["channels"], a["sample_rate"]), ("aac", 2, "48000"))
            self.assertAlmostEqual(float(a["duration"]), seconds, 2)
            self.compare(movie)

    def test_other_files(self):
        clip = [a.format(24, 1) for a in VIDEO]
        wav = self.make("mix.wav", "-f", "lavfi", "-i", "sine=r=48000:d=1.5", "-ac", "2", "-c:a", "pcm_s24le")
        self.assertEqual(int(media.probe(wav)["streams"][0]["duration_ts"]), 72000)
        surround = self.make("six.wav", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=5.1", "-t", "0.5")
        self.assertEqual(media.probe(surround)["streams"][0]["channels"], 6)
        plain = self.make("plain.mp4", *clip, *X264)
        turned = self.make("turned.mp4", "-display_rotation", "90", "-i", str(plain), "-c", "copy")
        self.assertEqual(media.probe(turned)["streams"][0]["side_data_list"][0]["rotation"] % 180, 90)
        wide = self.make("wide.mov", *clip, "-vf", "setsar=4/3", *X264)
        self.assertEqual(media.probe(wide)["streams"][0]["sample_aspect_ratio"], "4:3")
        late = self.make("late.mkv", "-itsoffset", "0.5", "-i", str(plain), "-i", str(wav), "-map", "0:v", "-map", "1:a", "-c", "copy")
        web = self.make("web.webm", *(a.format("30000/1001", 1.001) for a in VIDEO), "-c:v", "libvpx", "-b:v", "200k")
        self.assertAlmostEqual(float(Fraction(media.probe(web)["streams"][0]["avg_frame_rate"])), 30000/1001, 4)
        for path in (wav, surround, plain, turned, wide, late, web):
            self.compare(path)

    def test_unusual_names_and_broken_files(self):
        odd = self.make("Café %03d 'a' – ü.mp4", *(a.format(24, 1) for a in VIDEO), *X264) if sys.platform != "win32" else None
        if odd:
            self.assertEqual(media.probe(odd)["streams"][0]["nb_frames"], "24")
        broken = self.dir/"broken.mp4"
        broken.write_bytes(b"not a movie")
        with self.assertRaisesRegex(ValueError, "broken.mp4"):
            media.probe(broken)
        with self.assertRaises(FileNotFoundError):
            media.probe(self.dir/"missing.mp4")

    def compare(self, path):
        if not shutil.which("ffprobe"):
            return
        real = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]))
        ours = media.probe(path)
        self.assertEqual(len(real["streams"]), len(ours["streams"]))
        for a, b in zip(real["streams"], ours["streams"]):
            for key in ("codec_type", "codec_name", "width", "height", "channels", "sample_rate"):
                self.assertEqual(a.get(key), b.get(key), (path.name, key))
            for key in ("nb_frames", "sample_aspect_ratio"):
                if key in a:
                    self.assertEqual(a[key], b[key], (path.name, key)) if a["codec_type"] == "video" else None
            for key in ("start_time", "duration"):
                if key in a:
                    self.assertAlmostEqual(float(a[key]), float(b[key]), delta=.0015, msg=(path.name, a["codec_type"], key))
            if a["codec_type"] == "video":
                self.assertAlmostEqual(float(Fraction(a["avg_frame_rate"])), float(Fraction(b["avg_frame_rate"])), 3, path.name)
                self.assertEqual([s.get("rotation") for s in a.get("side_data_list", []) if "rotation" in s],
                                 [s["rotation"] for s in b.get("side_data_list", [])], path.name)
        for key in {"start_time", "duration"} & real["format"].keys():
            self.assertAlmostEqual(float(real["format"][key]), float(ours["format"][key]), delta=.03, msg=(path.name, "format", key))


if __name__ == "__main__":
    unittest.main()
