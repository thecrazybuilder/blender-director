"""Synthetic camera tests, in camera coordinates with positive depth."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'blender-director' / 'scripts'))
from composition import Check, View, segment_distance, MAX_RUNS


# A 2:1 orthographic frame, 4 units wide and 2 units high.
flat = View(lambda p: (.5 + p[0] / 4, .5 + p[1] / 2, p[2], 1), .1, 10, 2)
persp = View(lambda p: (p[0] + p[2] / 2, p[1] + p[2] / 2, p[2], p[2]), .1, 10, 1)
rail = [(-1, 0, 2), (1, 0, 2)]
arm = [(0, -1, 1), (0, 1, 1)]


def measure(kind, a, b=None, view=flat, **options):
    check = Check(dict(type=kind, **options))
    check.sample(1, 'Main', view, a, b)
    return check.result()


class SegmentTests(unittest.TestCase):
    def test_degenerate_skew_parallel_and_clamped(self):
        cases = [
            ((0, 0), (2, 0), (1, 0), (3, 0), 0),
            ((0, 1), (2, 1), (1, 0), (3, 0), 1),
            ((1, 1), (1, 1), (0, 0), (2, 0), 1),
            ((1, 1), (1, 1), (1, 0), (1, 0), 1),
            ((0, 0), (2, 0), (3, 1), (3, 2), 2 ** .5),
            ((0, 0, 1), (2, 0, 1), (1, -1, 0), (1, 1, 0), 1),
        ]
        for a, b, c, d, distance in cases:
            for p, q, r, s in [(a, b, c, d), (c, d, b, a), (b, a, d, c)]:
                self.assertAlmostEqual(segment_distance(p, q, r, s), distance)

    def test_robot_arm_appears_to_hit_rail_only_from_front(self):
        result = measure('screen_contact', rail, arm)
        self.assertEqual(result['failed'], 1)
        self.assertEqual(result['runs'][0]['evidence'], dict(gap_m=1., screen_gap=0.))
        side = View(lambda p: (.5 + (p[2] - 1.5) / 4, .5 + p[1] / 2, p[0] + 3, 1), .1, 10, 2)
        self.assertEqual(measure('screen_contact', rail, arm, side)['failed'], 0)
        self.assertEqual(measure('screen_contact', rail, [(0, 0, 2)])['failed'], 0)

    def test_world_scale_and_polyline(self):
        cable = [(-1, 0, 2), (0, .8, 2), (1, 0, 2)]
        light = [(0, .8, 1)]
        centimetres = View(flat.project, .1, 10, 2, .01)
        self.assertEqual(measure('screen_contact', cable, light, centimetres)['failed'], 0)
        self.assertAlmostEqual(measure('screen_contact', cable, light, centimetres, gap_m=.005)['worst'], .01)
        self.assertEqual(measure('screen_contact', cable, [(0, 0, 1)])['failed'], 0)

    def test_clip_before_projecting(self):
        # Both endpoints outside and the middle crosses the visible frame.
        across = [(-3, 0, 1), (3, 0, 1)]
        self.assertEqual(measure('screen_contact', across, [(0, 0, 2)], persp)['failed'], 1)
        for p in [(0, 0, 0), (0, 0, 11), (0, 0, -2), (4, 0, 1)]:
            r = measure('screen_contact', across, [p], persp)
            self.assertEqual((r['offscreen'], r['failed']), (1, 0))
        # The arm comes from behind the lens, so its hidden portion cannot cross the rail.
        crossing = [(0, -.4, -2), (0, .4, 1)]
        self.assertEqual(measure('screen_contact', rail, crossing, persp)['failed'], 0)

    def test_allow_camera_and_cut_boundaries(self):
        check = Check(dict(type='screen_contact', min_samples=2, allow=[[2, 2]]), cuts=[4])
        for f in range(1, 10):
            check.sample(f, 'Main' if f <= 6 else 'Cutaway', flat, arm, rail)
        result = check.result()
        self.assertEqual(result['sampled'], 9)
        self.assertEqual(result['allowed'], 1)
        self.assertEqual(result['failed'], 6)
        self.assertEqual([(r['first'], r['last']) for r in result['runs']], [(4, 6), (7, 9)])
        check = Check(dict(type='screen_contact', min_samples=2, allow=[[2, 2]]), cuts=[4])
        for f in (1, 3, 5):
            check.sample(f, 'Main', flat, arm, rail)
        self.assertEqual(check.result()['failed'], 0)

    def test_alternate_framing_can_be_compared_even_if_both_fit(self):
        check = Check(dict(type='framing', min_height=.2, margin=.1))
        check.sample(1, 'Long', flat, [(0, -.2, 2), (0, .2, 2)])
        check.sample(2, 'Alternate', flat, [(0, -.1, 2), (0, .8000001, 2)])
        r = check.result()
        self.assertEqual(r['failed'], 0)
        self.assertEqual(r['minima']['height'], dict(value=.2, frame=1))
        self.assertEqual(r['minima']['margin'], dict(value=.1, frame=2))

    def test_tangency_accounts_for_non_square_frame(self):
        lamp = [(0, 0, 2)]
        for eye in [[(.06, 0, 1)], [(0, .06, 1)]]:
            r = measure('tangency', lamp, eye, clearance=.04)
            self.assertAlmostEqual(r['runs'][0]['evidence']['screen_gap'], .03)
            self.assertEqual(measure('tangency', lamp, eye, clearance=.02)['failed'], 0)

    def test_frame_size_margin_and_depth(self):
        subject = [(-.2, -.2, 1), (.2, .2, 1)]
        self.assertEqual(measure('framing', subject, min_height=.2)['failed'], 0)
        for pts, why in [(subject, 'too_short'), ([(2, 0, 1), (2, 1, 1)], 'edge'),
                         ([(0, 0, -1)], 'depth_clip')]:
            r = measure('framing', pts, min_height=.25)
            self.assertEqual(r['runs'][0]['evidence']['reason'], why)
        self.assertEqual(measure('framing', subject, min_width=.15)['failed'], 1)

    def test_bounded_runs_keep_worst(self):
        check = Check(dict(type='screen_contact'))
        for n in range(1, MAX_RUNS + 5):
            check.sample(n, 'Camera ' + str(n), flat, [(0, 0, 1 + .03 * n)], [(0, 0, .9)])
        r = check.result()
        self.assertEqual(r['failed'], MAX_RUNS + 4)
        self.assertEqual(len(r['runs']), MAX_RUNS)
        self.assertEqual(r['runs'][-1]['last'], r['frame'])

    def test_reject_invalid_rules_and_geometry(self):
        for options in [dict(gap_m=-.2), dict(clearance=float('inf')), dict(allow=[[9, 3]]),
                        dict(min_samples=0), dict(b=dict(object='Rail', bounds=True))]:
            with self.assertRaises(ValueError):
                Check(dict(type='screen_contact', **options))
        with self.assertRaises(ValueError):
            measure('framing', rail, margin=.1, min_width=.9)
        with self.assertRaises(ValueError):
            measure('screen_contact', [], rail)
        with self.assertRaises(ValueError):
            measure('tangency', [(0, float('nan'), 2)], rail)


if __name__ == '__main__':
    unittest.main()
