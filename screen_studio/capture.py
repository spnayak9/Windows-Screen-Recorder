from __future__ import annotations

from dataclasses import dataclass
from dataclasses import asdict
import json
from pathlib import Path
import time
from typing import Any

from .models import CursorSample, Project


@dataclass
class CaptureRequest:
    output_dir: Path
    source_kind: str = "synthetic"
    width: int = 1280
    height: int = 720
    fps: int = 30
    system_audio: bool = False
    microphone: bool = False
    monitor_index: int = -1
    window_title: str = ""
    video_codec: str = "libx264"
    output_file: Path | None = None
    ffmpeg_path: str | None = None


class SyntheticCaptureEngine:
    """Deterministic fallback used when the native extension is unavailable."""

    def __init__(self) -> None:
        self.active = False
        self.paused = False
        self.samples: list[CursorSample] = []
        self.started_ns = 0

    def start(self, request: CaptureRequest) -> dict[str, Any]:
        request.output_dir.mkdir(parents=True, exist_ok=True)
        self.active, self.paused = True, False
        self.samples = []
        self.started_ns = time.perf_counter_ns()
        return {"backend": "python-synthetic", "width": request.width, "height": request.height, "fps": request.fps}

    def record_cursor(
        self,
        u: float,
        v: float,
        event: str = "move",
        button: int | None = None,
        time_us: int | None = None,
    ) -> None:
        if self.active and not self.paused:
            elapsed = (time.perf_counter_ns() - self.started_ns) // 1000 if time_us is None else max(0, int(time_us))
            self.samples.append(CursorSample(elapsed, u, v, event, button).normalized())

    def pause(self) -> bool:
        if not self.active or self.paused:
            return False
        self.paused = True
        return True

    def resume(self) -> bool:
        if not self.active or not self.paused:
            return False
        self.paused = False
        return True

    def stop(self, request: CaptureRequest, duration_us: int | None = None) -> Project:
        if not self.active:
            raise RuntimeError("capture is not active")
        duration_us = duration_us or max((s.time_us for s in self.samples), default=0) + 1_000_000
        telemetry = request.output_dir / "cursor.telemetry.json"
        telemetry.write_text(json.dumps({"version": 1, "samples": [asdict(s) for s in self.samples]}, indent=2), encoding="utf-8")
        manifest = request.output_dir / "capture.manifest.json"
        manifest.write_text(json.dumps({"backend": "python-synthetic", "duration_us": duration_us, "telemetry": telemetry.name}, indent=2), encoding="utf-8")
        self.active = False
        return Project(duration_us=duration_us, media=[{"id": "screen-1", "kind": "screen", "path": "synthetic://screen"}], cursor=self.samples.copy(), clips=[])


class NativeCaptureAdapter:
    """Small adapter for the optional compiled pybind11 engine."""

    def __init__(self, module: Any) -> None:
        self._engine = module.CaptureEngine()
        self._module = module
        self._request: CaptureRequest | None = None
        self._started_ns = 0

    def start(self, request: CaptureRequest) -> dict[str, Any]:
        request.output_dir.mkdir(parents=True, exist_ok=True)
        native_request = self._module.CaptureRequest()
        native_request.output_dir = str(request.output_dir)
        native_request.source_kind = request.source_kind
        native_request.width = request.width
        native_request.height = request.height
        native_request.fps = request.fps
        if not self._engine.start(native_request):
            raise RuntimeError("native capture engine rejected the request")
        self._request = request
        self._started_ns = time.perf_counter_ns()
        return {"backend": "capture_engine", "width": request.width, "height": request.height, "fps": request.fps}

    def record_cursor(
        self,
        u: float,
        v: float,
        event: str = "move",
        button: int | None = None,
        time_us: int | None = None,
    ) -> None:
        sample = self._module.CursorEvent()
        elapsed = (time.perf_counter_ns() - self._started_ns) // 1000 if time_us is None else max(0, int(time_us))
        sample.time_us, sample.u, sample.v, sample.type, sample.button = elapsed, u, v, event, button or 0
        if not self._engine.add_cursor_event(sample):
            raise RuntimeError("native capture engine rejected the cursor event")

    def pause(self) -> bool:
        return bool(self._engine.pause())

    def resume(self) -> bool:
        return bool(self._engine.resume())

    def stop(self, request: CaptureRequest, duration_us: int | None = None) -> Project:
        if not self._engine.stop(max(0, int(duration_us or 0))):
            raise RuntimeError("native capture engine failed to finalize")
        telemetry = request.output_dir / "cursor.telemetry.json"
        raw = json.loads(telemetry.read_text(encoding="utf-8")) if telemetry.exists() else {"samples": []}
        samples = [CursorSample(**item).normalized() for item in raw.get("samples", [])]
        final_duration = max(1, int(duration_us or (max((s.time_us for s in samples), default=0) + 1_000_000)))
        self._request = None
        return Project(
            duration_us=final_duration,
            media=[{"id": "screen-1", "kind": "screen", "path": str(request.output_dir / "screen.mp4")}],
            cursor=samples,
            clips=[],
        )


def create_engine(request: CaptureRequest | None = None) -> Any:
    if request is not None and request.source_kind in {"screen", "monitor", "window"}:
        from .screen_capture import FFmpegScreenCaptureEngine

        return FFmpegScreenCaptureEngine()
    try:
        from . import capture_engine  # type: ignore

        return NativeCaptureAdapter(capture_engine)
    except ImportError:
        try:
            import capture_engine  # type: ignore

            return NativeCaptureAdapter(capture_engine)
        except ImportError:
            return SyntheticCaptureEngine()
