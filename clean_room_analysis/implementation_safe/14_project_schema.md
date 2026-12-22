# Independent Project Format

Use a new `.screenstudio` project file containing JSON metadata plus a sibling `assets/` directory when portability is enabled. The schema is not compatible with Recordly and intentionally uses new names.

```json
{
  "format": "screenstudio-project",
  "schema": 1,
  "project_id": "uuid",
  "created_utc": "2026-12-22T00:00:00Z",
  "media": [{"id": "asset-screen-1", "kind": "screen", "path": "media/screen.mp4", "duration_us": 12000000}],
  "tracks": [
    {"id": "track-main", "kind": "primary", "items": [{"id": "clip-1", "asset_id": "asset-screen-1", "timeline_in_us": 0, "timeline_out_us": 12000000, "source_in_us": 0, "source_out_us": 12000000, "rate": 1.0}]},
    {"id": "track-camera", "kind": "camera", "items": []}
  ],
  "cursor": {"telemetry_path": "telemetry/cursor.bin", "style": "system", "smoothing": 0.55},
  "camera_keyframes": [{"time_us": 2500000, "u": 0.42, "v": 0.58, "scale": 1.8, "easing": "smooth"}],
  "canvas": {"width": 1920, "height": 1080, "background": {"kind": "solid", "color": "#20242B"}},
  "export_defaults": {"container": "mp4", "video_codec": "h264", "audio_codec": "aac", "fps": 60}
}
```

## Persistence rules

- Validate with JSON Schema before load and before save.
- Migrations are explicit, monotonic, and tested from every supported prior version.
- Write a temporary file, flush it, replace the primary atomically, and retain a bounded backup generation.
- Store relative asset paths only when the asset is inside the project package; otherwise store an approved absolute reference plus a content hash.
- Never execute project content or trust paths from an unvalidated file.
- Autosave to a recovery directory and offer recovery after a crash.
