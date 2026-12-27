import json
import tempfile
import unittest
from pathlib import Path

from screen_studio.layers import ensure_elements, make_element
from screen_studio.models import CameraRegion, Clip, CursorSample, Project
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

    def test_explicit_auto_sync_adds_camera_regions_to_zoom_track(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            screen = root / "screen.mp4"
            screen.write_bytes(b"screen")
            project = Project(
                duration_us=3_000_000,
                media=[{"id": "screen-1", "kind": "screen", "path": str(screen)}],
                cameras=[
                    CameraRegion(250_000, 1_250_000, 0.25, 0.5, 1.8),
                    CameraRegion(1_500_000, 2_500_000, 0.7, 0.4, 1.6),
                ],
            )
            manifest = write_capture_manifest(
                root / "capture.timeline.json",
                project_id=project.project_id,
                duration_us=3_000_000,
                streams=[{"id": "screen-1", "kind": "screen", "path": str(screen), "start_us": 0, "end_us": 3_000_000}],
            )
            self.assertEqual(auto_sync_project(project, manifest), 3)
            zoom = [item for item in project.elements if item["kind"] == "autozoom"]
            self.assertEqual(len(zoom), 2)
            self.assertTrue(all(item["track"] == "zoom" for item in zoom))
            self.assertEqual(zoom[0]["start_us"], 250_000)
            self.assertEqual(zoom[1]["end_us"], 2_500_000)

    def test_manifest_contains_explicit_utc_and_qpc_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_capture_manifest(
                Path(directory) / "capture.timeline.json",
                project_id="p",
                duration_us=2_000_000,
                started_at_utc="2026-12-27T00:00:00+00:00",
                stopped_at_utc="2026-12-27T00:00:02+00:00",
                streams=[{"id": "screen", "kind": "screen", "path": "screen.mp4"}],
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["start_timestamp_utc"], payload["started_at_utc"])
            self.assertEqual(payload["end_timestamp_utc"], payload["stopped_at_utc"])
            self.assertEqual(payload["streams"][0]["start_qpc_us"], 0)
            self.assertEqual(payload["streams"][0]["end_qpc_us"], 2_000_000)
            self.assertEqual(payload["cursor"]["start_us"], 0)
            self.assertEqual(payload["cursor"]["end_us"], 2_000_000)
            self.assertEqual(payload["cursor"]["start_qpc_us"], 0)
            self.assertEqual(payload["cursor"]["end_qpc_us"], 2_000_000)

    def test_still_cursor_camera_follows_smoothed_cursor(self):
        state = camera_state_for_cursor_mode([], [CursorSample(0, 0.8, 0.2)], 0, mode="still")
        self.assertGreater(state[0], 0.5)
        self.assertLess(state[1], 0.5)


if __name__ == "__main__":
    unittest.main()
