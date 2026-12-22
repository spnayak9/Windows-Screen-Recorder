# Master Prompt for OpenAI Codex

You are the principal architect and implementation lead for a new proprietary Windows desktop screen-recording and auto-zoom editor. Build from an empty repository using only this prompt and the other files in `implementation_safe/`. You must not access, request, or depend on the Recordly repository.

## Clean-room and legal constraints

- Do not copy, translate, adapt, or imitate source code, comments, assets, schemas, distinctive names, or repository structure from Recordly.
- Do not add AGPL-3.0 Recordly code or assets to this project.
- Use only the functional requirements, established mathematics, synthetic examples, and independently designed boundaries in this directory.
- When a behavior is ambiguous, choose an original implementation and document the choice.
- Do not claim legal clearance. Keep a decision log and stop release packaging when a dependency, codec, model, font, icon, or Qt/FFmpeg configuration lacks approval.

## Product objective

Create a local-first Windows x64 studio that records displays, windows, and regions at 30/60 FPS, captures system/microphone audio, records cursor telemetry without baking in the OS cursor, provides a non-destructive multi-track editor with editable zoom suggestions, and exports validated MP4 videos. Optional local transcription must not be required for ordinary use.

## Required stack

- C++20, MSVC, Windows SDK, C++/WinRT, Direct3D 11, Windows Graphics Capture, Media Foundation, WASAPI, CMake, Ninja, and pybind11.
- Python 3.11+, PySide6, a typed application/domain model, pytest, and a packaging strategy that embeds the runtime.
- FFmpeg only as an independently audited external executable or approved library configuration.
- Optional faster-whisper/CTranslate2 behind a feature boundary.

## Repository scaffold

Create an original structure:

```text
screen-studio/
  native/include/studio_native/
  native/src/{capture,graphics,encoding,audio,telemetry,sync,session,diagnostics}
  native/bindings/
  native/tests/
  application/{ui,controllers,services,models,timeline,playback,rendering,cursor,automation,export,transcription,projects,settings,diagnostics}
  schemas/
  tests/{unit,integration,ui,fixtures}
  benchmarks/
  packaging/
  docs/
  licenses/
  CMakeLists.txt
  CMakePresets.json
  pyproject.toml
  AGENTS.md
  README.md
```

Keep native code, Python domain code, widgets, and subprocess orchestration separated by interfaces. Do not organize modules after the reference repository.

## Milestone protocol

Implement the following milestones in order. For each milestone:

1. State the objective and touched modules.
2. Add the smallest production-quality implementation.
3. Add unit/integration tests and fixtures.
4. Build and run the tests.
5. Record results, known limitations, and dependency/license decisions.
6. Do not start the next milestone until the completion gate passes.

### 1. Environment and scaffold

Set up pinned Python, CMake presets, MSVC detection, formatting/linting, pytest, CTest, logging, and a CI skeleton. Gate: clean configure/build and a trivial Python/native test pass.

### 2. Native build system

Create a C++20 library and test executable with warning levels, sanitizable ownership, Release/RelWithDebInfo presets, and Windows SDK feature checks. Gate: reproducible native build on a clean Windows runner.

### 3. pybind11 integration

Expose typed capability/session records, GIL-safe long calls, bounded event polling, cancellation, ABI/version checks, and structured native errors. Gate: Python can probe capabilities and stop a no-op session without leaks.

### 4. Windows Graphics Capture

Implement display/window/region source resolution with high-DPI and virtual-desktop mapping. Disable OS cursor compositing when supported. Handle source closure, resize, and device-loss errors. Gate: real capture smoke test produces a cursor-free frame stream.

### 5. Direct3D 11 processing

Implement texture pooling, crop, even-dimension handling, color-format conversion, and bounded backpressure without Python frame callbacks. Gate: 10-minute synthetic/full-screen capture has measured queue bounds and no sustained unexplained drops.

### 6. Media Foundation encoding

Implement H.264 recording to a temporary file, timestamp monotonicity, flush/finalize, validation, and hardware/software selection diagnostics. Gate: output plays in Windows Media Player and a second independent probe.

### 7. WASAPI audio

Implement loopback and microphone pipelines, endpoint enumeration, format conversion, QPC timestamps, bounded buffering, disconnect handling, and separate sidecars/tracks. Gate: dual-tone A/V test meets the documented drift budget.

### 8. Cursor telemetry

Implement explicit-session low-level mouse telemetry, cursor state sampling, button/wheel events, coordinate mapping, versioned append-safe persistence, and privacy exclusions. Gate: synthetic and real hook tests show no telemetry outside recording and no keyboard/clipboard data.

### 9. Synchronization

Implement the QPC conversion, pause table, audio drift policy, frame/audio/cursor time mapping, and diagnostics. Gate: seek/replay/export of a synthetic session is deterministic.

### 10. Recording session management

Implement state machine, countdown, pause/resume, stop, cancellation, low-disk warnings, interruption recovery, and session manifest. Gate: forced process termination recovers or preserves a valid partial artifact.

### 11. Python recording interface

Build the PySide6 source/device configuration UI with validation, audio meters, countdown, status, storage checks, and visible recording indicator. Gate: UI never blocks during capture and all controls map to typed commands.

### 12. Project management

Implement the new `.screenstudio` schema, validation, migrations, relative/approved media references, atomic writes, backups, autosave, recovery, and relinking. Gate: corrupted/truncated files do not execute or overwrite good projects.

### 13. Multi-track timeline

Implement primary clips plus audio, webcam, cursor, camera, captions, and overlay tracks. Add trim, split, reorder, speed, selection, snapping, lock/visibility, undo/redo, and keyboard navigation. Gate: property tests preserve source-time mapping through edit sequences.

### 14. Media playback

Implement the playback clock, proxy generation, seeking, frame stepping, audio sync, and source-time projection. Gate: long timeline seeks remain responsive and accurately report playhead state.

### 15. Cursor smoothing

Implement the documented second-order response with bounded time steps, deterministic reset, safe viewport clamping, and click approach behavior only if specified by the product settings. Gate: math golden tests pass for normal, abrupt, missing, duplicate, and backward-time inputs.

### 16. Automatic zoom

Implement independently designed event scoring, grouping, focus clamping, readable timing, reserved-span handling, idempotent analysis, and editable suggestion metadata. Gate: rapid-click and no-telemetry tests meet acceptance criteria.

### 17. Manual keyframe editing

Add camera keyframes/regions with focus, scale, easing, duration, enable/disable, and delete controls. Gate: manual edits override automatic suggestions predictably and serialize across reopen.

### 18. Preview compositing

Implement the shared render plan and GPU preview layer order: background, source, camera, cursor, click effects, webcam, captions, annotations. Gate: preview fixtures match expected matrices/timestamps and recover from graphics context loss.

### 19. Background and visual styling

Implement solid/gradient/image/video backgrounds, padding, crop/aspect ratio, rounded corners, shadows, webcam mask/position/mirror, text/arrows/images/blur. Gate: styles are represented in the render plan and tested at multiple resolutions.

### 20. Audio editing

Implement independent mic/system/imported audio tracks, trim, move, gain, mute, normalization policy, waveform proxies, and final mix. Gate: the preview and export mix use the same routing plan.

### 21. FFmpeg export

Implement safe process invocation, render-plan compilation, decode/composition, audio mix, H.264/AAC MP4, progress, cancellation, cleanup, validation, and fallback. Gate: a validated output matches preview semantics and no shell injection is possible.

### 22. Local AI transcription

Add optional model catalog/download/checksum/license metadata, CPU/GPU inference, cancellation, word timings, caption editing, SRT/VTT export, and offline behavior. Gate: uninstalling the AI extra does not break recording/editor/export.

### 23. Logging and diagnostics

Implement structured logs, session/job IDs, native error codes, performance counters, rotating retention, and a user-reviewable diagnostic bundle. Gate: sensitive content is excluded by automated tests.

### 24. Performance optimization

Benchmark entry, mainstream, and high-performance profiles. Optimize only after profiling. Gate: publish measured results with hardware/build metadata; do not relabel targets as results.

### 25. Automated testing

Run C++ unit, Python unit, binding, hardware integration, UI, recovery, security, fuzz, long-duration, and packaging tests. Gate: no P0 regression and all critical acceptance tests have evidence.

### 26. Windows packaging

Create a signed x64 installer with embedded Python/native dependencies, approved media binaries, notices, SBOM, update verification, upgrade/uninstall, and offline launch test. Gate: artifact inspection matches the SBOM.

### 27. Commercial licensing verification

Freeze exact dependency versions and FFmpeg configuration, obtain license notices/source obligations, audit models/codecs/fonts/icons, and obtain professional review. Gate: no unresolved “pending” item enters Release.

### 28. Release readiness

Run the complete matrix on supported Windows 10/11 builds and GPUs, review privacy/security, verify crash recovery, sign artifacts, and create a release report. Gate: definition of done below is fully checked.

## Core data contracts

- `CaptureRequest`: source kind, physical geometry, FPS, encoder policy, audio devices, destination, and session options.
- `CaptureEvent`: timestamp, kind, stage, counters, recoverability, and sanitized details.
- `TelemetrySample`: session time, normalized position, visibility, cursor asset reference, and mouse transition.
- `Clip`: asset ID, timeline range, source range, playback rate, and audio policy.
- `CameraRegion`: timeline range, focus, scale, mode, easing, and provenance.
- `RenderPlan`: immutable source mappings, layers, transforms, audio routing, captions, and output settings.

## Definition of done

The application builds from a clean Windows checkout, passes all P0 tests, records and recovers real media, preserves A/V/cursor synchronization, produces validated MP4 output, has deterministic preview/export transforms, keeps telemetry private, ships only approved dependencies, and includes signed installer/SBOM/notices. Any unsupported hardware/API behavior is visible to the user and documented.
