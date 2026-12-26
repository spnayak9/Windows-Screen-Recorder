"""Clean-room timeline element helpers.

The editor uses small JSON dictionaries so projects remain easy to inspect and
future native renderers can consume the same model without importing Qt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4


TRACKS = ("video", "camera", "audio", "zoom", "captions")


def kind_for_path(path: str | Path) -> str:
    suffix = Path(path).suffix.casefold()
    if suffix in {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"}:
        return "audio"
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}:
        return "image"
    if "cursor" in Path(path).name.casefold() or "zoom" in Path(path).name.casefold():
        return "autozoom"
    return "video"


def track_for_kind(kind: str) -> str:
    return {"camera": "camera", "audio": "audio", "system": "audio", "microphone": "audio", "autozoom": "zoom", "zoom": "zoom", "captions": "captions"}.get(kind, "video")


def make_element(
    asset_id: str,
    kind: str,
    start_us: int,
    end_us: int,
    *,
    track: str | None = None,
    z_index: int = 0,
    label: str | None = None,
    **properties: Any,
) -> dict[str, Any]:
    start = max(0, int(start_us))
    end = max(start + 1, int(end_us))
    return {
        "id": str(properties.pop("id", uuid4())),
        "asset_id": str(asset_id),
        "kind": str(kind),
        "track": track or track_for_kind(kind),
        "start_us": start,
        "end_us": end,
        "z_index": int(z_index),
        "label": label or str(asset_id),
        "properties": dict(properties),
    }


def normalize_element(element: dict[str, Any]) -> dict[str, Any]:
    item = dict(element)
    item.setdefault("id", str(uuid4()))
    item.setdefault("asset_id", item.get("id", ""))
    item.setdefault("kind", "video")
    item.setdefault("track", track_for_kind(str(item["kind"])))
    item["start_us"] = max(0, int(item.get("start_us", 0)))
    item["end_us"] = max(item["start_us"] + 1, int(item.get("end_us", item["start_us"] + 1)))
    item["z_index"] = int(item.get("z_index", 0))
    item.setdefault("label", str(item["asset_id"]))
    item.setdefault("properties", {})
    return item


def ensure_elements(project: Any) -> list[dict[str, Any]]:
    """Backfill a unified layer list from projects written by the first UI."""
    if project.elements:
        project.elements = [normalize_element(item) for item in project.elements]
        return project.elements
    elements: list[dict[str, Any]] = []
    for clip in project.clips:
        elements.append(make_element(clip.asset_id, "video", clip.timeline_in_us, clip.timeline_out_us, label="Screen recording"))
    for overlay in project.overlays:
        if overlay.get("kind") == "webcam":
            properties = {key: value for key, value in dict(overlay).items() if key not in {"id", "kind", "start_us", "end_us"}}
            elements.append(make_element(str(overlay.get("id", "webcam")), "camera", int(overlay.get("start_us", 0)), int(overlay.get("end_us", project.duration_us or 1)), label="Camera", **properties))
    for track in project.audio_tracks:
        kind = str(track.get("kind", "audio"))
        properties = {key: value for key, value in dict(track).items() if key not in {"id", "kind", "start_us", "end_us"}}
        elements.append(make_element(str(track.get("id", kind)), kind, int(track.get("start_us", 0)), int(track.get("end_us", project.duration_us or 1)), label=kind.title(), **properties))
    for index, region in enumerate(project.cameras):
        elements.append(make_element(f"zoom-{index + 1}", "autozoom", region.start_us, region.end_us, label=f"Auto-zoom {index + 1}", region_index=index, scale=region.scale))
    project.elements = elements
    return project.elements


def element_at(elements: list[dict[str, Any]], time_us: int, track: str | None = None) -> dict[str, Any] | None:
    candidates = [normalize_element(item) for item in elements if (track is None or item.get("track") == track) and int(item.get("start_us", 0)) <= time_us <= int(item.get("end_us", 0))]
    return max(candidates, key=lambda item: int(item.get("z_index", 0)), default=None)
