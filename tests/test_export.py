import tempfile
import unittest
from pathlib import Path

from screen_studio.app import demo_project
from unittest.mock import patch

from screen_studio.export import export_project
from screen_studio.layers import make_element
from screen_studio.models import CameraRegion


class ExportTests(unittest.TestCase):
    def test_synthetic_export_writes_plan_without_fake_video(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "export.mp4"
            result = export_project(demo_project(), output)
            self.assertEqual(result.backend, "render-plan")
            self.assertTrue(result.render_plan_path.exists())
            self.assertFalse(output.exists())

    def test_edited_export_requires_native_renderer(self):
        project = demo_project()
        project.media = [{"id": "screen-1", "kind": "screen", "path": "missing-screen.mp4"}]
        with self.assertRaises(FileNotFoundError):
            export_project(project, Path("export.mp4"))

    def test_native_mp4_stream_copy_does_not_require_external_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "capture.mp4"
            source.write_bytes(b"native-mp4-placeholder")
            project = demo_project()
            project.media = [{"id": "screen-1", "kind": "screen", "path": str(source)}]
            project.cameras = []
            project.cursor = []
            output = root / "export.mp4"
            result = export_project(project, output)
            self.assertEqual(result.backend, "native-copy")
            self.assertEqual(output.read_bytes(), source.read_bytes())

    def test_unplaced_legacy_effects_do_not_trigger_a_render(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "capture.mp4"
            source.write_bytes(b"native-mp4-placeholder")
            project = demo_project()
            project.media = [{"id": "screen-1", "kind": "screen", "path": str(source)}]
            project.cameras = [CameraRegion(0, 1_000_000)]
            project.overlays = [{"id": "webcam-1", "kind": "webcam", "asset_id": "camera-1"}]
            project.audio_tracks = [{"id": "system-audio", "kind": "system", "path": str(root / "missing.wav")}]
            result = export_project(project, root / "export.mp4")
            self.assertEqual(result.backend, "native-copy")
            self.assertEqual(result.output_path.read_bytes(), source.read_bytes())

    def test_auto_zoom_export_calls_native_renderer_with_regions(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "capture.mp4"
            source.write_bytes(b"native-mp4-placeholder")
            project = demo_project()
            project.media = [{"id": "screen-1", "kind": "screen", "path": str(source)}]
            project.cameras = [CameraRegion(1_000_000, 2_000_000, 0.25, 0.5, 1.8)]
            project.elements = [make_element("zoom-1", "autozoom", 1_000_000, 2_000_000)]
            calls = []
            fake_module = type("Native", (), {"export_video_with_zoom": staticmethod(lambda *args: calls.append(args))})()
            with patch("screen_studio.export.native_available", return_value=True), patch("screen_studio.export._module", return_value=fake_module):
                output = Path(directory) / "export.mp4"
                # The fake native boundary must produce the declared artifact.
                def fake_export(*args):
                    calls.append(args)
                    Path(args[1]).write_bytes(b"native-rendered-mp4")
                fake_module.export_video_with_zoom = fake_export
                result = export_project(project, output)
            self.assertEqual(result.backend, "native-render")
            self.assertTrue(output.exists())
            self.assertEqual(calls[0][5][0]["start_us"], 1_000_000)

    def test_missing_optional_camera_overlay_is_skipped_with_warning(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "capture.mp4"
            source.write_bytes(b"native-mp4-placeholder")
            project = demo_project()
            project.media = [{"id": "screen-1", "kind": "screen", "path": str(source)}]
            project.overlays = [{"id": "webcam-1", "kind": "webcam", "asset_id": "camera-1"}]
            project.cameras = [CameraRegion(0, 1_000_000)]
            project.elements = [
                make_element("screen-1", "video", 0, 1_000_000),
                make_element("camera-1", "camera", 0, 1_000_000),
            ]
            calls = []
            fake_module = type("Native", (), {})()

            def fake_export(*args):
                calls.append(args)
                Path(args[1]).write_bytes(b"native-rendered-mp4")

            fake_module.export_video_with_zoom = fake_export
            with patch("screen_studio.export.native_available", return_value=True), patch("screen_studio.export._module", return_value=fake_module):
                result = export_project(project, root / "export.mp4")
            self.assertTrue(result.output_path.exists())
            self.assertTrue(result.warnings)
            self.assertEqual(calls[0][8], [])

    def test_native_render_publishes_only_a_complete_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "capture.mp4"
            source.write_bytes(b"native-mp4-placeholder")
            project = demo_project()
            project.media = [{"id": "screen-1", "kind": "screen", "path": str(source)}]
            project.cameras = [CameraRegion(0, 1_000_000)]
            project.elements = [make_element("screen-1", "video", 0, 1_000_000)]
            fake_module = type("Native", (), {})()

            def fake_export(*args):
                Path(args[1]).write_bytes(b"complete-native-render")

            fake_module.export_video_with_zoom = fake_export
            output = root / "export.mp4"
            output.write_bytes(b"old-complete-export")
            with patch("screen_studio.export.native_available", return_value=True), patch("screen_studio.export._module", return_value=fake_module):
                result = export_project(project, output)
            self.assertEqual(result.backend, "native-render")
            self.assertEqual(output.read_bytes(), b"complete-native-render")
            self.assertFalse(list(root.glob("*.partial.mp4")))


if __name__ == "__main__":
    unittest.main()
