from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from typing import Any

from .models import Project
from .motion import smooth_cursor


def build_render_plan(project: Project) -> dict[str, Any]:
    smoothed = smooth_cursor(project.cursor)
    return {
        "plan_version": 1,
        "project_id": project.project_id,
        "duration_us": project.duration_us,
        "canvas": project.style.get("canvas", {"width": 1920, "height": 1080}),
        "background": project.style.get("background", {"kind": "solid", "color": "#20242B"}),
        "clips": [asdict(c.normalized()) for c in project.clips],
        "camera_regions": [asdict(c.normalized()) for c in project.cameras],
        "zoom_keyframes": list(project.zoom_keyframes),
        "cursor_samples": [asdict(c) for c in smoothed],
        "overlays": list(project.overlays),
        "audio_tracks": list(project.audio_tracks),
        "captions": list(project.captions),
        "annotations": list(project.annotations),
        "elements": list(project.elements),
        "cursor_mode": project.cursor_mode,
        "export": project.export,
    }


def write_render_plan(project: Project, output: str | Path) -> Path:
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(build_render_plan(project), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return destination
