"""Run with unittest or Blender -b --factory-startup --python-exit-code 1 -P this_file."""
import math
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'blender-director'/'scripts'))
from acting_detail import Cue, Take


def conversation(scale=1):
    return Take([
        Cue(1*scale),
        Cue(12*scale, 'curious', .80, .12, 'offer'),
        Cue(43*scale, 'skeptical', .50, -.08, 'shake'),
        Cue(65*scale, 'concerned', -.64, -.24, 'shrug'),
        Cue(94*scale, 'warm', -.27, .06, 'nod'),
    ], seed=18, fps=24*scale, yaw=.45, blinks=(34*scale, 80*scale))


class DetailTests(unittest.TestCase):
    def test_eyes_lead_head_then_chest(self):
        take = Take([Cue(1), Cue(24, 'curious', .88)], blinks=[])
        early, expression = take.sample(26)
        middle, _ = take.sample(32)
        late, rested = take.sample(50)
        self.assertGreater(expression['gaze_x'], .8)
        self.assertLess(abs(early['look'][0]), .04)
        self.assertGreater(middle['look'][0], 1.)
        self.assertEqual(early['twist'], 0)
        self.assertLess(middle['twist'], late['twist']*.3)
        self.assertLess(rested['gaze_x'], expression['gaze_x'])
        self.assertGreater(rested['left'], rested['right'])
        self.assertGreater(late['hips'][0], early['hips'][0]+.015)

    def test_wrist_follows_shoulder(self):
        for side, index in (('right', 1), ('left', 0)):
            take = Take([Cue(1), Cue(24, gesture='offer')], side=side)
            poses = [take.sample(f)[0] for f in range(24, 60)]
            finger = side + '_hand'
            shoulder = min(range(len(poses)), key=lambda i: poses[i]['shoulders'][index][1])
            wrist = max(range(len(poses)), key=lambda i: poses[i][finger][2])
            self.assertGreaterEqual(wrist-shoulder, 3)
            self.assertGreater(poses[wrist][finger][2]-poses[0][finger][2], .40)
            self.assertLess(poses[wrist]['curl'][index], .22)
            self.assertAlmostEqual(poses[-1][finger][2], poses[0][finger][2], delta=.02)

    def test_stable_across_frame_rates_and_out_of_order_sampling(self):
        a, b = conversation(), conversation(2)
        for f in range(120, 0, -1):
            self.assertEqual(a.sample(f), b.sample(f*2))
        hour = Take([Cue(1), Cue(86395, 'surprised')], seed=73)
        last = hour.sample(86400)
        hour.sample(10)
        self.assertEqual(last, hour.sample(86400))
        self.assertNotEqual(last, Take(hour.cues, seed=9).sample(86400))

    def test_blinks_close_and_do_not_touch_speech(self):
        take = conversation()
        for f in (34, 80):
            pose, face = take.sample(f)
            self.assertEqual(pose['blink'], 1)
            self.assertEqual((face['gaze_x'], face['gaze_z']), (0, 0))
            self.assertTrue(set(face).isdisjoint({'jaw', 'wide', 'round'}))
            self.assertGreater(take.sample(f+1)[0]['blink'], take.sample(f-1)[0]['blink'])
        auto = Take([Cue(1)], seed=98)
        centers = [f for f in range(1, 481) if auto.sample(f)[0]['blink'] == 1]
        self.assertTrue(4 <= len(centers) <= 6)
        self.assertTrue(all(b-a > 40 for a, b in zip(centers, centers[1:])))

    def test_dense_cues_keep_controls_in_range_and_feet_fixed(self):
        take = Take([Cue(i+1, ('angry','surprised')[i%2], (-1)**i*1.15, -.45,
                         ('offer','shrug','nod','shake')[i%4]) for i in range(40)])
        rest = take.sample(1)[0]
        for f in range(1, 80):
            pose, face = take.sample(f)
            for k in ('left_foot', 'right_foot', 'foot_yaws'):
                self.assertEqual(pose[k], rest[k])
            self.assertTrue(all(0 <= x <= 1 for x in pose['curl']))
            self.assertTrue(all(-1 <= x <= 1 for x in face.values()))
            self.assertTrue(0 <= face['furrow'] <= 1 and 0 <= face['frown'] <= 1)

    def test_bake_matches_single_take_across_files(self):
        frames = {}
        face = SimpleNamespace(key=lambda f, **v: frames[f].append(v))
        scene = SimpleNamespace(frame_start=1, frame_end=12,
                                render=SimpleNamespace(fps=24, fps_base=1))
        actor = SimpleNamespace(scene=scene, pose=lambda f, **v: frames.update({f:[v]}),
                                finish=lambda: None)
        take = conversation()
        self.assertIs(take.bake(actor, face, offset=64), face)
        self.assertEqual([tuple(frames[i]) for i in range(1,13)],
                         [take.sample(i) for i in range(65,77)])
        scene.render.fps = 30
        with self.assertRaises(ValueError):
            take.bake(actor, face)

    def test_reject_bad_inputs(self):
        for fn in (lambda: Take([]), lambda: Take([Cue(1), Cue(1)]),
                   lambda: Cue(1, gesture='unknown'), lambda: Cue(1, turn=math.nan),
                   lambda: Take([Cue(1)], blinks=[14, 10]),
                   lambda: Take([Cue(1)], fps=0)):
            with self.assertRaises(ValueError):
                fn()


if __name__ == '__main__' and 'bpy' in sys.modules:
    import bpy
    import actors
    import lids

    class BlenderBake(unittest.TestCase):
        def test_animated_rig(self):
            scene = bpy.context.scene
            scene.frame_start, scene.frame_end = 1, 120
            scene.render.fps, scene.render.fps_base = 24, 1
            human = actors.Human('Detail check', scene)
            face = conversation().bake(human)
            self.assertEqual(human.clamps, [])
            # The first reopening frame remains below the lid threshold.
            self.assertEqual(lids.close(human.rig, human.body, scene), [34, 35, 80, 81])
            feet = {}
            drift = 0.
            shoulder = []
            for f in range(1, 121):
                scene.frame_set(f)
                bones = human.rig.pose.bones
                for side in ('L', 'R'):
                    pos = bones['foot.'+side].head.copy()
                    drift = max(drift, (pos-feet.setdefault(side, pos)).length)
                arm = bones['chest'].matrix.inverted() @ bones['upper_arm.R'].head
                shoulder.append(arm.y)
                self.assertEqual(face.keys['jaw'].value, 0)
            travel = max(shoulder) - min(shoulder)
            print(f'120 frames. Foot drift {1000*drift:.6f} mm, shoulder range {1000*travel:.2f} mm')
            self.assertLess(drift, .00001)
            self.assertGreater(travel, .030)


if __name__ == '__main__':
    result = unittest.main(argv=[sys.argv[0]], exit=False)
    if not result.result.wasSuccessful():
        raise RuntimeError('Acting checks failed')
