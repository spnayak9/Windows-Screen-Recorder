# Automatic Zoom Mathematics

## Event scoring

Convert telemetry into candidate events with a score based on explicit click confidence, dwell duration, movement after the event, and proximity to a prior event. Explicit button-down events receive higher confidence than inferred dwell events. Text selection and dropdown-like movement may extend hold time but must not create a new camera target for every sample.

## Candidate grouping

Group events when their time gap is below a configurable merge window and their normalized spatial distance is below a configurable threshold. Choose the weighted centroid of the group as the focus and the highest-confidence event as the semantic anchor.

## Proposed timing model

For candidate time `t`, create a block `[a,b]` with:

- anticipation `L = clamp(lead_ms, 0, available_before_t)`;
- hold duration `H = base_hold + read_time(event_class)`;
- release `R = clamp(exit_ms, minimum_exit, available_after_t)`.

`a = t - L`, `b = t + H + R`.

Shorten or shift a block only when it would overlap a manual region, clip boundary, or another higher-confidence block. Never shorten an entry/exit below its minimum without marking the block as constrained.

## Camera transform

Represent a target as normalized focus `(u,v)` and scale `s >= 1`. The visible source rectangle has half-span `h = 1/(2s)` on the limiting output axis. Clamp focus to `[h, 1-h]` independently per axis. Interpolate focus and scale through a monotone easing function; optionally feed that target into the same critically damped camera solver used in preview/export.

## Safety rules

- Rapid clicks produce one readable move or a chain transition, not repeated full zooms.
- Automatic regions are editable, removable, and visually labeled as automatic.
- If telemetry is absent or invalid, create no suggestions.
- Re-running analysis is idempotent for a given source and settings fingerprint.
