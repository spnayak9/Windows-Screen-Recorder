import unittest

from screen_studio.screen_capture import enumerate_monitors, enumerate_windows


class ScreenCaptureTests(unittest.TestCase):
    def test_native_monitor_discovery_returns_safe_result(self):
        monitors = enumerate_monitors()
        self.assertIsInstance(monitors, list)
        self.assertTrue(monitors)
        self.assertGreater(monitors[0].width, 0)

    def test_native_window_discovery_returns_list(self):
        windows = enumerate_windows()
        self.assertIsInstance(windows, list)


if __name__ == "__main__":
    unittest.main()
