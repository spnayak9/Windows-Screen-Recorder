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
from .motion import smooth_cursor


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
    timeline_elements = list(project.elements)
    zoom_elements = [
        item for item in timeline_elements
        if str(item.get("kind", "")).casefold() in {"autozoom", "zoom"}
        or str(item.get("track", "")).casefold() == "zoom"
    ]
    zoom_ranges = [(int(item.get("start_us", 0)), int(item.get("end_us", project.duration_us))) for item in zoom_elements]
    regions = [
        {
            "start_us": int(region.start_us),
            "end_us": int(region.end_us),
            "u": float(region.u),
            "v": float(region.v),
            "scale": float(region.scale),
        }
        for region in project.cameras
        if zoom_ranges and any(
            int(region.start_us) < end and int(region.end_us) > start
            for start, end in zoom_ranges
        )
    ]
    keyframes = [
        {
            "time_us": int(item.get("time_us", 0)),
            "u": float(item.get("u", 0.5)),
            "v": float(item.get("v", 0.5)),
            "scale": float(item.get("scale", 1.0)),
        }
        for item in project.zoom_keyframes
    ] if zoom_elements else []
    warnings: list[str] = []
    placed_asset_ids = {str(item.get("asset_id")) for item in timeline_elements}
    audio_tracks = []
    audio_candidates = list(project.audio_tracks)
    # Auto-sync manifests and reopened projects may carry audio only in the
    # media library. Resolve both representations, but still require an
    # explicit audio element on the timeline before muxing it into the file.
    seen_audio_ids = {str(item.get("id")) for item in audio_candidates}
    audio_candidates.extend(
        item for item in project.media
        if str(item.get("kind", "")).casefold() in {"audio", "system", "microphone"}
        and str(item.get("id")) not in seen_audio_ids
    )
    seen_audio_paths: set[str] = set()
    for item in audio_candidates:
        if str(item.get("id")) not in placed_asset_ids:
            continue
        if not item.get("path"):
            continue
        audio_path = Path(str(item.get("path")))
        if not audio_path.is_file():
            warnings.append(f"Skipped missing audio sidecar: {audio_path}")
            continue
        if str(audio_path.resolve()) in seen_audio_paths:
            continue
        seen_audio_paths.add(str(audio_path.resolve()))
        audio_tracks.append({"path": str(audio_path)})
    media_by_id = {str(item.get("id")): item for item in project.media}
    camera_elements = [
        item for item in timeline_elements
        if str(item.get("kind", "")).casefold() in {"camera", "webcam"}
        or str(item.get("track", "")).casefold() == "camera"
    ]
    video_overlays = []
    for overlay in project.overlays:
        if str(overlay.get("kind", "")).casefold() != "webcam":
            continue
        media = media_by_id.get(str(overlay.get("asset_id", "camera-1")))
        camera_element = next(
            (item for item in camera_elements if str(item.get("asset_id")) == str(overlay.get("asset_id", "camera-1"))),
            None,
        )
        if camera_element is None:
            continue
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
            "start_us": int(camera_element.get("start_us", overlay.get("start_us", 0))),
            "end_us": int(camera_element.get("end_us", overlay.get("end_us", project.duration_us))),
            "fit": str(overlay.get("fit", "fit")),
            "frame": str(overlay.get("frame", "rounded")),
            "mirror": bool(overlay.get("mirror", False)),
            "rotation": int(overlay.get("rotation", 0) or 0),
            "flip_vertical": bool(overlay.get("flip_vertical", False)),
        })
    cursor_style = project.style.get("cursor", {})
    cursor_items = [
        {
            "time_us": int(sample.time_us),
            "u": float(sample.u),
            "v": float(sample.v),
            "event": str(sample.event),
        }
        for sample in smooth_cursor(project.cursor)
    ]
    screen_placed = any(
        str(item.get("asset_id")) == str(next((media.get("id") for media in project.media if media.get("kind") == "screen"), "screen-1"))
        and str(item.get("track", "video")).casefold() == "video"
        for item in timeline_elements
    )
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
        str(project.cursor_mode).casefold() in {"still", "follow", "cursor-follow"} and screen_placed,
        prefer_hardware,
        cursor_items if screen_placed else [],
        str(cursor_style.get("effect", "none")),
        float(cursor_style.get("size", 1.0)),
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

    # Capture files are library assets. Nothing is rendered until the user
    # explicitly places an element on a timeline track.
    edited = bool(project.elements)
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
