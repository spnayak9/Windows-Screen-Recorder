# Screen Studio MVP

A clean-room, Windows-first screen recording/editor prototype. It contains:

- a C++20 core with a pybind11 `capture_engine` module boundary;
- a deterministic cursor smoothing and auto-zoom model;
- a non-destructive clip timeline with split/trim/undo/redo;
- versioned atomic project files and render-plan export;
- a PySide6 UI when installed, with a Tkinter fallback for development;
- standalone Python and C++ tests.

## Run checks

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\check.ps1
```

The Python checks use only the standard library. Native checks run when CMake and a C++20 compiler are available. PySide6 and pybind11 are optional until the native/UI environment is provisioned.

## Run the demo

```powershell
python -m screen_studio.main
```

Use the UI button to create a synthetic `.screenstudio` project and a JSON render plan under the system temporary directory. The current MVP deliberately keeps actual WGC/Media Foundation/FFmpeg integration behind the native capability boundary; those components require the Windows SDK, compiler, pybind11, and separately audited multimedia binaries.
