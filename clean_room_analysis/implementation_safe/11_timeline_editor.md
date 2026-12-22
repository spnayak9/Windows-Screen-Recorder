# Timeline Editor

## Model

Use an ordered primary sequence plus independent overlay/audio tracks. A clip has timeline start/end, source in/out, playback rate, and source asset ID. The projection is:

`source_time = source_in + (timeline_time - timeline_start) * playback_rate`.

All non-primary regions use timeline coordinates. Cursor/zoom regions originating from source telemetry retain a source anchor until projected through the clip map.

## Editing operations

Implement commands for trim, split, delete, reorder, move, speed, mute, volume, add/remove zoom, add keyframe, annotation edit, caption edit, and track visibility/lock. Each command is reversible and serializable for undo/redo.

## UX requirements

- Frame-accurate playhead and keyboard stepping.
- Horizontal zoom and scroll with stable playhead location.
- Snapping to clip and region boundaries with a visible guide.
- Dragging preserves duration unless the user grabs a resize handle.
- Locked tracks cannot mutate through drag or keyboard commands.
- Multi-selection applies only operations that are valid for every selected item.
- A pending long-running operation never blocks the editor thread.

## Acceptance behavior

After any edit, preview, cursor, audio, captions, and zoom transforms must resolve from the same timeline time. Save/reopen must preserve item order, source mappings, durations, and undo baseline semantics.
