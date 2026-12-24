# Screen Studio

A clean-room, Windows-first screen recording/editor prototype. It contains:

- a C++20 core with a pybind11 `capture_engine` module boundary;
- a deterministic cursor smoothing and auto-zoom model;
- a non-destructive clip timeline with split/trim/undo/redo;
- versioned atomic project files and render-plan export;
- a PySide6 editor UI with preview, project open/save, timeline split/trim, capture controls, auto-zoom, and export-plan actions;
- real Windows desktop/window capture through the FFmpeg `gdigrab` backend, with monitor/window selection and software or hardware H.264 encoder selection;
- bundled FFmpeg discovery compatible with the Teleprompter Windows App layout (`Driver\ffmpeg.exe`), `FFMPEG_PATH`, and `PATH`;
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
overlay, and auto-zoom tools can be exercised immediately. Select **Entire
desktop** or **Window** in the **Capture source** panel, choose a monitor/window
and encoder, then use **Start capture** and **Stop**. The recording is written
as `screen.mkv`; **Export media** converts it to MP4.

If FFmpeg is installed somewhere else, set its path before launching:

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
The current real capture path uses FFmpeg `gdigrab` as a reliable legacy
backend. The synthetic backend never presents its JSON artifacts as a real
video file. Windows Graphics Capture/D3D11, Media Foundation/WASAPI, and
frame-level cursor/zoom compositing remain planned native production backends.

The build script automatically locates the Visual Studio x64 developer command
environment, so it does not require a manually opened Developer Command Prompt.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```
