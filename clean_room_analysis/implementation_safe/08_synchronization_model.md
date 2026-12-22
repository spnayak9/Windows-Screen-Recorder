# Synchronization Model

## Authoritative clock

At session start, record `qpc_origin` and `qpc_frequency`. Convert every native timestamp by:

`session_us = round((qpc_now - qpc_origin) * 1_000_000 / qpc_frequency)`.

The project clock is active recording time. Pause intervals are represented explicitly and removed from project time only after the user confirms pause/resume semantics.

## Conversion rules

- Video PTS: integer microseconds derived from frame acquisition QPC.
- Audio PTS: packet QPC start converted to session time; packet duration comes from sample count.
- Cursor event time: event QPC converted to session time, then mapped through the same pause/discontinuity table.
- Timeline time: source time projected through clip segments and playback speed.
- Export PTS: integer stream time base generated from the frozen render plan.

## Drift policy

Estimate audio-device drift from packet timestamps over windows of at least 5 seconds. Apply bounded resampling correction rather than repeated hard seeks. Record correction magnitude and residual drift. If correction exceeds a configurable safety limit, warn and preserve original sidecars for diagnosis.

## Determinism

All seeking and export recompute state from project time plus telemetry, not from the current preview frame. Any stateful spring/filter keeps a checkpoint policy or is re-simulated from a deterministic anchor before rendering a requested frame.
