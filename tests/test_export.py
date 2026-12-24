import tempfile
import unittest
from pathlib import Path

from screen_studio.app import demo_project
from screen_studio.export import build_ffmpeg_command, export_project


class ExportTests(unittest.TestCase):
    def test_synthetic_export_writes_plan_without_fake_video(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "export.mp4"
            result = export_project(demo_project(), output, run_ffmpeg=False)
            self.assertEqual(result.backend, "render-plan")
            self.assertTrue(result.render_plan_path.exists())
            self.assertFalse(output.exists())

    def test_ffmpeg_command_rejects_synthetic_source(self):
        with self.assertRaises(ValueError):
            build_ffmpeg_command(demo_project(), Path("export.mp4"))

    def test_ffmpeg_command_rejects_missing_recording(self):
        project = demo_project()
        project.media = [{"id": "screen-1", "kind": "screen", "path": "missing-screen.mkv"}]
        with self.assertRaises(FileNotFoundError):
            build_ffmpeg_command(project, Path("export.mp4"))


if __name__ == "__main__":
    unittest.main()
