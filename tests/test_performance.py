"""Unit tests. Run this file under Blender -b --factory-startup -P for a rig check."""
from math import dist, exp, pi
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'blender-director'/'scripts'))
from acting_detail import Cue, Take
from performance import Beat, Impact, Performance, review_motion


class PerformanceTests(unittest.TestCase):
    def test_yield_eases_in_holds_then_releases(self):
        track = Performance([Beat(24, 'yield', hold=.6)])
        take = Take([Cue(1)], performance=track, blinks=[])
        base = Take([Cue(1)], blinks=[])
        for frame in (1, 24, 80):
            self.assertEqual(take.sample(frame), base.sample(frame))
        head, _ = take.sample(25)
        self.assertGreater(head['head_nod'], 0)
        self.assertEqual(head['hips'], base.sample(25)[0]['hips'])
        for frame in (43, 52):
            pose, face = take.sample(frame)
            original, rest = base.sample(frame)
            self.assertEqual(face, rest)
            self.assertGreater(original['hips'][2]-pose['hips'][2], .055)
            for i, side in enumerate(('left', 'right')):
                self.assertLess(pose['shoulders'][i][2], original['shoulders'][i][2]-.012)
                self.assertLess(pose[side+'_hand'][2], original[side+'_hand'][2]-.05)
                self.assertEqual(pose[side+'_foot'], original[side+'_foot'])

    def test_local_lateral_weight_and_world_hand_lock(self):
        base = dict(yaw=pi/2, left_hand=(.31, .22, 1.16), right_hand=(.35, -.2, 1.13))
        track = Performance([Beat(1, 'listen', hold=.3)])
        pose = track.apply(base, 15, 24, pinned=('left',))
        self.assertEqual(pose['left_hand'], base['left_hand'])
        self.assertNotEqual(pose['right_hand'], base['right_hand'])
        self.assertNotIn('hips', base)
        # A quarter-turn stance has anatomical left along world +Y.
        self.assertAlmostEqual(pose['hips'][1], .03)
        self.assertAlmostEqual(pose['left_foot'][1], .124)
        self.assertAlmostEqual(pose['right_foot'][1], -.124)
        self.assertAlmostEqual(pose['left_foot'][0], 0.)

    def test_impact_profiles_and_offsets(self):
        arrival = 20
        def trace(intent):
            track = Performance([Beat(arrival, intent)])
            self.assertEqual(track.apply({}, arrival, 48), {})
            self.assertEqual(track.apply({}, arrival+96, 48), {})
            poses = [track.apply({}, f, 48) for f in range(arrival+1, arrival+24)]
            for pose in poses:
                self.assertEqual(pose['left_foot'], (.124, 0., 0.))
            return [p['hips'][2] for p in poses]
        catch, glance, landing = map(trace, ('catch', 'deflect', 'land'))
        self.assertLess(min(landing), min(catch))
        self.assertLess(min(catch), min(glance)-.05)
        self.assertGreater(catch.index(min(catch)), glance.index(min(glance)))
        lift = Performance([Beat(1, 'lift')])
        self.assertLess(lift.apply({}, 4, 24)['hips'][2], .91)
        self.assertGreater(lift.apply({}, 14, 24)['hips'][2], .91)

    def test_seekable_across_hour_and_frame_rates(self):
        def timeline(n):
            beats = [Beat(86412*n, 'deflect', side='right'), Beat(1*n, 'listen'),
                     Beat(86400*n, 'brace', stretch=1.35)]
            return Take([Cue(n)], performance=Performance(beats), fps=24*n)
        a,b = timeline(1),timeline(2)
        for f in (86414, 86401, 15, 86000, 86417, 86414):
            self.assertEqual(a.sample(f), b.sample(f*2))
        self.assertEqual(a.sample(3600), Take([Cue(1)]).sample(3600))

    def test_reaction_to_impulse(self):
        # Critical damping has a closed form: x(t) = (J/m) t exp(-omega t).
        jolt = Impact(12, (0, 0, -2), 4, frequency=1, damping=1)
        self.assertEqual(jolt.sample(11, 24), (0,0,0))
        self.assertEqual(jolt.sample(12, 24), (0,0,0))
        self.assertAlmostEqual(jolt.sample(18, 24)[2], -.5*.25*exp(-.5*pi))
        self.assertEqual(jolt.sample(120, 24), (0,0,0))
        heavy = Impact(12, (0, 0, -2), 8, frequency=1, damping=1)
        self.assertAlmostEqual(jolt.sample(18, 24)[2], 2*heavy.sample(24, 48)[2])
        elastic = Impact(1, (1,0,0), 1, frequency=2., damping=.3)
        self.assertLess(elastic.sample(9,24)[0], 0)

    def test_contact_direction_and_mass(self):
        # A sideways component does not add a normal impulse.
        obj = Impact.from_contact(12, (9,0,3), (0,0,-2), 2, other_mass=2, restitution=1.)
        self.assertEqual(obj.impulse, (0,0,-6))
        fixed = Impact.from_contact(12, (0,0,3), (0,0,-1), 2, restitution=1.)
        self.assertEqual(fixed.impulse, (0,0,-12))
        for v in ((0,0,-1), (7,0,0)):
            self.assertEqual(Impact.from_contact(12, v, (0,0,-1), 2).impulse, (0,0,0))

    def test_directional_review_and_recovery(self):
        samples = [(4,{'root':(0,0,1), 'head':(0,0,1.5)}),
                   (9,{'root':(0,0,.9), 'head':(0,0,1.55)}),
                   (11,{'root':(0,0,1), 'head':(0,0,1.6)})]
        report = review_motion(samples, (0,0,-4))
        self.assertEqual(report['range'], [4,11])
        self.assertEqual(report['landmarks']['head']['status'], 'opposite')
        self.assertEqual(report['landmarks']['root']['status'], 'too_little')
        self.assertEqual(report['landmarks']['root']['peak_frame'], 9)
        self.assertEqual(report['failed'], ['root','head'])
        self.assertEqual(json.loads(json.dumps(report, allow_nan=False)), report)
        self.assertEqual(review_motion(samples, measure='peak')['failed'], ['head'])
        self.assertEqual(review_motion(samples, direction=(0,0,1))['failed'], ['root'])

    def test_reject_invalid_inputs(self):
        for call in (lambda: Impact(0,(1,0,0),0),
                     lambda: Impact(0,(1,0,0),1, damping=0),
                     lambda: Impact.from_contact(1,(0,0,0),(0,0,0),1),
                     lambda: Beat(1, 'deflect', hold=1),
                     lambda: Beat(1, 'unknown'),
                     lambda: Beat(1, 'listen', stretch=0),
                     lambda: Performance([]).apply({},1,24,pinned=('left',)),
                     lambda: review_motion([]),
                     lambda: review_motion([(1,{'a':(1,2,3)}),(1,{'a':(1,2,3)})]),
                     lambda: review_motion([(1,{'a':(1,2,3)}),(2,{'b':(1,2,3)})])):
            with self.assertRaises(ValueError):
                call()


if __name__ == '__main__' and 'bpy' in sys.modules:
    import bpy
    import warnings
    from actors import Human
    from performance import review_rig

    class RigTests(unittest.TestCase):
        def test_yield_and_catch_on_baked_actor(self):
            sc = bpy.context.scene
            sc.frame_start, sc.frame_end = 1, 140
            sc.render.fps, sc.render.fps_base = 48, 1
            # Blender can consume exceptions raised by warning filters in its property setters.
            with warnings.catch_warnings(record=True) as caught:
                warnings.filterwarnings('always', message=r'.*Material\.use_nodes', category=DeprecationWarning)
                actor = Human('Keeper', sc)
            for warning in caught:
                if issubclass(warning.category, DeprecationWarning):
                    self.assertNotIn('Material.use_nodes', str(warning.message))
                warnings.showwarning(warning.message, warning.category, warning.filename, warning.lineno)
            skin = actor.body.data.materials['Keeper | skin']
            self.assertIn('Principled BSDF', skin.node_tree.nodes)
            take = Take([Cue(1)], performance=Performance([
                Beat(8, 'yield', hold=.45), Beat(105, 'catch')]), fps=48)
            take.bake(actor)
            self.assertEqual(actor.clamps, [])
            sc.frame_set(3, subframe=.5)
            self.assertEqual(review_rig(actor.rig, 8, 47)['failed'], [])
            self.assertEqual((sc.frame_current, sc.frame_subframe), (3, .5))
            feet = {}
            for f in range(1, 141):
                sc.frame_set(f)
                for s in ('L','R'):
                    p = actor.rig.pose.bones['foot.'+s].head
                    self.assertLess(dist(p, feet.setdefault(s, tuple(p))), .00001)


if __name__ == '__main__':
    result = unittest.main(argv=[sys.argv[0]], exit=False)
    if not result.result.wasSuccessful():
        raise RuntimeError('Performance checks failed')
