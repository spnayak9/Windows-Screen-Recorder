# Implementation Status

## Working now

- Python project model with versioned JSON persistence and atomic replacement.
- Cursor telemetry normalization and deterministic damped-spring smoothing.
- Explicit-click auto-zoom grouping with camera focus clamping.
- Primary clip timeline with source-time mapping, split, trim, undo, and redo.
- Shared JSON render-plan generation for preview/export orchestration.
- Synthetic capture fallback that writes a session manifest and cursor telemetry.
- PySide6 editor UI with preview, project open/save, capture controls, timeline split/trim, auto-zoom, and export-plan actions, plus a Tkinter development fallback.
- Headless `--demo` and `--export-plan` CLI commands.
- 15 standard-library unit tests and a PowerShell check script.
- C++20 native session/telemetry core with standalone CTest target.

## Environment-gated next step

The project virtual environment now contains CMake, Ninja, pybind11, PySide6, and pytest. This current environment still has no MSVC/Clang C++ compiler or Windows SDK, so the C++ core and `capture_engine.pyd` cannot be compiled here. The next Windows development machine step is:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

Actual WGC frame acquisition, Media Foundation encoding, WASAPI capture, and FFmpeg frame compositing remain native integration work after the Windows toolchain is available. The Python model does not pretend that synthetic artifacts are real screen recordings.
