"""Native Windows source discovery used by the capture settings UI.

Actual recording is owned by ``capture_engine.pyd``.  This module intentionally
contains no subprocess-based media fallback: the application always uses the
Windows Graphics Capture and Media Foundation implementation.
"""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
from ctypes import wintypes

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


def cursor_position() -> tuple[int, int] | None:
    """Return the physical desktop cursor position through user32."""
    if not hasattr(ctypes, "windll"):
        return None
    point = wintypes.POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        return int(point.x), int(point.y)
    return None


def window_rect(handle: int) -> tuple[int, int, int, int] | None:
    """Return a visible window's physical desktop rectangle."""
    if not hasattr(ctypes, "windll") or not handle:
        return None
    rect = wintypes.RECT()
    if ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(handle)), ctypes.byref(rect)):
        return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    return None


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
