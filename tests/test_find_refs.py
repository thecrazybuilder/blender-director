"""Offline reference discovery checks. No live requests or media downloads."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import find_refs as refs


def page(title, mime, index=1):
    info = dict(descriptionurl="https://commons.wikimedia.org/wiki/File:" + title,
                url="https://upload.wikimedia.org/wikipedia/commons/a/b/" + title + "?utm_source=commons",
                size=260262, mime=mime, duration=4.2, extmetadata={
                    "Artist": {"value": '<a href="#">Ada &amp; Ben</a>'},
                    "LicenseShortName": {"value": "CC BY 4.0"},
                    "LicenseUrl": {"value": "https://creativecommons.org/licenses/by/4.0/"}})
    return dict(title="File:" + title, index=index, imageinfo=[info])


def response(*pages):
    return BytesIO(json.dumps(dict(query=dict(pages=pages))).encode())


class ReferenceSearch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "private_library"
        self.root.mkdir()

    def test_local_mixed_media_and_limits(self):
        for part in ("Fox/runSide.webm", "Fox run.jpg", "Runner/armLift.BVH",
                     "PistonStroke.glb", "fox run.py", "Fox/turn.gif"):
            f = self.root / part
            f.parent.mkdir(exist_ok=True)
            f.touch()
        with patch.object(refs, "urlopen") as api:
            q = refs.search("fox run", roots=[self.root, self.root])
            self.assertEqual([r["kind"] for r in q["results"]], ["video", "animation", "still"])
            self.assertEqual(q["results"][0]["source"], str(self.root / "Fox/runSide.webm"))
            self.assertIsNone(q["results"][0]["license"])
            self.assertEqual(refs.search("piston stroke", roots=self.root)["results"][0]["kind"], "animation")
            self.assertEqual(refs.search("arm lift", roots=self.root)["results"][0]["kind"], "mocap")
            self.assertEqual(refs.search("fox", roots=self.root, limit=1)["results"], q["results"][:1])
            self.assertEqual(refs.search("dragon", roots=self.root)["results"], [])
            api.assert_not_called()

    def test_hidden_dirs_symlinks_and_traversal_bound(self):
        (self.root / ".hidden").mkdir()
        (self.root / ".hidden/run.mp4").touch()
        (self.root / ".run.mov").touch()
        (self.root / "run.mp4").symlink_to(self.root / ".run.mov")
        (self.root / "run").symlink_to(self.root)
        self.assertFalse(refs.search("run", roots=self.root)["results"])
        for folder in (Path.home(), self.root / ".hidden", self.root / "run", Path.cwd().anchor):
            with self.assertRaises(ValueError):
                refs.search("run", roots=[folder])
        with patch.object(refs, "MAX_ENTRIES", 2):
            self.assertTrue(refs.search("run", roots=[self.root])["warnings"])

    def test_youtube_is_first_public_source(self):
        with patch.dict("os.environ", {"YOUTUBE_API_KEY":""}), patch.object(refs,"urlopen") as wiki:
            r = refs.search("turn and wave", online=True)
            self.assertIn("site:youtube.com/watch", r["web_query"])
            self.assertEqual(r["results"], [])
            wiki.assert_not_called()
        with self.assertRaises(ValueError):
            refs.search("clock", roots=self.root, urls=["https://youtu.be/abcdefghijk"])
        with patch("youtube_refs._read", return_value={"title":"Escapement", "author_name":"Maker"}):
            r = refs.search("clock", online=True, urls=["https://youtu.be/abcdefghijk?t=18"])
            self.assertEqual(r["results"][0]["start_seconds"],18)

    def test_request_and_provenance(self):
        query = "horse gallop"
        with patch.object(refs, "urlopen", return_value=response(page("Horse.webm", "video/webm"))) as api:
            result = refs.search(query, roots=[self.root], online=True, provider="commons")
        api.assert_called_once()
        req = api.call_args.args[0]
        url = urlsplit(req.full_url)
        self.assertEqual(url.netloc, "commons.wikimedia.org")
        self.assertEqual(parse_qs(url.query)["gsrsearch"], [query + " filetype:video"])
        self.assertNotIn(self.root.name, req.full_url)
        self.assertIsNone(req.data)
        self.assertIn("BlenderDirector", req.get_header("User-agent"))
        item, = result["results"]
        self.assertEqual(item["creator"], "Ada & Ben")
        self.assertEqual(item["license"], "CC BY 4.0")
        self.assertEqual(item["duration"], 4.2)
        self.assertEqual(item["source"], "https://commons.wikimedia.org/wiki/File:Horse.webm")
        self.assertTrue(item["media_url"].endswith("Horse.webm?utm_source=commons"))

    def test_fallback_formats_and_untrusted_urls(self):
        bad = page("Drip.webm", "video/webm")
        bad["imageinfo"][0]["url"] = "https://upload.wikimedia.org.example.org/untrusted"
        good = page("Ripple.gif", "image/gif", 3)
        good["imageinfo"][0].pop("extmetadata")
        hits = response(bad, page("Ripple.jpg", "image/jpeg", 2), good)
        with patch.object(refs, "urlopen", side_effect=[response(), hits]) as api:
            report = refs.search("ripple", online=True, provider="commons")
        self.assertEqual(api.call_count, 2)
        self.assertEqual([r["title"] for r in report["results"]], ["Ripple.gif", "Ripple.jpg"])
        self.assertIsNone(report["results"][0]["license"])

    def test_online_failure_preserves_local_candidates(self):
        (self.root / "wind.mov").touch()
        for code, failure in [("429", HTTPError(refs.API, 429, "Slow down", {}, None)),
                              ("busy", BytesIO(b'{"error":{"code":"busy"}}'))]:
            with patch.object(refs, "urlopen", side_effect=[failure]) as api:
                result = refs.search("wind", roots=self.root, online=True, provider="commons")
            api.assert_called_once()
            self.assertEqual(result["results"][0]["origin"], "local")
            self.assertIn(code, result["warnings"][0])

    @patch.object(refs.time, "sleep")
    def test_transient_retry_is_bounded(self, sleep):
        for failure in (HTTPError(refs.API, 503, "Later", {}, None), TimeoutError(),
                        BytesIO(b"not json"), BytesIO(b'{"error":{"code":"maxlag"}}'),
                        BytesIO(b'{"error":{"code":"cirrussearch-too-busy-error"}}')):
            success = response(page("Wind.webm", "video/webm"))
            with patch.object(refs, "urlopen", side_effect=[failure, success]) as api:
                result = refs.search("wind", online=True, provider="commons")
            self.assertEqual(api.call_count, 2)
            self.assertEqual(result["results"][0]["title"], "Wind.webm")
        sleep.assert_called_with(5)
        with patch.object(refs, "urlopen", side_effect=TimeoutError) as api:
            result = refs.search("wind", online=True, provider="commons")
        self.assertEqual(api.call_count, 2)
        self.assertIn("TimeoutError", result["warnings"][0])

    def test_file_page_resolves_when_search_is_unavailable(self):
        title = "File:Clock swing (under load).webm"
        with patch.object(refs, "urlopen", return_value=response(page(title[5:], "video/webm"))) as api:
            result = refs.search(title, online=True, provider="commons")
        params = parse_qs(urlsplit(api.call_args.args[0].full_url).query)
        self.assertEqual(params["titles"], [title])
        self.assertNotIn("gsrsearch", params)
        self.assertEqual(len(result["results"]), 1)
        with self.assertRaises(ValueError):
            refs.search("File:../../private.mov", online=True, provider="commons")

    def test_require_explicit_source_and_public_terms(self):
        with patch.object(refs, "urlopen") as api:
            for query in ("", "/private/project", "move.mov", "person@domain", "a"*121):
                with self.assertRaises(ValueError):
                    refs.search(query, online=True, provider="commons")
            for kwargs in ({}, {"online": "false"}, {"online": True, "limit": 0}):
                with self.assertRaises(ValueError):
                    refs.search("turn", **kwargs)
            api.assert_not_called()

    def test_cli_preserves_prior_report(self):
        out = self.root / "report.json"
        (self.root / "waves.mp4").touch()
        argv = [sys.executable, refs.__file__, "waves", "--root", str(self.root), "--out", str(out)]
        subprocess.run(argv, check=True)
        self.assertEqual(json.loads(out.read_text())["results"][0]["kind"], "video")
        first = out.read_bytes()
        self.assertNotEqual(subprocess.run(argv, capture_output=True).returncode, 0)
        self.assertEqual(out.read_bytes(), first)
