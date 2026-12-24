from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
from typing import Sequence

from .models import Project
from .render_plan import write_render_plan


@dataclass(frozen=True)
class ExportResult:
    output_path: Path
    render_plan_path: Path
    backend: str
    command: tuple[str, ...] = ()


def find_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def build_ffmpeg_command(project: Project, output_path: str | Path, ffmpeg: str = "ffmpeg") -> list[str]:
    """Build a conservative identity export command for a real source asset.

    Camera/cursor compositing is represented in the render plan and can be
    consumed by a future frame renderer. We never claim that a synthetic source
    is a playable recording.
    """
    source = next((item.get("path") for item in project.media if item.get("kind") == "screen"), None)
    if not source or str(source).startswith("synthetic://"):
        raise ValueError("a real screen media source is required for FFmpeg export")
    return [ffmpeg, "-y", "-i", str(source), "-c:v", "libx264", "-preset", "medium", "-pix_fmt", "yuv420p", str(output_path)]


def export_project(project: Project, output_path: str | Path, *, run_ffmpeg: bool = True) -> ExportResult:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    plan_path = output.with_suffix(output.suffix + ".render-plan.json")
    write_render_plan(project, plan_path)

    ffmpeg = find_ffmpeg()
    if run_ffmpeg and ffmpeg:
        command = tuple(build_ffmpeg_command(project, output, ffmpeg))
        subprocess.run(command, check=True)
        return ExportResult(output, plan_path, "ffmpeg", command)

    # The render plan is the honest artifact when no decoder/encoder is
    # installed or the project still points at the deterministic demo source.
    return ExportResult(output, plan_path, "render-plan", ())
