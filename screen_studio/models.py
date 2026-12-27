from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import tempfile
from typing import Any
from uuid import uuid4


@dataclass(slots=True)
class CursorSample:
    time_us: int
    u: float
    v: float
    event: str = "move"
    button: int | None = None
    visible: bool | None = None
    cursor_id: str | None = None

    def normalized(self) -> "CursorSample":
        return CursorSample(
            max(0, int(self.time_us)),
            min(1.0, max(0.0, float(self.u))),
            min(1.0, max(0.0, float(self.v))),
            self.event,
            self.button,
            self.visible,
            self.cursor_id,
        )


@dataclass(slots=True)
class CameraRegion:
    start_us: int
    end_us: int
    u: float = 0.5
    v: float = 0.5
    scale: float = 1.8
    mode: str = "auto"
    easing: str = "smooth"

    def normalized(self) -> "CameraRegion":
        start = max(0, int(self.start_us))
        end = max(start + 1, int(self.end_us))
        scale = max(1.0, float(self.scale))
        half = 1.0 / (2.0 * scale)
        return CameraRegion(
            start,
            end,
            min(1.0 - half, max(half, float(self.u))),
            min(1.0 - half, max(half, float(self.v))),
            scale,
            self.mode,
            self.easing,
        )


@dataclass(slots=True)
class Clip:
    asset_id: str
    timeline_in_us: int
    timeline_out_us: int
    source_in_us: int = 0
    source_out_us: int | None = None
    rate: float = 1.0

    def normalized(self) -> "Clip":
        start = max(0, int(self.timeline_in_us))
        end = max(start + 1, int(self.timeline_out_us))
        rate = max(0.05, float(self.rate))
        source_in = max(0, int(self.source_in_us))
        source_out = self.source_out_us
        if source_out is None:
            source_out = source_in + round((end - start) * rate)
        return Clip(self.asset_id, start, end, source_in, max(source_in + 1, int(source_out)), rate)

    def source_time(self, timeline_us: int) -> int:
        clip = self.normalized()
        t = min(max(int(timeline_us), clip.timeline_in_us), clip.timeline_out_us)
        return clip.source_in_us + round((t - clip.timeline_in_us) * clip.rate)


@dataclass(slots=True)
class Project:
    project_id: str = field(default_factory=lambda: str(uuid4()))
    schema: int = 1
    name: str = "Untitled recording"
    duration_us: int = 0
    media: list[dict[str, Any]] = field(default_factory=list)
    clips: list[Clip] = field(default_factory=list)
    cursor: list[CursorSample] = field(default_factory=list)
    cameras: list[CameraRegion] = field(default_factory=list)
    overlays: list[dict[str, Any]] = field(default_factory=list)
    audio_tracks: list[dict[str, Any]] = field(default_factory=list)
    captions: list[dict[str, Any]] = field(default_factory=list)
    annotations: list[dict[str, Any]] = field(default_factory=list)
    zoom_keyframes: list[dict[str, Any]] = field(default_factory=list)
    # Unified editor elements. The legacy clips/overlays/audio fields remain
    # readable for older projects; elements are the source of truth for new
    # timeline interactions and preserve z-order independently per track.
    elements: list[dict[str, Any]] = field(default_factory=list)
    cursor_mode: str = "free"
    style: dict[str, Any] = field(
        default_factory=lambda: {
            "canvas": {"width": 1920, "height": 1080},
            "background": {"kind": "solid", "color": "#20242B"},
            "padding": 48,
            "corner_radius": 16,
            "shadow": 0.25,
            "cursor": {"effect": "none", "size": 1.0},
        }
    )
    export: dict[str, Any] = field(
        default_factory=lambda: {
            "container": "mp4",
            "video_codec": "h264",
            "audio_codec": "aac",
            "fps": 60,
        }
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "screenstudio-project",
            "schema": self.schema,
            "project_id": self.project_id,
            "name": self.name,
            "duration_us": self.duration_us,
            "media": self.media,
            "clips": [asdict(c.normalized()) for c in self.clips],
            "cursor": [asdict(c.normalized()) for c in self.cursor],
            "camera_regions": [asdict(c.normalized()) for c in self.cameras],
            "overlays": self.overlays,
            "audio_tracks": self.audio_tracks,
            "captions": self.captions,
            "annotations": self.annotations,
            "zoom_keyframes": self.zoom_keyframes,
            "elements": self.elements,
            "cursor_mode": self.cursor_mode,
            "style": self.style,
            "export": self.export,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Project":
        if raw.get("format") != "screenstudio-project":
            raise ValueError("unsupported project format")
        if int(raw.get("schema", 0)) != 1:
            raise ValueError("unsupported project schema")
        clips = [Clip(**item).normalized() for item in raw.get("clips", [])]
        cursor = [CursorSample(**item).normalized() for item in raw.get("cursor", [])]
        cameras = [CameraRegion(**item).normalized() for item in raw.get("camera_regions", [])]
        return cls(
            project_id=str(raw.get("project_id") or uuid4()),
            schema=1,
            name=str(raw.get("name") or "Untitled recording"),
            duration_us=max(0, int(raw.get("duration_us", 0))),
            media=list(raw.get("media", [])),
            clips=clips,
            cursor=sorted(cursor, key=lambda x: x.time_us),
            cameras=sorted(cameras, key=lambda x: x.start_us),
            overlays=list(raw.get("overlays", [])),
            audio_tracks=list(raw.get("audio_tracks", [])),
            captions=list(raw.get("captions", [])),
            annotations=list(raw.get("annotations", [])),
            zoom_keyframes=list(raw.get("zoom_keyframes", [])),
            elements=list(raw.get("elements", [])),
            cursor_mode=str(raw.get("cursor_mode", "free") or "free"),
            style=dict(raw.get("style", {})),
            export=dict(raw.get("export", {})),
        )

    def save_atomic(self, path: str | os.PathLike[str]) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n"
        fd, temp_name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, destination)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> "Project":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
