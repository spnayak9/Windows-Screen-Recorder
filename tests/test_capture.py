import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest, SyntheticCaptureEngine


class CaptureTests(unittest.TestCase):
    def test_synthetic_session_writes_manifest_and_telemetry(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory))
            engine = SyntheticCaptureEngine()
            engine.start(request)
            engine.record_cursor(0.25, 0.5, "click", 1)
            project = engine.stop(request, duration_us=1_000_000)
            self.assertEqual(project.duration_us, 1_000_000)
            self.assertTrue((Path(directory) / "capture.manifest.json").exists())
            self.assertTrue((Path(directory) / "cursor.telemetry.json").exists())


if __name__ == "__main__":
    unittest.main()
