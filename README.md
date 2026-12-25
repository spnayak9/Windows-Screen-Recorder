# Screen Studio

A clean-room, Windows-first screen recording/editor prototype. It contains:

- a C++20 core with a pybind11 `capture_engine` module boundary;
- an analytic cursor smoothing and Recordly-derived auto-zoom model;
- a non-destructive clip timeline with split/trim/undo/redo;
- versioned atomic project files and render-plan export;
- a PySide6 editor UI with preview, project open/save, timeline split/trim, capture controls, auto-zoom, and export-plan actions;
- native Windows Graphics Capture + Direct3D 11 monitor/window capture, with the OS cursor hidden from pixels;
- Media Foundation H.264 output with automatic hardware-transform selection, software fallback, and high/maximum quality profiles;
- native Media Foundation camera capability discovery and WASAPI endpoint discovery, including stable IDs and advertised formats;
- QPC-based low-level mouse telemetry in `cursor_events.bin` plus normalized editor telemetry for auto-zoom;
- FFmpeg-free native MP4 stream-copy export; the old FFmpeg exporter remains available only when explicitly requested by code;
- a Tkinter fallback for development when PySide6 is unavailable;
- standalone Python and C++ tests.

## Run checks

```powershell
& .\.venv\Scripts\python.exe scripts\check.py
```

Or use the full PowerShell check, which also compiles native code when a C++20
compiler is installed:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1
```

The Python checks use the project virtual environment. Native checks run when CMake and a C++20 compiler are available. The checked-in scripts automatically locate the Visual Studio x64 developer environment.

## Launch the desktop editor

```powershell
& .\.venv\Scripts\python.exe -m screen_studio.main
```

The editor opens with a deterministic project so the preview, timeline, cursor
overlay, and auto-zoom tools can be exercised immediately. Select **Display** or
**Window** in the **Capture source** panel, choose a target and native encoder,
then use **Start capture** and **Stop**. The native recording is written as
`screen.mp4` together with `cursor_events.bin`, `cursor.telemetry.json`, and a
capture manifest.

The normal capture/export path does not require FFmpeg. If you explicitly use
the legacy FFmpeg exporter, set its path before launching:

```powershell
$env:FFMPEG_PATH = 'C:\path\to\ffmpeg.exe'
& .\.venv\Scripts\python.exe -m screen_studio.main
```

## Headless commands

Create a project and render plan without opening a window:

```powershell
& .\.venv\Scripts\python.exe -m screen_studio.main --demo --output .\build\demo-output
```

Open an existing project:

```powershell
& .\.venv\Scripts\python.exe -m screen_studio.main --project .\build\demo-output\demo.screenstudio
```

Regenerate a render plan:

```powershell
& .\.venv\Scripts\python.exe -m screen_studio.main --project .\build\demo-output\demo.screenstudio --export-plan --output .\build\demo-output\render-plan.json
```

## Native build

The C++20 target builds the session/telemetry core and emits
`screen_studio\capture_engine.pyd` when Python development headers and pybind11
are available. Debug and Release builds have been verified with Visual Studio
Build Tools.
The real capture path uses Windows Graphics Capture, D3D11 staging textures, and
Media Foundation; FFmpeg `gdigrab` is retained only as a legacy test/helper path
and is not selected by `create_engine` for display/window capture. Native camera
and WASAPI discovery is wired into the UI. Native camera/audio multiplexing and
frame-level cursor/zoom compositing are the next media milestones; until then,
the render plan remains the truthful artifact for transformed exports.

The build script automatically locates the Visual Studio x64 developer command
environment, so it does not require a manually opened Developer Command Prompt.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```
