# Cursor and Mouse Telemetry

## Privacy boundary

Telemetry starts only after the user presses Record and ends during finalization. It must never collect keyboard text, clipboard data, password fields, or unrelated background activity. A visible recording indicator and settings explanation are required.

## Event contract

Each sample contains:

- session-relative nanoseconds or microseconds;
- source identifier and coordinate-space version;
- normalized `u,v` position in `[0,1]` when valid;
- visibility state when it changes;
- cursor asset ID/hotspot when available;
- button down/up and wheel events without keyboard data;
- QPC frequency and session origin in the manifest.

Use a compact binary stream with a JSON manifest, or newline-delimited JSON for the first prototype. The format must be versioned, length-delimited, append-safe, and recoverable after a partial write.

## Hook behavior

Use a dedicated low-level mouse-hook/message-loop thread. Hook callbacks enqueue minimal POD events and do not perform file I/O, GPU work, or Python calls. `GetCursorInfo` and cursor-icon inspection are sampled at a bounded rate, with change detection to avoid repeated asset writes.

## Coordinate handling

Store physical capture-source coordinates after resolving virtual desktop origin and DPI. Maintain a mapping record for display/window/region capture, including negative virtual coordinates and monitor scale. Never infer a different monitor merely because the pointer moved outside an opaque source.
