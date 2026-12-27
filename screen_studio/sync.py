"""Capture-session manifest and non-destructive auto-sync helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .layers import make_element, normalize_element, track_for_kind


def write_capture_manifest(
    path: str | Path,
    *,
    project_id: str,
    duration_us: int,
    streams: list[dict[str, Any]],
    capture_id: str | None = None,
    capture_index: int | None = None,
    started_at_utc: str | None = None,
    stopped_at_utc: str | None = None,
    cursor: dict[str, Any] | None = None,
) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    started = started_at_utc or datetime.now(timezone.utc).isoformat()
    stopped = stopped_at_utc or datetime.now(timezone.utc).isoformat()
    normalized_streams = []
    for stream in streams:
        item = dict(stream)
        item.setdefault("started_at_utc", started)
        item.setdefault("ended_at_utc", stopped)
        item.setdefault("start_timestamp_utc", item["started_at_utc"])
        item.setdefault("end_timestamp_utc", item["ended_at_utc"])
        item.setdefault("start_us", 0)
        item.setdefault("end_us", max(1, int(duration_us)))
        item.setdefault("start_qpc_us", int(item["start_us"]))
        item.setdefault("end_qpc_us", int(item["end_us"]))
        normalized_streams.append(item)
    payload = {
        "format": "screenstudio-capture-session",
        "version": 1,
        "project_id": project_id,
        "clock": "QPC-relative-us",
        "started_at_utc": started,
        "stopped_at_utc": stopped,
        "start_timestamp_utc": started,
        "end_timestamp_utc": stopped,
        "duration_us": max(1, int(duration_us)),
        "streams": normalized_streams,
    }
    cursor_payload = dict(cursor or {})
    cursor_payload.setdefault("clock", "QPC-relative-us")
    cursor_payload.setdefault("start_us", 0)
    cursor_payload.setdefault("end_us", max(1, int(duration_us)))
    cursor_payload.setdefault("start_timestamp_utc", started)
    cursor_payload.setdefault("end_timestamp_utc", stopped)
    cursor_payload.setdefault("start_qpc_us", int(cursor_payload["start_us"]))
    cursor_payload.setdefault("end_qpc_us", int(cursor_payload["end_us"]))
    payload["cursor"] = cursor_payload
    if capture_id:
        payload["capture_id"] = str(capture_id)
    if capture_index is not None:
        payload["capture_index"] = int(capture_index)
    destination.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return destination


def auto_sync_project(project: Any, manifest_path: str | Path) -> int:
    """Add available manifest streams at their QPC-relative offsets.

    Missing native sidecars remain listed in the manifest but are not inserted
    as playable elements. This avoids inventing media when a device declined a
    requested mode.
    """
    raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    streams = list(raw.get("streams", []))
    # Auto-sync is an explicit editor command. Do not backfill legacy clips,
    # overlays, or generated zoom regions merely because a manifest is opened.
    elements = [normalize_element(item) for item in project.elements]
    existing_assets = {str(item.get("asset_id")) for item in elements}
    media_by_id = {str(item.get("id")): item for item in project.media}
    added = 0
    origin = min((int(item.get("start_us", 0)) for item in streams), default=0)
    for stream in streams:
        path = Path(str(stream.get("path", "")))
        if not path.is_file():
            continue
        asset_id = str(stream.get("id") or path)
        existing_media = media_by_id.get(asset_id)
        if existing_media is not None:
            # A recording starts with requested paths so the UI can show the
            # intended streams immediately. Once the native sidecar exists,
            # reconcile that same asset to its real file instead of creating a
            # duplicate media entry.
            existing_media["path"] = str(path)
            existing_media["kind"] = str(stream.get("kind", existing_media.get("kind", "video")))
            stream_index = stream.get("capture_index", raw.get("capture_index"))
            existing_media.update(
                {
                    key: value
                    for key, value in {
                        "capture_id": stream.get("capture_id") or raw.get("capture_id"),
                        "capture_index": stream_index,
                        "capture_label": stream.get("capture_label") or (f"Capture {stream_index}" if stream_index is not None else None),
                        "start_us": int(stream.get("start_us", 0)),
                        "end_us": int(stream.get("end_us", raw.get("duration_us", project.duration_us))),
                    }.items()
                    if value is not None
                }
            )
        if asset_id in existing_assets:
            continue
        kind = str(stream.get("kind", "video"))
        start = max(0, int(stream.get("start_us", 0)) - origin)
        end = max(start + 1, int(stream.get("end_us", raw.get("duration_us", project.duration_us))) - origin)
        media = {
            "id": asset_id,
            "kind": kind,
            "path": str(path),
            "capture_id": stream.get("capture_id") or raw.get("capture_id"),
            "capture_index": stream.get("capture_index", raw.get("capture_index")),
            "capture_label": stream.get("capture_label") or (
                f"Capture {stream.get('capture_index', raw.get('capture_index'))}"
                if stream.get("capture_index", raw.get("capture_index")) is not None
                else "Capture"
            ),
            "start_us": int(stream.get("start_us", 0)),
            "end_us": int(stream.get("end_us", raw.get("duration_us", project.duration_us))),
        }
        if existing_media is None:
            project.media.append(media)
            media_by_id[asset_id] = project.media[-1]
        elements.append(make_element(asset_id, kind, start, end, track=track_for_kind(kind), label=path.name))
        existing_assets.add(asset_id)
        added += 1
        project.duration_us = max(project.duration_us, end)

    # Auto-sync is an explicit editor action.  Make the generated camera
    # regions real timeline elements as part of that action so the preview and
    # native export consume the same source of truth.  Capture finalization
    # keeps these regions in project metadata only until the user asks for
    # Auto-sync or presses Auto-zoom.
    for index, region in enumerate(getattr(project, "cameras", [])):
        asset_id = f"zoom-{index + 1}"
        if asset_id in existing_assets:
            continue
        start = max(0, int(region.start_us) - origin)
        end = max(start + 1, int(region.end_us) - origin)
        elements.append(
            make_element(
                asset_id,
                "autozoom",
                start,
                end,
                track="zoom",
                label=f"Auto-zoom {index + 1}",
                region_index=index,
                scale=float(region.scale),
            )
        )
        existing_assets.add(asset_id)
        project.duration_us = max(project.duration_us, end)
        added += 1
    project.elements = elements
    return added
