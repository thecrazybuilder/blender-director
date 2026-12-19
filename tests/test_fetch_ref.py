"""Offline selection and transfer checks. Every network request uses a fake opener."""
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "blender-director" / "scripts"))
import fetch_ref


def response(body, media_type="video/webm"):
    data = BytesIO(body)
    data.headers = Message()
    data.headers["Content-Type"] = media_type
    return data


class FetchReference(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / "study"
        self.media = "https://upload.wikimedia.org/wikipedia/commons/b/b2/Caf%C3%A9_walk.webm"
        self.body = b"synthetic transfer data" * 12000  # Larger than a single read.
        self.row = dict(title="Café walk.webm", origin="commons", kind="video",
                        source="https://commons.wikimedia.org/wiki/File:Caf%C3%A9_walk.webm",
                        media_url=self.media+"?utm_source=commons#clip", size=len(self.body),
                        license="CC BY 4.0", creator="Test artist", mime="video/webm")
        stub = patch.object(fetch_ref, "build_opener")
        self.opener = stub.start()
        self.addCleanup(stub.stop)

    def test_selected_original_and_receipt(self):
        selection = self.root / "matches.json"
        selection.write_text(json.dumps({"results": [{"origin": "local"}, self.row]}))
        self.opener.return_value.open.return_value = response(self.body)
        args = ["fetch_ref.py", str(selection), "--pick", "2", "--out", str(self.dest)]
        with patch.object(sys, "argv", args), redirect_stdout(StringIO()) as output:
            fetch_ref.main()
        request = self.opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, self.media)
        self.assertIsNone(request.data)
        self.assertIn("BlenderDirector", request.get_header("User-agent"))
        clip = self.dest / "source.webm"
        self.assertEqual(Path(output.getvalue().strip()), clip)
        self.assertEqual(clip.read_bytes(), self.body)
        receipt = json.loads((self.dest / "source.json").read_text())
        self.assertEqual(receipt["sha256"], hashlib.sha256(self.body).hexdigest())
        self.assertEqual(receipt["file"], clip.name)
        for key in ("source", "title", "license", "creator"):
            self.assertEqual(receipt[key], self.row[key])

    def test_selection_errors_do_not_request_any_file(self):
        selection = self.root / "matches.json"
        selection.write_text(json.dumps({"results": [None, self.row | {"source": 1}]}))
        for pick in (0, 1, 2, 3):
            args = ["fetch_ref.py", str(selection), "--pick", str(pick), "--out", str(self.dest)]
            with self.subTest(pick=pick), patch.object(sys, "argv", args), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as err:
                    fetch_ref.main()
                self.assertEqual(err.exception.code, 2)
        self.opener.assert_not_called()

    def test_validate_candidate_before_connection(self):
        for changes in (
            {"origin": "local"}, {"license": None}, {"kind": "still"}, {"size": True},
            {"size": 0}, {"size": 1024**2 + 1}, {"title": "Other.webm"},
            {"source": "https://commons.wikimedia.org/wiki/File:Other.webm"},
            {"media_url": self.media.replace("https:", "http:")},
            {"media_url": self.media.replace(".org/", ".org.example.org/")},
            {"media_url": self.media.replace("/b/b2/", "/thumb/b/b2/")},
            {"media_url": self.media.replace("/b/b2/", "/b/b2/%2F")},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                fetch_ref.fetch(self.row | changes, self.dest, max_mib=1)
        for cap in (0, 513, True):
            with self.assertRaises(ValueError):
                fetch_ref.fetch(self.row, self.dest, max_mib=cap)
        self.opener.assert_not_called()

    def test_redirect_handler_rejects_second_request(self):
        def opener(handler):
            client = Mock()
            client.open.side_effect = lambda request, timeout: handler.redirect_request(
                request, None, 302, "Found", {}, "https://example.org/other.webm")
            return client
        self.opener.side_effect = opener
        with self.assertRaisesRegex(ValueError, "redirect"):
            fetch_ref.fetch(self.row, self.dest)
        self.assertFalse(self.dest.exists())

    def test_incomplete_different_or_mislabeled_content_leaves_no_files(self):
        for body, mime in ((self.body[:-1], "video/webm"), (self.body+b"!", "video/webm"),
                           (self.body, "text/html"), (self.body, "image/gif")):
            self.opener.return_value.open.return_value = response(body, mime)
            with self.subTest(size=len(body), mime=mime), self.assertRaises(ValueError):
                fetch_ref.fetch(self.row, self.dest)
            self.assertEqual(list(self.root.iterdir()), [])

    def test_both_ogg_types_accepted(self):
        for mime, ext in (("application/ogg", "ogg"), ("video/ogg", "ogv")):
            row = {k: v.replace("webm", ext) if isinstance(v, str) else v for k, v in self.row.items()}
            row["mime"] = mime
            self.opener.return_value.open.return_value = response(self.body, mime)
            clip = fetch_ref.fetch(row, self.root / ext)
            self.assertEqual(clip.suffix, "." + ext)

    def test_existing_folder_and_broken_symlink_untouched(self):
        self.dest.mkdir()
        existing = self.dest / "source.webm"
        existing.write_bytes(b"keep")
        link = self.root / "link"
        link.symlink_to(self.root / "missing")
        for dest in (self.dest, link):
            with self.assertRaises(FileExistsError):
                fetch_ref.fetch(self.row, dest)
        self.assertEqual(existing.read_bytes(), b"keep")
        self.assertTrue(link.is_symlink())
        self.opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
