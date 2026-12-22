# Independent System Architecture

## Process layout

```text
PySide6 desktop process
  ├─ application services and state model
  ├─ timeline/editor domain
  ├─ preview renderer and playback clock
  ├─ export job coordinator
  └─ pybind11 adapter ── bounded command/event channel ── capture_engine.pyd
                                                        ├─ WGC + D3D11
                                                        ├─ MF encoder
                                                        ├─ WASAPI system/mic
                                                        └─ session telemetry writer
```

The Python process owns user intent, project state, undo/redo, and orchestration. The native module owns high-rate capture and device resources. Full-resolution frames never cross the Python boundary during capture.

## Domains

- `capture`: source selection, session state, capability probing.
- `native_adapter`: typed pybind11 calls, event translation, cancellation.
- `project`: versioned schema, migrations, atomic persistence, media relinking.
- `timeline`: immutable edit commands, source/time mapping, track state.
- `motion`: cursor filters, camera targets, deterministic sampling.
- `preview`: GPU-backed composition and proxy playback.
- `export`: render-plan generation, FFmpeg process control, validation.
- `transcription`: optional model lifecycle and caption editing.
- `diagnostics`: structured events, session reports, performance counters.

## Boundary rules

1. Widgets call application commands; they do not call FFmpeg, WASAPI, or pybind11 directly.
2. The native module exposes data-oriented contracts, not UI concepts.
3. Export consumes a frozen render plan and never reads mutable widget state.
4. Preview and export share transform/effect definitions and numerical test vectors.
5. Project schema stores intent and references, not transient GPU objects or process handles.
6. Every asynchronous job has cancellation, progress, error, and cleanup semantics.
