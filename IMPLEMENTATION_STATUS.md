# Implementation Status

## Working now

- Python project model with versioned JSON persistence and atomic replacement.
- Cursor telemetry normalization and an analytic damped-spring smoothing model
  with bounded time steps.
- Auto-zoom grouping with click clustering, dwell candidates, strongest-focus,
  lead-in/delay/exit timing, animated camera entry/hold/exit, and manual zoom
  keyframe interpolation.
- Primary clip timeline with source-time mapping, split, trim, undo, and redo.
- Shared JSON render-plan generation for preview/export orchestration.
- Synthetic capture fallback that writes a session manifest and cursor telemetry.
- PySide6 project browser and dark editor shell with recent-project search,
  capture/source inspector tabs, camera/cursor/audio/caption/canvas/export
  controls, webcam overlay geometry, multi-track timeline, split/trim,
  auto-zoom, manual keyframes, and export-plan actions, plus a Tkinter
  development fallback.
- Headless `--demo` and `--export-plan` CLI commands.
- 32 Python unit tests and a PowerShell check script.
- C++20 native session/telemetry core with standalone CTest target.
- Visual Studio x64 Debug and Release builds verified; `screen_studio\capture_engine.cp313-win_amd64.pyd` loads through `NativeCaptureAdapter`.
- Native adapter round-trip and offscreen UI capture-cycle tests pass.
- Real display and visible-window capture through native Windows Graphics Capture
  and D3D11, with `IsCursorCaptureEnabled(false)`, a bounded frame queue, and
  Media Foundation H.264 output.
- Native low-level mouse hook telemetry with QPC timestamps in
  `cursor_events.bin`; the editor also stores normalized click/move telemetry.
- Native Media Foundation camera enumeration (stable symbolic links and media
  modes), WASAPI/MMDevice audio endpoint enumeration, and Media Foundation
  encoder inventory exposed to the PySide6 UI.
- FFmpeg-free MP4 stream-copy export for an unchanged native recording. The
  older FFmpeg export command remains opt-in for compatibility.
- Unified JSON timeline elements now back the editor tracks. Project files can
  be imported, placed, removed, edited, nudged, and reordered from a timeline
  context menu; a capture-session manifest records QPC-relative stream timing
  for auto-sync.
- The preview uses Qt's native media backend for real screen frames when a
  playable source exists and shows an explicit empty state otherwise. Still-
  cursor mode follows the smoothed source camera and centers the cursor.
- A recording HUD provides pause/resume, stop, duration, and settings controls.
  Windows requests `WDA_EXCLUDEFROMCAPTURE` for the HUD so it remains visible
  to the operator but is excluded from WGC frames.
- Edited projects with auto-zoom regions are routed to a transform-aware export
  command instead of silently copying the raw MP4; the shared render plan
  remains the contract for the future native compositor.
- The editor's right pane is now dedicated to project files, including recorded
  screen media, requested auxiliary streams, the capture sync manifest, import,
  timeline placement, and Auto-sync. Capture/cursor/camera/audio/canvas/export
  configuration lives in a separate settings window reachable from File,
  Capture, Settings, and the editor navigation.
- The recording HUD can be dragged by its title area while recording.

## Remaining native media work

The project virtual environment contains CMake, Ninja, pybind11, PySide6, and pytest, and the installed Visual Studio Build Tools provide MSVC plus the Windows 11 SDK. The build commands are now working:

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File .\scripts\build.ps1
```

The remaining production media work is native WASAPI system/microphone tracks
and camera stream muxing into the Media Foundation container, plus a native
frame compositor for smoothed cursor sprites, background/padding, and zoom
transforms. The native capture/session boundary and device capability contracts
are in place; requested camera/audio streams are currently represented in the
session manifest until those native muxers are completed.
