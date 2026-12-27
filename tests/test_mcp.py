"""The MCP server as any client sees it: both protocol eras, permissions and film production. No Blender needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "blender-director" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import studio
import media

META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
        "io.modelcontextprotocol/clientCapabilities": {}}
PRODUCTION = {"add_asset", "add_character", "create_film", "read_project_file", "write_project_file", "try_frames", "grade_like_clip", "start_render", "stop_render"}


class Server(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "films"
        self.root.mkdir()

    def send(self, *messages, produce=True, env=None):
        lines = [m if isinstance(m, str) else json.dumps(m, ensure_ascii=False) for m in messages]
        command = [sys.executable, "-I", str(SCRIPTS/"companion.py"), str(self.root), *(["--produce"] if produce else [])]
        res = subprocess.run(command, input="\n".join(lines)+"\n", capture_output=True, encoding="utf-8",
                             env=dict(os.environ, BLENDER_BIN="/missing/blender", **(env or {})), timeout=60)
        return [json.loads(line) for line in res.stdout.splitlines()]

    def call(self, name, /, *, produce=True, env=None, **arguments):
        row, = self.send(dict(jsonrpc="2.0", id=1, method="tools/call",
                              params=dict(name=name, arguments=arguments)), produce=produce, env=env)
        text = row["result"]["content"][0]["text"]
        return text if row["result"].get("isError") else json.loads(text)

    def test_older_clients_use_the_handshake(self):
        hello, tools, pong = self.send(
            dict(jsonrpc="2.0", id=1, method="initialize", params=dict(protocolVersion="2025-06-18")),
            dict(jsonrpc="2.0", method="notifications/initialized"),
            dict(jsonrpc="2.0", id=2, method="tools/list"), dict(jsonrpc="2.0", id=3, method="ping"))
        self.assertEqual(hello["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("read_guide", hello["result"]["instructions"])
        self.assertNotIn("resultType", tools["result"])
        self.assertEqual(pong["result"], {})

    def test_current_clients_are_stateless(self):
        found, tools, called, wrong = self.send(
            dict(jsonrpc="2.0", id="a", method="server/discover", params={"_meta": META}),
            dict(jsonrpc="2.0", id="b", method="tools/list", params={"_meta": META}),
            dict(jsonrpc="2.0", id="c", method="tools/call",
                 params={"_meta": META, "name": "estimate_film", "arguments": {"seconds": 10}}),
            dict(jsonrpc="2.0", id="d", method="tools/list",
                 params={"_meta": {**META, "io.modelcontextprotocol/protocolVersion": "1900-01-01"}}))
        self.assertIn("2026-07-28", found["result"]["supportedVersions"])
        for row in (found, tools, called):
            self.assertEqual(row["result"]["resultType"], "complete")
            self.assertEqual(row["result"]["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "blender-director")
        for row in (found, tools):
            self.assertIn("ttlMs", row["result"])
            self.assertIn("cacheScope", row["result"])
        self.assertEqual(wrong["error"]["code"], -32022)
        self.assertIn("2026-07-28", wrong["error"]["data"]["supported"])

    def test_protocol_errors(self):
        codes = [row["error"]["code"] for row in self.send(
            "not json", "[1]", '{"jsonrpc":"2.0","id":3}', '{"jsonrpc":"2.0","id":4,"method":"nope"}')]
        self.assertEqual(codes, [-32700, -32600, -32600, -32601])

    def test_cancelled_calls_stay_silent_and_repeated_ids_do_not(self):
        def ask(id, seconds):
            return dict(jsonrpc="2.0", id=id, method="tools/call",
                        params=dict(name="render_status", arguments=dict(film="a", wait_seconds=seconds)))
        self.call("create_film", folder="a", seconds=1)
        rows = self.send(ask("keep", 0), ask("keep", 0), dict(jsonrpc="2.0", id=5, method="ping"))
        self.assertEqual(sorted(str(r["id"]) for r in rows), ["5", "keep", "keep"])
        slow = dict(jsonrpc="2.0", id="slow", method="tools/call", params=dict(name="check_setup"))
        rows = self.send(slow, ask("drop", 0), dict(jsonrpc="2.0", method="notifications/cancelled",
                                                    params=dict(requestId="drop")))
        self.assertEqual([r["id"] for r in rows], ["slow"])

    def test_cancelled_queued_write_never_touches_the_file(self):
        self.call("create_film", folder="a")
        note = self.root/"a"/"notes.txt"
        note.write_text("original")
        # Hold the worker until the server has read through the cancellation and reached EOF.
        server = """
import sys
sys.path.insert(0, sys.argv.pop(1))
import companion
companion.setup = lambda: {"eof": companion.STOPPING.wait(10)}
companion.serve()
"""
        requests = [
            dict(jsonrpc="2.0", id=1, method="tools/call", params=dict(name="check_setup")),
            dict(jsonrpc="2.0", id=2, method="tools/call", params=dict(name="write_project_file",
                 arguments=dict(film="a", name="notes.txt", content="replacement", replace=True))),
            dict(jsonrpc="2.0", method="notifications/cancelled", params=dict(requestId=2)),
        ]
        output = subprocess.check_output([sys.executable, "-I", "-c", server, str(SCRIPTS), str(self.root), "--produce"],
                                         input="".join(json.dumps(r)+"\n" for r in requests), text=True, timeout=20)
        reply = json.loads(output)
        self.assertEqual(reply["id"], 1)
        self.assertTrue(json.loads(reply["result"]["content"][0]["text"])["eof"])
        self.assertEqual(note.read_text(), "original")

    def test_clip_analysis_respects_read_only_mode_and_preserves_edits(self):
        clip = self.root/"take.mp4"
        subprocess.run(media.command("-f", "lavfi", "-i", "color=white:s=160x90:r=12:d=1", "-c:v", "libx264", clip), check=True)
        for folder, filename in (("take-study", "plan.json"), ("take-compared", "compare.json")):
            (self.root/folder).mkdir()
            (self.root/folder/filename).write_bytes(b"edited")

        def snapshot():
            return {p: p.read_bytes() if p.is_file() else None for p in self.root.rglob("*")}

        before = snapshot()
        for produce in (False, True):
            listing, = self.send(dict(jsonrpc="2.0", id=1, method="tools/list"), produce=produce)
            hints = {t["name"]: t["annotations"]["readOnlyHint"] for t in listing["result"]["tools"]}
            for tool, args in (("study_clip", {}), ("compare_with_clip", dict(draft=str(clip)))):
                self.assertEqual(hints[tool], not produce)
                reply, = self.send(dict(jsonrpc="2.0", id=1, method="tools/call",
                                        params=dict(name=tool, arguments=dict(path=str(clip), **args))), produce=produce)
                self.assertFalse(reply["result"]["isError"], reply)
                info, image = reply["result"]["content"]
                self.assertEqual(image["mimeType"], "image/jpeg")
                data = json.loads(info["text"])
                if produce:
                    directory = Path(data["sheets"][0]).parent
                    self.assertTrue(Path(data["sheets"][0]).is_file())
                    self.assertEqual(directory.parent, self.root)
                    self.assertNotIn(directory, before)
                    self.assertTrue((directory/("compare.json" if args else "plan.json")).is_file())
                    after = snapshot()
                    self.assertEqual({p: after[p] for p in before}, before)
                else:
                    self.assertNotIn("sheets", data)
                    self.assertEqual(data["sheet_count"], 1)
                    self.assertEqual(snapshot(), before)
                if not args:
                    plan = json.loads(Path(data["plan"]).read_text()) if produce else data["plan"]
                    self.assertEqual(plan["shots"][0]["frames"], 12)

    def test_production_needs_permission(self):
        for produce in (False, True):
            row, = self.send(dict(jsonrpc="2.0", id=1, method="tools/list"), produce=produce)
            tools = {t["name"]: t for t in row["result"]["tools"]}
            self.assertEqual(PRODUCTION <= tools.keys(), produce)
            if not produce:
                self.assertFalse(PRODUCTION & tools.keys())
                self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools.values()))
        self.assertIn("--produce", self.call("create_film", produce=False, folder="x", seconds=1))
        self.assertFalse((self.root/"x").exists())

    def test_arguments_are_checked(self):
        self.assertIn("seconds", self.call("estimate_film", seconds="ten"))
        self.assertIn("typo", self.call("estimate_film", seconds=10, typo=1))
        self.assertIn("seconds", self.call("estimate_film"))

    def test_guides_are_readable_without_file_access(self):
        self.assertIn("write_project_file", self.call("read_guide")["text"])
        for topic in ("direction", "production", "looks", "studio-cast", "actors", "rigging", "example"):
            self.assertGreater(len(self.call("read_guide", topic=topic)["text"]), 500)
        self.assertIn("topic", self.call("read_guide", topic="../../README"))

    def test_finished_characters_can_be_found(self):
        found = self.call("find_characters", query="girl explorer")
        self.assertEqual(found["characters"][0]["id"], "ellie")
        self.assertIn("elder-sprite", self.call("add_character", film="x", id="nobody"))

    def test_plan_and_write_a_film(self):
        made = self.call("create_film", folder="Café/one", seconds=2, shot_seconds=1, title="Café — nuit",
                         env=dict(LC_ALL="C", PYTHONCOERCECLOCALE="0"))
        self.assertEqual((made["shots"], made["frames"]), (2, 48))
        plan = json.loads((self.root/"Café/one/film.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["title"], "Café — nuit")
        self.assertIn("exists", self.call("create_film", folder="Café/one", seconds=2))
        film = "Café/one"
        self.call("write_project_file", film=film, name="stage.py", content="# été\n")
        self.assertEqual(self.call("read_project_file", film=film, name="stage.py")["content"], "# été\n")
        self.assertIn("replace", self.call("write_project_file", film=film, name="stage.py", content="x"))
        self.call("write_project_file", film=film, name="stage.py", content="# two\n", replace=True)
        note = self.call("write_project_file", film=film, name="cast.py", content="# cast\n")
        self.assertIn("assets", note["note"])
        plan["shots"][0]["frames"] = 0
        self.assertIn("frame", self.call("write_project_file", film=film, name="film.json",
                                         content=json.dumps(plan), replace=True))
        del plan["width"]
        self.assertIn("width", self.call("write_project_file", film=film, name="film.json",
                                         content=json.dumps(plan), replace=True))
        self.assertEqual(json.loads((self.root/film/"film.json").read_text(encoding="utf-8"))["shots"][0]["frames"], 24)
        self.assertEqual([f["film"] for f in self.call("list_films")["films"]], ["Café/one"])

    def test_writes_stay_inside_the_film(self):
        self.call("create_film", folder="a", seconds=1)
        outside = self.root.parent/"outside"
        outside.mkdir()
        os.symlink(outside, self.root/"a"/"link")
        for name in ("../b.py", str(outside/"b.py"), "link/b.py", ".git/x.py", "run.sh", "scenes/s0001.json",
                     "progress/x.json", "sound.py", "bpy.py", "a\\b.py", ""):
            self.assertIsInstance(self.call("write_project_file", film="a", name=name, content="x"), str, name)
        self.assertEqual(list(outside.iterdir()), [])
        for folder in ("..", "../b", str(outside), ".", ".hidden"):
            self.assertIsInstance(self.call("create_film", folder=folder, seconds=1), str, folder)

    def test_failed_render_explains_itself(self):
        self.call("create_film", folder="a", seconds=1)
        self.assertIn("stage.py", self.call("start_render", film="a"))
        self.call("write_project_file", film="a", name="stage.py", content="def build(*a): pass\n")
        self.assertTrue(self.call("start_render", film="a")["started"])
        state = self.call("render_status", film="a", wait_seconds=30)
        self.assertEqual((state["running"], state["phase"]), (False, "failed"))
        self.assertIn("BLENDER_BIN", state["error"])
        self.assertFalse(self.call("stop_render", film="a")["stopped"])

    def test_config_is_ready_to_paste(self):
        out = subprocess.check_output([sys.executable, str(SCRIPTS/"companion.py"), str(self.root), "--produce",
                                       "--config"], text=True)
        entry = json.loads(out)["mcpServers"]["blender-director"]
        self.assertTrue(Path(entry["command"]).is_absolute() and Path(entry["args"][1]).is_file())
        self.assertEqual(entry["args"][2:], [str(self.root), "--produce"])


class Rendering(unittest.TestCase):
    """A stand-in for Blender that never finishes, to check a job outlives its chat and can be stopped."""
    @unittest.skipIf(os.name == "nt", "POSIX process groups")
    def test_survives_disconnect_and_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            slow = root/"slow-blender"
            slow.write_text("#!/bin/sh\nexec sleep 60\n")
            slow.chmod(0o755)
            film = root/"film"
            import director
            director.create(film, seconds=1)
            (film/"stage.py").write_text("def build(*a): pass\n")
            code = f"import sys;sys.path.insert(0,{str(SCRIPTS)!r});import studio;studio.start(studio.Path({str(film)!r}))"
            subprocess.run([sys.executable, "-c", code], env=dict(os.environ, BLENDER_BIN=str(slow)), check=True)
            deadline = time.monotonic()+15
            while studio.status(film)["phase"] != "building" and time.monotonic() < deadline:
                time.sleep(.1)
            self.assertTrue(studio.status(film)["running"])
            with self.assertRaisesRegex(ValueError, "already"):
                studio.start(film)
            self.assertTrue(studio.stop(film)["stopped"])
            state = studio.status(film)
            self.assertEqual((state["running"], state["phase"]), (False, "interrupted"))
            self.assertNotIn("error", state)


if __name__ == "__main__":
    unittest.main()
