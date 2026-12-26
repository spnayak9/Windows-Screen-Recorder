import unittest

from screen_studio.models import CameraRegion, CursorSample
from screen_studio.motion import Spring1D, camera_state_at_time, camera_transform, smooth_cursor


class MotionTests(unittest.TestCase):
    def test_smoothing_is_bounded_and_converges(self):
        samples = [CursorSample(0, 0.1, 0.1), CursorSample(100_000, 0.9, 0.8)]
        result = smooth_cursor(samples)
        self.assertEqual(len(result), 2)
        self.assertGreaterEqual(result[-1].u, 0.1)
        self.assertLessEqual(result[-1].u, 0.9)
        self.assertGreaterEqual(result[-1].v, 0.1)
        self.assertLessEqual(result[-1].v, 0.8)

    def test_camera_focus_clamps_to_visible_rect(self):
        self.assertEqual(camera_transform(0.0, 1.0, 2.0), (0.25, 0.75, 2.0))

    def test_analytic_critical_spring_does_not_overshoot(self):
        spring = Spring1D(0.0, stiffness=180.0, damping=2.0 * (180.0 ** 0.5))
        spring.step(1.0, 500.0)
        self.assertGreater(spring.value, 0.0)
        self.assertLessEqual(spring.value, 1.0)

    def test_camera_region_has_animated_entry_and_exit(self):
        region = CameraRegion(1_000_000, 3_000_000, 0.8, 0.2, 2.0)
        entry = camera_state_at_time([region], 1_020_000)
        hold = camera_state_at_time([region], 2_000_000)
        after = camera_state_at_time([region], 3_000_000)
        self.assertGreater(entry[2], 1.0)
        self.assertLess(entry[2], hold[2])
        self.assertEqual(hold[2], 2.0)
        self.assertAlmostEqual(after[2], 1.0)

    def test_manual_keyframes_take_precedence(self):
        state = camera_state_at_time(
            [],
            500_000,
            [{"time_us": 0, "u": 0.5, "v": 0.5, "scale": 1.0}, {"time_us": 1_000_000, "u": 0.8, "v": 0.2, "scale": 2.0}],
        )
        self.assertGreater(state[2], 1.0)
        self.assertLess(state[2], 2.0)


if __name__ == "__main__":
    unittest.main()
