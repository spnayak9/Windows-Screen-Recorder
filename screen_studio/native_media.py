"""Python adapter for the native Windows Media Foundation/WGC module."""

from __future__ import annotations

import json
from typing import Any


def _module() -> Any:
    try:
        from . import capture_engine  # type: ignore
    except ImportError:
        import capture_engine  # type: ignore
    return capture_engine


def native_available() -> bool:
    try:
        module = _module()
        return hasattr(module, "enumerate_sources_json") and hasattr(module, "CaptureEngine")
    except ImportError:
        return False


def enumerate_sources() -> dict[str, list[dict[str, Any]]]:
    module = _module()
    payload = json.loads(module.enumerate_sources_json())
    return {
        "displays": list(payload.get("displays", [])),
        "windows": list(payload.get("windows", [])),
        "cameras": list(payload.get("cameras", [])),
        "audio": list(payload.get("audio", [])),
    }


def enumerate_encoders() -> list[dict[str, Any]]:
    module = _module()
    return list(json.loads(module.enumerate_encoders_json()))
