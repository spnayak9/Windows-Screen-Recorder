# Testing Strategy

## Layers

- C++ unit tests for time conversion, geometry, queue bounds, resource lifecycle, encoder state, and audio packet placement.
- Python unit tests for project schema, commands, timeline projection, smoothing, zoom generation, render plans, and migration.
- Binding tests for GIL release, typed errors, cancellation, ABI mismatch, and event draining.
- Integration tests with real WGC/WASAPI/Media Foundation on controlled Windows runners.
- UI tests for recording setup, timeline editing, preview, export, and recovery.
- Hardware matrix tests for integrated graphics, NVIDIA, AMD, Intel, multiple monitors, mixed DPI, and device loss.
- Security/fuzz tests for project JSON, telemetry, media paths, subprocess arguments, and malformed media.

## Required synthetic cases

Rapid clicks, slow/sudden motion, cursor outside region, negative monitor coordinates, DPI changes, source resize, mic disconnect, default-audio change, GPU loss, low disk space, encoder failure, interrupted recording, cancelled export, overlapping zooms, trimming, corrupt projects, and multi-hour sessions.

## Golden outputs

Use tiny synthetic frames, telemetry, audio tones, and captions. Compare transform matrices, timestamps, stream metadata, and bounded pixel regions; avoid relying solely on perceptual video similarity.
