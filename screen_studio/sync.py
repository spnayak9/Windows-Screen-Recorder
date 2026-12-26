"""Capture-session manifest and non-destructive auto-sync helpers."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .layers import ensure_elements, make_element, track_for_kind


def write_capture_manifest(path: str | Path, *, project_id: str, duration_us: int, streams: list[dict[str, Any]]) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": "screenstudio-capture-session",
        "version": 1,
        "project_id": project_id,
        "clock": "QPC-relative-us",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "duration_us": max(1, int(duration_us)),
        "streams": streams,
    }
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
    elements = ensure_elements(project)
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
        if asset_id in existing_assets:
            continue
        kind = str(stream.get("kind", "video"))
        start = max(0, int(stream.get("start_us", 0)) - origin)
        end = max(start + 1, int(stream.get("end_us", raw.get("duration_us", project.duration_us))) - origin)
        project.media.append({"id": asset_id, "kind": kind, "path": str(path)})
        media_by_id[asset_id] = project.media[-1]
        elements.append(make_element(asset_id, kind, start, end, track=track_for_kind(kind), label=path.name))
        added += 1
        project.duration_us = max(project.duration_us, end)
    project.elements = elements
    return added
