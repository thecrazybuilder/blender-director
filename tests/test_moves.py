"""Finding and saving recorded movement against a stand-in server. No network or Blender needed."""
import http.server
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import director  # noqa: E402
import moves  # noqa: E402
import walker  # noqa: E402


class Server(http.server.BaseHTTPRequestHandler):
    seen, broken = [], 0

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("User-Agent")))
        data = b"<html>busy</html>" if self.path.endswith("13_01.bvh") else walker.recording(seconds=2).encode()
        if Server.broken:
            Server.broken -= 1
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class MovesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        for p in (mock.patch.object(moves, "FILES", f"http://127.0.0.1:{cls.server.server_port}/{{0:03d}}/{{1}}.bvh"), mock.patch.object(moves.time, "sleep")):
            p.start()
            cls.addClassCleanup(p.stop)
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.film = Path(temp.name).resolve()/"film"
        director.create(self.film, seconds=1, shot=1)
        Server.seen.clear()

    def test_plain_words_find_the_right_recordings(self):
        first = lambda q, **k: moves.search(q, **k)["moves"][0]
        for query, word in (("running", "run"), ("sit down on a chair", "sit"), ("sneak", "sneak"), ("sword fight", "sword"), ("fall down", "fall"),
                            ("salsa", "salsa"), ("sad walk", "sad"), ("cartwheel", "cartwheel"), ("pick up a box", "box")):
            self.assertIn(word, first(query)["about"].lower(), query)
        self.assertIn("scare", first("frightened scared")["about"].lower())
        self.assertGreaterEqual(min(m["seconds"] for m in moves.search("walk", seconds=20)["moves"]), 20)
        self.assertEqual(moves.search("zzgrblx")["moves"], [])
        with self.assertRaisesRegex(ValueError, "few words"):
            moves.search("the")

    def test_repeated_takes_share_one_row(self):
        rows = moves.search("walk", limit=40)["moves"]
        self.assertEqual(len(rows), len({(r["about"].lower(), r.get("session")) for r in rows}))
        self.assertTrue(any(r.get("more_takes") for r in rows))

    def test_saves_once_with_a_picture_and_the_credit(self):
        Server.broken = 1                               # The first try fails.
        answer = moves.add(self.film, "16_35")
        self.assertEqual([p for p, _ in Server.seen], ["/016/16_35.bvh"]*2)
        self.assertEqual({agent for _, agent in Server.seen}, {moves.AGENT})
        self.assertTrue(Path(answer["picture"]).read_bytes().startswith(b"\xff\xd8"))
        self.assertIn("CMU", answer["credit"])
        moves.add(self.film, "16_35")
        self.assertEqual(len(Server.seen), 2)
        self.assertEqual(moves.paths(self.film), ["assets/moves/16_35.bvh", "assets/moves/16_35.json"])
        self.assertEqual([s["id"] for s in moves.saved(self.film)], ["16_35"])

    def test_refuses_what_is_not_a_recording(self):
        with self.assertRaisesRegex(ValueError, "something else"):
            moves.add(self.film, "13_01")
        self.assertEqual(moves.paths(self.film), [])
        for wrong in ("../x", "999_99"):
            with self.assertRaisesRegex(ValueError, "search results"):
                moves.add(self.film, wrong)

    def test_only_shots_that_use_a_recording_are_made_again(self):
        stage = self.film/"stage.py"
        stage.write_text("def build(scene, shot, film):\n    pass\n")
        film = json.loads((self.film/"film.json").read_text())
        shot = film["shots"][0]
        before = director.recipe(self.film, film, shot)
        moves.add(self.film, "16_35")
        self.assertEqual(director.recipe(self.film, film, shot), before)
        stage.write_text(stage.read_text()+"\n# 16_35\n")
        self.assertIn("moves/16_35", dict(director.downloads(self.film, film, shot)))


if __name__ == "__main__":
    unittest.main()
