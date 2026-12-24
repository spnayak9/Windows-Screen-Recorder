import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest, NativeCaptureAdapter, create_engine


class NativeCaptureTests(unittest.TestCase):
    def test_native_extension_is_used_when_built(self):
        extension = Path(__file__).parents[1] / "screen_studio"
        available = any(extension.glob("capture_engine*.pyd"))
        if not available:
            self.skipTest("capture_engine.pyd is not built")
        engine = create_engine()
        self.assertIsInstance(engine, NativeCaptureAdapter)

    def test_native_round_trip_when_built(self):
        extension = Path(__file__).parents[1] / "screen_studio"
        if not any(extension.glob("capture_engine*.pyd")):
            self.skipTest("capture_engine.pyd is not built")
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory), source_kind="native-test")
            engine = create_engine()
            engine.start(request)
            engine.record_cursor(0.25, 0.75, event="click", button=1, time_us=123)
            project = engine.stop(request, 1_000_000)
            self.assertEqual(project.duration_us, 1_000_000)
            self.assertEqual(len(project.cursor), 1)
            self.assertTrue((Path(directory) / "capture.manifest.json").exists())


if __name__ == "__main__":
    unittest.main()
