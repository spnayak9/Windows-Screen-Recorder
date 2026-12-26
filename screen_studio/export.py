"""Windows-native Media Foundation export orchestration.

The application deliberately has no external media-process dependency.  A
project with edits is decoded, transformed, and encoded by the compiled
``capture_engine`` extension; an untouched MP4 is copied byte-for-byte.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from .models import Project
from .native_media import _module, native_available
from .render_plan import write_render_plan


@dataclass(frozen=True)
class ExportResult:
    output_path: Path
    render_plan_path: Path
    backend: str
    command: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


def _screen_source(project: Project) -> Path | None:
    source = next((item.get("path") for item in project.media if item.get("kind") == "screen"), None)
    if not source or str(source).startswith(("synthetic://", "native://")):
        return None
    path = Path(str(source))
    if not path.is_file():
        raise FileNotFoundError(f"The recorded screen file does not exist: {path}")
    return path


def _canvas_size(project: Project) -> tuple[int, int]:
    canvas = project.style.get("canvas", {})
    return max(2, int(canvas.get("width", 1920))), max(2, int(canvas.get("height", 1080)))


def _native_transform(project: Project, source: Path, output: Path) -> tuple[str, ...]:
    if not native_available():
        raise RuntimeError(
            "Native capture_engine.pyd is required for edited export. "
            "Build the C++ Media Foundation target before exporting."
        )
    module: Any = _module()
    exporter = getattr(module, "export_video_with_zoom", None)
    if exporter is None:
        raise RuntimeError(
            "capture_engine.pyd is outdated and has no native Media Foundation renderer. "
            "Rebuild it with scripts\\build.ps1."
        )
    width, height = _canvas_size(project)
    fps = max(1, int(project.export.get("fps", 60) or 60))
    regions = [
        {
            "start_us": int(region.start_us),
            "end_us": int(region.end_us),
            "u": float(region.u),
            "v": float(region.v),
            "scale": float(region.scale),
        }
        for region in project.cameras
    ]
    keyframes = [
        {
            "time_us": int(item.get("time_us", 0)),
            "u": float(item.get("u", 0.5)),
            "v": float(item.get("v", 0.5)),
            "scale": float(item.get("scale", 1.0)),
        }
        for item in project.zoom_keyframes
    ]
    warnings: list[str] = []
    audio_tracks = []
    for item in project.audio_tracks:
        if not item.get("path"):
            continue
        audio_path = Path(str(item.get("path")))
        if not audio_path.is_file():
            warnings.append(f"Skipped missing audio sidecar: {audio_path}")
            continue
        audio_tracks.append({"path": str(audio_path)})
    media_by_id = {str(item.get("id")): item for item in project.media}
    video_overlays = []
    for overlay in project.overlays:
        if str(overlay.get("kind", "")).casefold() != "webcam":
            continue
        media = media_by_id.get(str(overlay.get("asset_id", "camera-1")))
        camera_raw = str(media.get("path", "")) if media and media.get("path") else ""
        camera_path = Path(camera_raw) if camera_raw else None
        if camera_path is None or not camera_path.is_file():
            warnings.append(
                "Skipped webcam overlay because its camera sidecar is unavailable"
                + (f": {camera_raw}" if camera_raw else ".")
            )
            continue
        video_overlays.append({
            "path": str(camera_path),
            "x": float(overlay.get("x", 0.72)),
            "y": float(overlay.get("y", 0.66)),
            "width": float(overlay.get("width", 0.22)),
            "height": float(overlay.get("height", 0.165)),
        })
    prefer_hardware = str(project.export.get("video_codec", "h264")).casefold() not in {"software", "h264_software"}
    exporter(
        str(source),
        str(output),
        width,
        height,
        fps,
        regions,
        keyframes,
        audio_tracks,
        video_overlays,
        str(project.cursor_mode).casefold() in {"still", "follow", "cursor-follow"},
        prefer_hardware,
    )
    return tuple(warnings)


def export_project(project: Project, output_path: str | Path) -> ExportResult:
    """Export a project through the native Windows media stack."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    plan_path = output.with_suffix(output.suffix + ".render-plan.json")
    write_render_plan(project, plan_path)

    source = _screen_source(project)
    if source is None:
        return ExportResult(output, plan_path, "render-plan", ())
    if output.suffix.casefold() != ".mp4":
        raise RuntimeError("Native Media Foundation export currently writes MP4 files only.")

    edited = bool(
        project.cameras
        or project.zoom_keyframes
        or project.cursor_mode.casefold() in {"still", "follow", "cursor-follow"}
        or any(str(item.get("kind", "")).casefold() in {"autozoom", "zoom"} for item in project.elements)
        or bool(project.audio_tracks)
    )
    # Write beside the destination and atomically publish only a complete MP4.
    # This prevents a decoder/player from opening a partially finalized file
    # when export fails or when the destination already exists.
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{output.stem}.screenstudio-",
        suffix=".partial.mp4",
        dir=output.parent,
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        if not edited:
            shutil.copyfile(source, temporary)
            warnings: tuple[str, ...] = ()
            backend = "native-copy"
        else:
            warnings = _native_transform(project, source, temporary)
            backend = "native-render"
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("Native Media Foundation renderer returned without creating a valid output file.")
        try:
            os.replace(temporary, output)
        except PermissionError as exc:
            raise RuntimeError(
                f"Could not finalize export because the destination is locked: {output}. "
                "Close the file in Media Player or another application and export again."
            ) from exc
        return ExportResult(output, plan_path, backend, (), warnings)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
