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

    def record_cursor(self, u: float, v: float, event: str = "move", button: int | None = None) -> None:
        if self.active and not self.paused:
            elapsed = (time.perf_counter_ns() - self.started_ns) // 1000
            self.samples.append(CursorSample(elapsed, u, v, event, button).normalized())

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

    def start(self, request: CaptureRequest) -> dict[str, Any]:
        native_request = self._module.CaptureRequest()
        native_request.output_dir = str(request.output_dir)
        native_request.source_kind = request.source_kind
        native_request.width = request.width
        native_request.height = request.height
        native_request.fps = request.fps
        if not self._engine.start(native_request):
            raise RuntimeError("native capture engine rejected the request")
        return {"backend": "capture_engine", "width": request.width, "height": request.height, "fps": request.fps}

    def record_cursor(self, time_us: int, u: float, v: float, event: str = "move", button: int = 0) -> None:
        sample = self._module.CursorEvent()
        sample.time_us, sample.u, sample.v, sample.type, sample.button = time_us, u, v, event, button
        if not self._engine.add_cursor_event(sample):
            raise RuntimeError("native capture engine rejected the cursor event")

    def stop(self, duration_us: int) -> bool:
        return bool(self._engine.stop(duration_us))


def create_engine() -> Any:
    try:
        import capture_engine  # type: ignore

        return NativeCaptureAdapter(capture_engine)
    except ImportError:
        return SyntheticCaptureEngine()
