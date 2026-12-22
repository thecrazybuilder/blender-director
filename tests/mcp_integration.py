"""Opt-in check. Make the film from the MCP guide with real Blender, using only MCP messages."""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

SKILL = Path(__file__).resolve().parents[1] / "blender-director"


def check():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server = subprocess.Popen([sys.executable, "-I", str(SKILL/"scripts"/"companion.py"), str(root), "--produce"],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")

        def call(tool, **arguments):
            print(json.dumps(dict(jsonrpc="2.0", id=1, method="tools/call",
                                  params=dict(name=tool, arguments=arguments))), file=server.stdin, flush=True)
            result = json.loads(server.stdout.readline())["result"]
            item = result["content"][0]
            if result.get("isError"):
                raise RuntimeError(f"{tool}: {item['text']}")
            return base64.b64decode(item["data"]) if item["type"] == "image" else json.loads(item["text"])

        def finish(phase):
            deadline = time.monotonic()+600
            while (state := call("render_status", film="drop", wait_seconds=20))["running"]:
                if time.monotonic() > deadline:
                    raise RuntimeError("Render timed out")
            if state["phase"] != phase:
                raise RuntimeError(json.dumps(state, indent=2))
            return state

        assert call("check_setup")["ready"]
        plan, stage = re.findall(r"```(?:json|python)\n(.*?)```", call("read_guide")["text"], re.S)
        # Same scene, fewer and smaller frames.
        plan = json.loads(plan)
        first = dict(plan["shots"][0], frames=4)
        plan.update(width=128, height=72, fps=12, shots=[first, dict(first, id="s020", start=13)])
        call("create_film", folder="drop", seconds=2)
        call("write_project_file", film="drop", name="film.json", content=json.dumps(plan), replace=True)
        call("write_project_file", film="drop", name="stage.py", content=stage.replace("looks.camera(", "looks.kamera("))
        call("start_render", film="drop", width=64, max_shots=1)
        assert "kamera" in finish("failed")["error"]
        call("write_project_file", film="drop", name="stage.py", content=stage, replace=True)
        call("start_render", film="drop", width=64, max_shots=1)
        shot, = finish("paused")["latest_shots"]
        assert call("inspect_animation", path=shot["scene"])["end"] == 4
        assert call("review_frames", path=shot["movie"], frames=[1, 4])[:2] == b"\xff\xd8"
        call("start_render", film="drop", width=64)
        done = finish("exported")
        assert Path(done["project"]).is_file()
        video = next(s for s in call("video_info", path=done["movie"]) if s["codec_type"] == "video")
        assert int(video["nb_frames"]) == 8
        server.stdin.close()
        server.wait(10)
        print("Planned, fixed, rendered, reviewed and exported a two-shot film through MCP alone.")


if __name__ == "__main__":
    check()
