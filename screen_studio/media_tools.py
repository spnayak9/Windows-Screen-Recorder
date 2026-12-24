from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys


class MediaToolNotFoundError(RuntimeError):
    """Raised when the FFmpeg executable cannot be resolved."""


def _candidate_dirs() -> list[Path]:
    project_root = Path(__file__).resolve().parents[1]
    shared_root = project_root.parent
    candidates = [
        project_root / "Driver",
        project_root / "tools" / "ffmpeg" / "bin",
        project_root / "third_party" / "ffmpeg" / "bin",
        shared_root / "Teleprompter Windows App" / "Driver",
    ]
    packaged_root = getattr(sys, "_MEIPASS", None)
    if packaged_root:
        candidates.insert(0, Path(packaged_root) / "Driver")
    return candidates


def resolve_media_tool(name: str = "ffmpeg", explicit: str | None = None) -> str:
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError(f"Unsupported media tool: {name}")
    filename = f"{name}.exe" if os.name == "nt" else name
    if explicit and explicit != name:
        candidate = Path(os.path.expandvars(os.path.expanduser(explicit.strip().strip('"'))))
        if candidate.is_file():
            return str(candidate.resolve())
        found = shutil.which(str(candidate))
        if found:
            return str(Path(found).resolve())
        raise MediaToolNotFoundError(f"Configured {name} was not found: {candidate}")

    override = os.environ.get(f"{name.upper()}_PATH")
    if override:
        return resolve_media_tool(name, override)
    for directory in _candidate_dirs():
        candidate = directory / filename
        if candidate.is_file():
            return str(candidate.resolve())
    found = shutil.which(name)
    if found:
        return str(Path(found).resolve())
    raise MediaToolNotFoundError(
        f"{name} was not found. Put {filename} in Driver, set {name.upper()}_PATH, or add FFmpeg to PATH."
    )


def media_tool_version(name: str = "ffmpeg", explicit: str | None = None) -> tuple[str, str]:
    path = resolve_media_tool(name, explicit)
    completed = subprocess.run(
        [path, "-version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
        check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    first_line = next((line.strip() for line in completed.stdout.splitlines() if line.strip()), "")
    if completed.returncode != 0 or not first_line:
        raise MediaToolNotFoundError(completed.stderr.strip() or f"{path} did not report a version")
    return path, first_line
