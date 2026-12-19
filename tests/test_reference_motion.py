"""Motion geometry, reliability and the companion's read-only discovery interface."""
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "blender-director" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from reference_motion import Guide, Timing


def study():
    return {"space":"image", "samples":[
        {"t":0, "points":{"crane":[20,80],"box":[40,80],"wall":[2,2]}},
        {"t":.25, "points":{"crane":[25,80],"box":[25,60],"wall":[7,2]}},
        {"t":1, "points":{"crane":[30,80],"box":[50,80],"wall":[12,2]}}]}


class Motion(unittest.TestCase):
    def test_observed_events_and_stylized_pacing(self):
        beats = {"poise":2., "push":2.25, "air":2.375, "land":2.75}
        clock = Timing(beats, fps=24, anchor="push", frame=42, speed=.5)
        self.assertEqual(clock.frames, {"poise":30,"push":42,"air":48,"land":66})
        self.assertEqual([clock.progress(f,"poise","push") for f in [1,36,65]], [0,.5,1])
        report = clock.compare({"poise":29,"push":42,"land":69})
        self.assertEqual(report["failed"], ["air","land"])
        self.assertEqual(report["lag_frames"]["land"],3)
        self.assertIsNone(report["lag_frames"]["air"])
        with self.assertRaises(ValueError):
            clock.progress(2,"land","poise")
        with self.assertRaises(ValueError):
            Timing(beats, fps=24, anchor="missing", frame=1)

    def test_retime_mirror_and_pan(self):
        g = Guide(study(), fps=48, start=101, speed=.5, scale=.02, axes="YZ",
                  mirror=True, stabilize="wall")
        self.assertEqual(g.end, 197)
        self.assertEqual(g.frame(.25), 125)
        self.assertEqual(g.offset("crane", 125), (0,0,0))
        self.assertEqual(g.place("box", 125, (2,1,0)), (2,1.4,.4))
        self.assertEqual(g.offset("box", 161, gain=.5), (0,.1,.1))
        self.assertAlmostEqual(g.turn("crane","box",125), -math.pi/2)
        self.assertEqual(g.offset("box", 197), (0,0,0))
        self.assertEqual(g.offset("box", 125, relative_to="crane"), (0,.4,.4))

    def test_volume_and_custom_axes(self):
        data = {"space":"world","samples":[{"t":0,"points":{"fin":[1,2,3]}},
                                           {"t":.5,"points":{"fin":[3,1,4]}}]}
        g = Guide(data, fps=10, axes="ZYX")
        self.assertEqual(g.place("fin",6,(0,1,2)), (1,0,4))

    def test_measured_lag_and_missing_motion(self):
        g = Guide(study(), fps=4, scale=.01, stabilize="wall")
        take = [(f,{"box":g.place("box",f,(2,0,2)), "crane":(9,f,4)}) for f in range(1,6)]
        self.assertFalse(g.compare(take, tolerance=.001)["failed"])
        lagged = [(f, take[max(0,f-2)][1]) for f in range(1,6)]
        report = g.compare(lagged, tolerance=.01)
        self.assertEqual(report["failed"], ["box"])
        self.assertEqual(report["landmarks"]["box"]["peak_lag_frames"], 1)
        self.assertEqual(report["landmarks"]["box"]["frame"], 2)
        self.assertIsNone(report["landmarks"]["crane"]["peak_lag_frames"])
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)
        self.assertFalse(g.compare(take, tolerance=.001, gains={"box":1})["failed"])

    def test_no_guessing_across_loss(self):
        data = study()
        del data["samples"][1]["points"]["box"]
        g = Guide(data)
        for f in (2,7,25):
            with self.assertRaisesRegex(ValueError, "reseed"):
                g.place("box",f,(0,0,0))
        self.assertEqual(g.offset("wall",25),(10,0,0))

    def test_bad_data_and_out_of_range(self):
        for kwargs in (dict(axes="XX"),dict(fps=0),dict(scale=float("nan")),dict(speed=-1),dict(mirror=1)):
            with self.assertRaises(ValueError):
                Guide(study(), **kwargs)
        for bad in (dict(t=0, points={}),dict(t=.5,points={"box":[1,2,3]}),
                    dict(t=.5,points={"box":[1,float("inf")]})):
            data = study()
            data["samples"][1] = bad
            with self.assertRaises(ValueError):
                Guide(data)
        g = Guide(study())
        for f in (0,25.01):
            with self.assertRaises(ValueError):
                g.offset("box",f)
        with self.assertRaises(ValueError):
            g.turn("box","box",3)


class Companion(unittest.TestCase):
    def test_local_search_and_workspace_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            refs = root/"refs"
            refs.mkdir()
            (refs/"fox jumping.bvh").touch()
            def call(where):
                return dict(jsonrpc="2.0",id=1,method="tools/call",params={
                    "name":"find_motion_references","arguments":{"path":str(where),"query":"fox"}})
            requests = [dict(id=0,method="tools/list"),call(refs),call(root),call(root.parent)]
            response = subprocess.check_output([sys.executable,"-I",str(SCRIPTS/"companion.py"),str(root)],
                text=True, input="".join(json.dumps(r)+"\n" for r in requests))
            tools, ok, wide, outside = [json.loads(row)["result"] for row in response.splitlines()]
            tool = next(t for t in tools["tools"] if t["name"]=="find_motion_references")
            self.assertTrue(tool["annotations"]["openWorldHint"])
            self.assertTrue(tool["annotations"]["readOnlyHint"])
            self.assertEqual(json.loads(ok["content"][0]["text"])["results"][0]["kind"],"mocap")
            self.assertTrue(wide["isError"] and outside["isError"])
