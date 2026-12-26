from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess

from .media_tools import MediaToolNotFoundError, resolve_media_tool
from .models import Project
from .render_plan import write_render_plan


@dataclass(frozen=True)
class ExportResult:
    output_path: Path
    render_plan_path: Path
    backend: str
    command: tuple[str, ...] = ()


def find_ffmpeg() -> str | None:
    try:
        return resolve_media_tool("ffmpeg")
    except MediaToolNotFoundError:
        return None


def _camera_filter(project: Project) -> str | None:
    """Build a real crop/scale transform for auto-zoom regions.

    Screen capture remains native. Export is a separate concern: stream-copy
    cannot express an edit, so an edited project is re-encoded with a
    time-dependent crop expression while the render plan remains canonical.
    """
    if not project.cameras and not project.zoom_keyframes:
        return None
    # Commas are expression separators for FFmpeg but also filtergraph
    # separators. They must be escaped inside crop/if/min/max expressions.
    comma = r"\,"
    scale_expr, focus_u, focus_v = "1", "0.5", "0.5"
    for region in sorted(project.cameras, key=lambda item: item.start_us):
        start = max(0.0, region.start_us / 1_000_000)
        end = max(start, region.end_us / 1_000_000)
        scale_expr = f"if(between(t{comma}{start:.6f}{comma}{end:.6f}){comma}{region.scale:.6f}{comma}{scale_expr})"
        focus_u = f"if(between(t{comma}{start:.6f}{comma}{end:.6f}){comma}{region.u:.6f}{comma}{focus_u})"
        focus_v = f"if(between(t{comma}{start:.6f}{comma}{end:.6f}){comma}{region.v:.6f}{comma}{focus_v})"
    crop_w = f"iw/({scale_expr})"
    crop_h = f"ih/({scale_expr})"
    crop_x = f"max(0{comma}min(iw-{crop_w}{comma}({focus_u})*iw-{crop_w}/2))"
    crop_y = f"max(0{comma}min(ih-{crop_h}{comma}({focus_v})*ih-{crop_h}/2))"
    canvas = project.style.get("canvas", {})
    width = int(canvas.get("width", 1920))
    height = int(canvas.get("height", 1080))
    filter_graph = f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y},scale={width}:{height}"
    if str(project.cursor_mode).casefold() in {"still", "follow", "cursor-follow"}:
        # The native cursor is intentionally hidden during WGC capture. This
        # stable marker is the export-side equivalent until cursor sprite
        # compositing is moved into the native renderer.
        filter_graph += ",drawbox=x=iw/2-4:y=ih/2-4:w=8:h=8:color=white@0.95:t=fill"
    return filter_graph


def build_ffmpeg_command(project: Project, output_path: str | Path, ffmpeg: str = "ffmpeg") -> list[str]:
    """Build an export command for a real source asset and its camera edits."""
    source = next((item.get("path") for item in project.media if item.get("kind") == "screen"), None)
    if not source or str(source).startswith("synthetic://"):
        raise ValueError("a real screen media source is required for FFmpeg export")
    source_path = Path(source)
    if not source_path.is_file():
        raise FileNotFoundError(f"The recorded screen file does not exist: {source_path}")
    codec = str(project.export.get("video_codec", "libx264") or "libx264")
    transform = _camera_filter(project)
    if transform and codec == "copy":
        codec = "libx264"
    command = [ffmpeg, "-hide_banner", "-y", "-i", str(source_path)]
    if codec == "copy" and not transform:
        command.extend(["-c:v", "copy"])
    elif codec in {"libx264", "libx264_hq"}:
        command.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "18" if codec == "libx264_hq" else "23", "-pix_fmt", "yuv420p"])
    else:
        command.extend(["-c:v", codec, "-pix_fmt", "yuv420p"])
    if transform:
        command.extend(["-vf", transform])
    command.extend(["-movflags", "+faststart", str(output_path)])
    return command


def export_project(project: Project, output_path: str | Path, *, run_ffmpeg: bool = False) -> ExportResult:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    plan_path = output.with_suffix(output.suffix + ".render-plan.json")
    write_render_plan(project, plan_path)

    if run_ffmpeg:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg was not found. Set FFMPEG_PATH or place ffmpeg.exe in the Driver folder.")
        command = tuple(build_ffmpeg_command(project, output, ffmpeg))
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "FFmpeg returned no diagnostics")[-4000:]
            raise RuntimeError(f"FFmpeg export failed with code {completed.returncode}.\n{detail}")
        return ExportResult(output, plan_path, "ffmpeg", command)

    source = next((item.get("path") for item in project.media if item.get("kind") == "screen"), None)
    if source and not str(source).startswith("synthetic://"):
        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(f"The recorded screen file does not exist: {source_path}")
        if source_path.suffix.lower() != output.suffix.lower():
            raise RuntimeError("Native export currently supports lossless MP4 stream copy only; choose an MP4 output or explicitly enable the legacy FFmpeg exporter.")
        if _camera_filter(project) and (project.elements or project.zoom_keyframes):
            return export_project(project, output, run_ffmpeg=True)
        shutil.copyfile(source_path, output)
        return ExportResult(output, plan_path, "native-copy", ())

    # Synthetic/demo projects have no playable source. Keep the render plan as
    # the truthful artifact rather than manufacturing an invalid video file.
    return ExportResult(output, plan_path, "render-plan", ())
