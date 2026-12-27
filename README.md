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
- native Media Foundation MP4 stream-copy for unchanged recordings and native decoded/cropped/re-encoded export for edited recordings;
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

The application does not invoke an external media process. Recording, camera
capture, audio capture, decoding, zoom compositing, and MP4 encoding use native
Windows APIs exposed by `capture_engine.pyd`.

Recording options are under **Capture → Recording settings** (or the settings
button on the recording HUD). The dialog exposes screen resolution and FPS,
native MP4/H.264 output, automatic or software Media Foundation transforms,
camera media type/FPS, camera input format, camera rotation and vertical flip,
and native WASAPI microphone PCM settings (44.1/48 kHz, mono/stereo, 16/24-bit
WAV). WGC screen frames do not require a decoder; the transform choice applies
to the camera source reader. Camera shape, fit, mirror, rotation, and flip are
stored as nondestructive editor overlay properties and are applied in both the
preview and native export.

After capture, files are listed in the editor's **Project Files** pane under
media categories and `Capture N` groups. Nothing is added to the timeline
automatically. Use a file's context menu, **Add selected to timeline**, or a
track's `+` button to place it at the start, end, or playhead. Use the
`capture.timeline.json` context action or **Auto-sync capture files** to add
available streams at their recorded synchronized offsets. Timeline blocks can
be dragged and edited from their context menu. If a requested camera sidecar
was not produced, export skips that optional overlay and reports a warning
instead of failing the whole screen export.

Each new capture is stored as `captures\Capture N\` with `screen record`,
`audio`, `camera`, `cursor movement`, and `auto-sync` subfolders. Single-click
an asset to open its native preview window; double-click it to add it at the
current playhead (or synchronize all available streams for an Auto-sync file).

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
Media Foundation. Native camera capture writes a synchronized `camera.mp4`
sidecar, and native WASAPI loopback/microphone capture writes `system-audio.wav`
and `microphone.wav` sidecars. The native Media Foundation exporter applies
camera-region and manual-keyframe transforms to the final MP4.

The build script automatically locates the Visual Studio x64 developer command
environment, so it does not require a manually opened Developer Command Prompt.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```
