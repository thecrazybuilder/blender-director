"""YouTube reference discovery tests without live credentials or network calls."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import youtube_refs as yt


ID = "a-1_567890x"
WATCH = "https://www.youtube.com/watch?v=" + ID


@patch.dict(os.environ, {"YOUTUBE_API_KEY": ""})
class YoutubeReferences(unittest.TestCase):
    def test_valid_links_time_and_id(self):
        for url, seconds in [
            (ID, 0), (WATCH + "&t=70", 70), (WATCH + "#t=1h2m13s", 3733),
            (f"https://youtu.be/{ID}?si=ignored&t=1m12s", 72),
            (f"https://youtube.com/shorts/{ID}?start=20", 20),
            (f"https://m.youtube.com/watch?v={ID}", 0),
            (f"https://www.youtube.com/embed/{ID}?start=0", 0),
        ]:
            self.assertEqual(yt.parse_url(url), (ID, seconds))

    @patch("youtube_refs.build_opener")
    def test_no_key_gives_concrete_web_search(self, opener):
        report = yt.search("horse gallop")
        self.assertEqual(report["web_query"], "site:youtube.com/watch horse gallop")
        self.assertEqual(report["search_url"], "https://www.youtube.com/results?search_query=horse+gallop")
        self.assertFalse(report["results"])
        self.assertIn("--url", report["warnings"][0])
        opener.assert_not_called()

    @patch("youtube_refs.build_opener")
    def test_unsafe_urls_never_trigger_requests(self, opener):
        os.environ["YOUTUBE_API_KEY"] = "unused-secret"
        urls = [WATCH.replace(".com", ".com.example"), WATCH.replace(".com", ".com@other.test"),
                "file:///tmp/" + ID, WATCH + "&t=-1", WATCH + "&v=again", "short",
                "https://youtube.com/playlist?list=" + ID, WATCH + "&t=5#t=3"]
        report = yt.search("waves", urls=urls)
        self.assertEqual(len(report["warnings"]), len(urls))
        self.assertFalse(report["results"])
        for query in ["", "/path/private", "person@domain", "a"*121]:
            with self.assertRaises(ValueError):
                yt.search(query)
        opener.assert_not_called()

    @patch("youtube_refs.build_opener")
    def test_oembed_deduplication_and_partial_failure(self, opener):
        os.environ["YOUTUBE_API_KEY"] = "unused-secret"
        api = opener.return_value.open
        api.side_effect = [BytesIO(b'{"title":"Fox &amp; cub","author_name":"Studio"}'), TimeoutError()]
        report = yt.search("fox", urls=[WATCH, f"https://youtu.be/{ID}?t=4m", "anotherID12"])
        self.assertEqual(api.call_count, 2)
        request = api.call_args_list[0].args[0]
        self.assertEqual(request.full_url.split("?")[0], "https://www.youtube.com/oembed")
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["url"], [WATCH])
        self.assertNotIn("unused-secret", str(request.header_items()))
        entry, = report["results"]
        self.assertEqual((entry["title"], entry["creator"]), ("Fox & cub", "Studio"))
        self.assertEqual(entry["source"], WATCH + "&t=240s")
        self.assertIsNone(entry["media_url"])
        self.assertEqual(len(report["warnings"]), 1)

    @patch("youtube_refs.build_opener")
    def test_configured_search_header_and_no_redirects(self, opener):
        key = os.environ["YOUTUBE_API_KEY"] = "mock-test-secret"
        item = dict(id=dict(videoId=ID), snippet=dict(title="Crane", channelTitle="Workshop"))
        api = opener.return_value.open
        api.return_value = BytesIO(json.dumps(dict(items=[item, item])).encode())
        report = yt.search("crane lifting", limit=2)
        req = api.call_args.args[0]
        self.assertEqual(req.get_header("X-goog-api-key"), key)
        self.assertNotIn(key, req.full_url)
        self.assertNotIn(key, json.dumps(report))
        self.assertEqual(req.full_url.split("?")[0], "https://youtube.googleapis.com/youtube/v3/search")
        self.assertIsNone(opener.call_args.args[0].redirect_request(req, None, 302, "", {}, "https://other.test"))
        entry, = report["results"]
        self.assertEqual(entry["source"], WATCH)
        self.assertEqual(entry["origin"], "youtube")

    @patch("youtube_refs.build_opener")
    def test_api_failure_hides_credentials(self, opener):
        key = os.environ["YOUTUBE_API_KEY"] = "mock-test-secret"
        opener.return_value.open.side_effect = OSError("bad request " + key)
        report = yt.search("jumping")
        self.assertNotIn(key, json.dumps(report))
        self.assertIn("failed", report["warnings"][0])
        self.assertFalse(report["results"])

    def test_cli_and_report_preservation(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "youtube.json"
            cmd = [sys.executable, yt.__file__, "falling leaves", "--out", str(out)]
            subprocess.run(cmd, check=True)
            data = out.read_bytes()
            self.assertIn("web_query", json.loads(data))
            self.assertNotEqual(subprocess.run(cmd, capture_output=True).returncode, 0)
            self.assertEqual(out.read_bytes(), data)
