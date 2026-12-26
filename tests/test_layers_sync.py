import json
import tempfile
import unittest
from pathlib import Path

from screen_studio.layers import ensure_elements, make_element
from screen_studio.models import Clip, CursorSample, Project
from screen_studio.motion import camera_state_for_cursor_mode
from screen_studio.sync import auto_sync_project, write_capture_manifest


class LayersAndSyncTests(unittest.TestCase):
    def test_project_persists_unified_elements_and_cursor_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Project(duration_us=2_000_000, cursor_mode="still")
            project.clips = [Clip("screen-1", 0, project.duration_us)]
            project.elements = [make_element("screen-1", "video", 0, project.duration_us, label="Screen")]
            path = Path(directory) / "project.screenstudio"
            project.save_atomic(path)
            restored = Project.load(path)
            self.assertEqual(restored.cursor_mode, "still")
            self.assertEqual(restored.elements[0]["label"], "Screen")

    def test_auto_sync_adds_available_stream_at_relative_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "camera.mp4"
            media.write_bytes(b"camera")
            manifest = write_capture_manifest(
                root / "capture.timeline.json",
                project_id="p",
                duration_us=3_000_000,
                streams=[{"id": "camera", "kind": "camera", "path": str(media), "start_us": 250_000, "end_us": 2_250_000}],
            )
            project = Project(duration_us=1_000_000)
            self.assertEqual(auto_sync_project(project, manifest), 1)
            self.assertEqual(project.elements[0]["track"], "camera")
            self.assertEqual(project.elements[0]["start_us"], 0)
            self.assertEqual(project.elements[0]["end_us"], 2_000_000)

    def test_auto_sync_records_capture_metadata_without_duplicating_media(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            screen = root / "screen.mp4"
            screen.write_bytes(b"screen")
            project = Project(
                duration_us=2_000_000,
                media=[{"id": "screen-1", "kind": "screen", "path": "requested://screen"}],
            )
            manifest = write_capture_manifest(
                root / "capture.timeline.json",
                project_id=project.project_id,
                duration_us=2_000_000,
                capture_id="capture-1",
                capture_index=1,
                started_at_utc="2026-12-26T00:00:00+00:00",
                stopped_at_utc="2026-12-26T00:00:02+00:00",
                streams=[{"id": "screen-1", "kind": "screen", "path": str(screen), "start_us": 0, "end_us": 2_000_000}],
            )
            self.assertEqual(auto_sync_project(project, manifest), 1)
            self.assertEqual(len([item for item in project.media if item["id"] == "screen-1"]), 1)
            self.assertEqual(project.media[0]["capture_label"], "Capture 1")
            self.assertEqual(project.elements[0]["asset_id"], "screen-1")

    def test_still_cursor_camera_follows_smoothed_cursor(self):
        state = camera_state_for_cursor_mode([], [CursorSample(0, 0.8, 0.2)], 0, mode="still")
        self.assertGreater(state[0], 0.5)
        self.assertLess(state[1], 0.5)


if __name__ == "__main__":
    unittest.main()
