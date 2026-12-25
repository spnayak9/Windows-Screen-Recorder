from __future__ import annotations

from dataclasses import asdict, dataclass
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import threading
import time
from typing import Any

from .media_tools import resolve_media_tool
from .models import CursorSample, Project
from .native_media import enumerate_sources as enumerate_native_sources, native_available


@dataclass(frozen=True, slots=True)
class MonitorTarget:
    index: int
    name: str
    left: int
    top: int
    width: int
    height: int
    primary: bool = False


@dataclass(frozen=True, slots=True)
class WindowTarget:
    handle: int
    title: str
    class_name: str = ""


def enumerate_monitors() -> list[MonitorTarget]:
    if native_available():
        payload = enumerate_native_sources()
        displays = payload.get("displays", [])
        if displays:
            return [
                MonitorTarget(
                    int(item.get("index", index)),
                    str(item.get("name", f"Display {index + 1}")),
                    int(item.get("left", 0)),
                    int(item.get("top", 0)),
                    int(item.get("width", 0)),
                    int(item.get("height", 0)),
                    bool(item.get("primary", False)),
                )
                for index, item in enumerate(displays)
            ]
    if not hasattr(ctypes, "windll"):
        return [MonitorTarget(0, "Display", 0, 0, 1280, 720, True)]
    user32 = ctypes.windll.user32

    class Rect(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", Rect), ("rcWork", Rect), ("dwFlags", wintypes.DWORD)]

    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(Rect), wintypes.LPARAM)
    result: list[MonitorTarget] = []

    def callback(handle, _hdc, _rect, _data):
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(MonitorInfo)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            rect = info.rcMonitor
            result.append(MonitorTarget(len(result), f"Display {len(result) + 1}", rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, callback_type(callback), 0)
    return result or [MonitorTarget(0, "Display", 0, 0, 1280, 720, True)]


def enumerate_windows() -> list[WindowTarget]:
    if native_available():
        payload = enumerate_native_sources()
        return [
            WindowTarget(index, str(item.get("title", "")))
            for index, item in enumerate(payload.get("windows", []))
            if str(item.get("title", "")).strip()
        ]
    if not hasattr(ctypes, "windll"):
        return []
    user32 = ctypes.windll.user32
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    result: list[WindowTarget] = []

    def callback(handle, _data):
        if not user32.IsWindowVisible(handle) or user32.IsIconic(handle):
            return True
        length = user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return True
        title_buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, title_buffer, length + 1)
        class_buffer = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(handle, class_buffer, len(class_buffer))
        title = title_buffer.value.strip()
        if title:
            result.append(WindowTarget(int(handle), title, class_buffer.value))
        return True

    user32.EnumWindows(callback_type(callback), 0)
    return result


def build_gdigrab_command(
    request: Any,
    output_path: Path,
    *,
    ffmpeg_path: str | None = None,
) -> list[str]:
    ffmpeg = resolve_media_tool("ffmpeg", ffmpeg_path)
    fps = max(1, int(request.fps))
    output = Path(output_path)
    command = [
        ffmpeg,
        "-hide_banner",
        "-y",
        "-f", "gdigrab",
        "-framerate", str(fps),
        "-draw_mouse", "0",
        "-probesize", "10M",
        "-rtbufsize", "512M",
    ]
    source_kind = str(request.source_kind).lower()
    if source_kind == "window":
        title = str(getattr(request, "window_title", "")).strip()
        if not title:
            raise ValueError("A visible window title is required for window capture")
        command.extend(["-i", f"title={title}"])
    elif source_kind in {"screen", "monitor"}:
        monitors = enumerate_monitors()
        selected = next((item for item in monitors if item.index == int(getattr(request, "monitor_index", -1))), None)
        if selected is not None:
            command.extend(["-offset_x", str(selected.left), "-offset_y", str(selected.top), "-video_size", f"{selected.width}x{selected.height}"])
        command.extend(["-i", "desktop"])
    else:
        raise ValueError(f"Unsupported screen capture source: {request.source_kind}")

    codec = str(getattr(request, "video_codec", "libx264") or "libx264")
    if codec == "copy":
        raise ValueError("Stream copy cannot be used for raw gdigrab input; choose software or hardware encoding")
    if codec in {"libx264", "libx264_hq"}:
        command.extend(["-c:v", "libx264", "-preset", "veryfast", "-crf", "18" if codec == "libx264_hq" else "23", "-pix_fmt", "yuv420p"])
    elif "nvenc" in codec:
        command.extend(["-c:v", codec, "-preset", "p4", "-rc", "vbr", "-cq", "19", "-b:v", "0", "-pix_fmt", "yuv420p"])
    elif "qsv" in codec:
        command.extend(["-c:v", codec, "-global_quality", "20", "-pix_fmt", "yuv420p"])
    elif "amf" in codec:
        command.extend(["-c:v", codec, "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20", "-pix_fmt", "yuv420p"])
    else:
        command.extend(["-c:v", codec, "-pix_fmt", "yuv420p"])
    command.extend(["-fps_mode", "cfr", str(output)])
    return command


class FFmpegScreenCaptureEngine:
    """Legacy but real Windows screen/window capture through FFmpeg gdigrab."""

    def __init__(self) -> None:
        self.active = False
        self.paused = False
        self.samples: list[CursorSample] = []
        self.started_ns = 0
        self.process: subprocess.Popen | None = None
        self.output_path: Path | None = None
        self.command: list[str] = []
        self._stderr_tail: list[str] = []
        self._stderr_thread: threading.Thread | None = None

    def start(self, request: Any) -> dict[str, Any]:
        request.output_dir.mkdir(parents=True, exist_ok=True)
        output = Path(getattr(request, "output_file", None) or request.output_dir / "screen.mkv")
        self.command = build_gdigrab_command(request, output, ffmpeg_path=getattr(request, "ffmpeg_path", None))
        self.process = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self._stderr_tail = []
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True, name="screen-capture-stderr")
        self._stderr_thread.start()
        self.active, self.paused = True, False
        self.samples = []
        self.started_ns = time.perf_counter_ns()
        self.output_path = output
        return {"backend": "ffmpeg-gdigrab", "output": str(output), "command": self.command}

    def _drain_stderr(self) -> None:
        if not self.process or not self.process.stderr:
            return
        for raw_line in self.process.stderr:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if line:
                self._stderr_tail.append(line)
                self._stderr_tail = self._stderr_tail[-80:]

    def record_cursor(self, u: float, v: float, event: str = "move", button: int | None = None, time_us: int | None = None) -> None:
        if self.active and not self.paused:
            elapsed = (time.perf_counter_ns() - self.started_ns) // 1000 if time_us is None else max(0, int(time_us))
            self.samples.append(CursorSample(elapsed, u, v, event, button).normalized())

    def pause(self) -> bool:
        return False

    def resume(self) -> bool:
        return False

    def stop(self, request: Any, duration_us: int | None = None) -> Project:
        if not self.active or self.process is None:
            raise RuntimeError("screen capture is not active")
        process = self.process
        try:
            if process.stdin:
                process.stdin.write(b"q\n")
                process.stdin.flush()
            return_code = process.wait(timeout=12)
        except (BrokenPipeError, OSError, subprocess.TimeoutExpired):
            process.terminate()
            try:
                return_code = process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                return_code = process.wait(timeout=5)
        if self._stderr_thread:
            self._stderr_thread.join(timeout=2)
        self.active = False
        duration = max(1, int(duration_us or (max((s.time_us for s in self.samples), default=0) + 1_000_000)))
        telemetry = request.output_dir / "cursor.telemetry.json"
        telemetry.write_text(json.dumps({"version": 1, "samples": [asdict(sample) for sample in self.samples]}, indent=2), encoding="utf-8")
        manifest = request.output_dir / "capture.manifest.json"
        manifest.write_text(json.dumps({"backend": "ffmpeg-gdigrab", "return_code": return_code, "duration_us": duration, "video_path": str(self.output_path), "command": self.command, "stderr_tail": self._stderr_tail}, indent=2), encoding="utf-8")
        if return_code != 0 or not self.output_path or not self.output_path.exists():
            tail = "\n".join(self._stderr_tail[-20:])
            raise RuntimeError(f"FFmpeg screen capture failed (code {return_code}).\n{tail}")
        project = Project(
            duration_us=duration,
            media=[{"id": "screen-1", "kind": "screen", "path": str(self.output_path)}],
            cursor=self.samples.copy(),
            clips=[],
        )
        project.export["video_codec"] = str(getattr(request, "video_codec", "libx264") or "libx264")
        project.export["fps"] = int(getattr(request, "fps", 60) or 60)
        return project
