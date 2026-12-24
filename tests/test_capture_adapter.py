import json
import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest, SyntheticCaptureEngine


class CaptureAdapterTests(unittest.TestCase):
    def test_pause_and_resume_preserve_capture_state(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory))
            engine = SyntheticCaptureEngine()
            engine.start(request)
            engine.record_cursor(0.1, 0.2, time_us=100)
            self.assertTrue(engine.pause())
            engine.record_cursor(0.3, 0.4, time_us=200)
            self.assertTrue(engine.resume())
            engine.record_cursor(0.5, 0.6, time_us=300)
            project = engine.stop(request, 500)
            telemetry = json.loads((Path(directory) / "cursor.telemetry.json").read_text(encoding="utf-8"))
            self.assertEqual(project.duration_us, 500)
            self.assertEqual([item["time_us"] for item in telemetry["samples"]], [100, 300])


if __name__ == "__main__":
    unittest.main()
