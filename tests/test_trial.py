"""Exercise the automatic renderer comparison without depending on real render speeds."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"blender-director"/"scripts"))
import trial


class RendererTiming(unittest.TestCase):
    def test_slow_eevee_measures_cycles_with_and_without_cloth(self):
        for worked in (0, 2):
            with self.subTest(cloth=bool(worked)), tempfile.TemporaryDirectory() as folder:
                render = SimpleNamespace(resolution_x=160, resolution_y=90,
                                         engine="BLENDER_EEVEE", image_settings=SimpleNamespace())
                scene = SimpleNamespace(frame_start=1, render=render, frame_set=mock.Mock())
                bpy = SimpleNamespace(context=SimpleNamespace(scene=scene), ops=mock.Mock())
                looks = SimpleNamespace(works_in_cycles=lambda s: True,
                                        engine=lambda s, e: setattr(s.render, "engine", e.upper()))
                fabric = mock.Mock()
                fabric.ready.side_effect = [(1, worked), (1, worked), (1, 0)]
                modules = dict(bpy=bpy, looks=looks, faults=SimpleNamespace(inspect=lambda *a: []), fabric=fabric)
                # Each draw times cloth first and rendering second. Warm up Cycles before measuring it.
                clock = mock.Mock()
                clock.time.side_effect = [0, 2, 2, 7, 7, 9, 9, 12, 12, 12, 12, 13]
                with mock.patch.dict(sys.modules, modules), mock.patch.object(trial, "time", clock):
                    trial._inside(dict(frames=[1], engine=None, final=True, width=160, style="clay", out=folder))
                result = json.loads((Path(folder)/"result.json").read_text())
                cloth_seconds = 1 if worked else 0
                self.assertEqual(result["seconds"], 5+cloth_seconds)
                self.assertEqual(result["cycles"], 1+cloth_seconds)
                self.assertEqual(fabric.ready.call_args_list[1].args[-1], 0)


if __name__ == "__main__":
    unittest.main()
