import tempfile
import unittest
from pathlib import Path

from screen_studio.ui import ScreenStudioWindow


class CaptureLayoutTests(unittest.TestCase):
    def test_native_sidecars_are_organized_under_capture_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Capture 1"
            root.mkdir(parents=True)
            for name in ("camera.mp4", "system-audio.wav", "microphone.wav", "cursor.telemetry.json", "cursor_events.bin", "capture.manifest.json"):
                (root / name).write_bytes(name.encode("utf-8"))

            ScreenStudioWindow._organize_capture_files(root)

            self.assertTrue((root / "camera" / "camera.mp4").is_file())
            self.assertTrue((root / "audio" / "system-audio.wav").is_file())
            self.assertTrue((root / "audio" / "microphone.wav").is_file())
            self.assertTrue((root / "cursor movement" / "cursor.telemetry.json").is_file())
            self.assertTrue((root / "cursor movement" / "cursor_events.bin").is_file())
            self.assertTrue((root / "cursor movement" / "capture.manifest.json").is_file())

    def test_audio_path_without_metadata_still_groups_under_capture(self):
        path = Path("C:/projects/demo/captures/Capture 1/audio/microphone.wav")
        self.assertEqual(ScreenStudioWindow._media_capture_label({"path": str(path), "kind": "microphone"}), "Capture 1")


if __name__ == "__main__":
    unittest.main()
