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
- 23 Python unit tests and a PowerShell check script.
- C++20 native session/telemetry core with standalone CTest target.
- Visual Studio x64 Debug and Release builds verified; `screen_studio\capture_engine.cp313-win_amd64.pyd` loads through `NativeCaptureAdapter`.
- Native adapter round-trip and offscreen UI capture-cycle tests pass.
- Real full-desktop and visible-window capture through FFmpeg `gdigrab`, with cursor drawing disabled, monitor/window enumeration, and software/NVENC/QSV/AMF encoder options.
- FFmpeg export from a captured MKV to MP4, with actionable missing-source and encoder diagnostics.

## Remaining native media work

The project virtual environment contains CMake, Ninja, pybind11, PySide6, and pytest, and the installed Visual Studio Build Tools provide MSVC plus the Windows 11 SDK. The build commands are now working:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

The remaining production media work is a native WGC/D3D11 frame-acquisition
backend, WASAPI system/microphone tracks, low-level global input hooks, and
frame-level compositing of smoothed cursor sprites and zoom transforms. The
current `gdigrab` backend is the working legacy path and intentionally keeps
cursor telemetry separate from the captured pixels; the Python model and UI
are ready for the native media backends.
