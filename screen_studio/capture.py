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
    encoder_name: str = "native_h264_auto"
    quality_mode: str = "high"
    video_format: str = "mp4_h264"
    decoder_mode: str = "auto"
    microphone_id: str = ""
    microphone_sample_rate: int = 48000
    microphone_channels: int = 2
    microphone_bits: int = 16
    microphone_format: str = "wav_pcm"
    camera_id: str = ""
    camera_width: int = 0
    camera_height: int = 0
    camera_fps: int = 0
    camera_format: str = "auto"
    camera_decoder_mode: str = "auto"
    camera_rotation: int = 0
    camera_flip_horizontal: bool = False
    camera_flip_vertical: bool = False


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
        if hasattr(native_request, "output_file"):
            native_request.output_file = str(request.output_file or request.output_dir / "screen.mp4")
            native_request.monitor_index = request.monitor_index
            native_request.window_title = request.window_title
            native_request.encoder_name = request.encoder_name or "native_h264_auto"
            native_request.quality_mode = request.quality_mode or "high"
            native_request.video_format = request.video_format or "mp4_h264"
            native_request.decoder_mode = request.decoder_mode or "auto"
            native_request.capture_system_audio = request.system_audio
            native_request.capture_microphone = request.microphone
        native_request.microphone_id = request.microphone_id
        if hasattr(native_request, "microphone_sample_rate"):
            native_request.microphone_sample_rate = request.microphone_sample_rate
            native_request.microphone_channels = request.microphone_channels
            native_request.microphone_bits = request.microphone_bits
            native_request.microphone_format = request.microphone_format
        if hasattr(native_request, "camera_id"):
            native_request.camera_id = request.camera_id
            native_request.camera_width = request.camera_width
            native_request.camera_height = request.camera_height
            native_request.camera_fps = request.camera_fps
            native_request.camera_format = request.camera_format
            native_request.camera_decoder_mode = request.camera_decoder_mode
            native_request.camera_rotation = request.camera_rotation
            native_request.camera_flip_horizontal = request.camera_flip_horizontal
            native_request.camera_flip_vertical = request.camera_flip_vertical
        if not self._engine.start(native_request):
            detail = self._engine.last_error() if hasattr(self._engine, "last_error") else "native capture engine rejected the request"
            raise RuntimeError(detail or "native capture engine rejected the request")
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
            detail = self._engine.last_error() if hasattr(self._engine, "last_error") else ""
            raise RuntimeError(detail or "native capture engine failed to finalize")
        telemetry = request.output_dir / "cursor.telemetry.json"
        raw = json.loads(telemetry.read_text(encoding="utf-8")) if telemetry.exists() else {"samples": []}
        samples = [CursorSample(**item).normalized() for item in raw.get("samples", [])]
        final_duration = max(1, int(duration_us or (max((s.time_us for s in samples), default=0) + 1_000_000)))
        self._request = None
        return Project(
            duration_us=final_duration,
            media=[{"id": "screen-1", "kind": "screen", "path": str(request.output_file or request.output_dir / "screen.mp4")}],
            cursor=samples,
            clips=[],
        )


def create_engine(request: CaptureRequest | None = None) -> Any:
    try:
        from . import capture_engine  # type: ignore
        if request is not None and request.source_kind in {"screen", "monitor", "window"}:
            if not hasattr(capture_engine, "enumerate_sources_json"):
                raise RuntimeError("The native capture module is outdated. Rebuild it with the Windows WGC backend.")
            return NativeCaptureAdapter(capture_engine)
        return NativeCaptureAdapter(capture_engine)
    except ImportError:
        try:
            import capture_engine  # type: ignore
            if request is not None and request.source_kind in {"screen", "monitor", "window"}:
                if not hasattr(capture_engine, "enumerate_sources_json"):
                    raise RuntimeError("The native capture module is outdated. Rebuild it with the Windows WGC backend.")
            return NativeCaptureAdapter(capture_engine)
        except ImportError:
            if request is not None and request.source_kind in {"screen", "monitor", "window"}:
                raise RuntimeError("Native Windows capture is unavailable. Build capture_engine.pyd before recording.")
            return SyntheticCaptureEngine()
