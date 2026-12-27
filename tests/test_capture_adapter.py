import json
import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest, NativeCaptureAdapter, SyntheticCaptureEngine


class _FailingNativeEngine:
    def stop(self, _duration_us):
        return False

    def last_error(self):
        return "Native Media Foundation capture failed: 0xC00D36B0"


class _FailingNativeModule:
    def CaptureEngine(self):
        return _FailingNativeEngine()


class CaptureAdapterTests(unittest.TestCase):
    def test_native_stop_reports_native_error_detail(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory))
            adapter = NativeCaptureAdapter(_FailingNativeModule())
            with self.assertRaisesRegex(RuntimeError, "0xC00D36B0"):
                adapter.stop(request, 1_000_000)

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
