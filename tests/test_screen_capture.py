import tempfile
import unittest
from pathlib import Path

from screen_studio.capture import CaptureRequest
from screen_studio.media_tools import MediaToolNotFoundError, resolve_media_tool
from screen_studio.screen_capture import build_gdigrab_command


class ScreenCaptureTests(unittest.TestCase):
    def test_full_desktop_command_hides_cursor_and_uses_gdigrab(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory), source_kind="screen", monitor_index=-1, fps=60)
            command = build_gdigrab_command(request, Path(directory) / "screen.mkv")
            self.assertIn("gdigrab", command)
            self.assertIn("desktop", command)
            self.assertIn("-draw_mouse", command)
            self.assertIn("0", command)

    def test_window_command_uses_title(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory), source_kind="window", window_title="Example Window")
            command = build_gdigrab_command(request, Path(directory) / "window.mkv")
            self.assertIn("title=Example Window", command)

    def test_stream_copy_is_rejected_for_raw_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            request = CaptureRequest(Path(directory), source_kind="screen", video_codec="copy")
            with self.assertRaises(ValueError):
                build_gdigrab_command(request, Path(directory) / "screen.mkv")

    def test_ffmpeg_resolution_reports_a_real_binary(self):
        try:
            path = resolve_media_tool("ffmpeg")
        except MediaToolNotFoundError:
            self.skipTest("FFmpeg is not installed")
        self.assertTrue(Path(path).is_file())


if __name__ == "__main__":
    unittest.main()
