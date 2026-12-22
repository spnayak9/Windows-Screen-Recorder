# Acceptance Criteria

## MVP gates

- A user can record a selected display/window/region for 10 minutes with no sustained queue growth on the supported baseline machine.
- Source video contains no native cursor when the WGC capability reports cursor suppression.
- Mic and system audio are independently playable and remain within the agreed drift budget.
- An interrupted recording either recovers a valid partial file or reports a preserved diagnostic artifact.
- Cursor telemetry is absent outside an authorized session and contains no keyboard/clipboard data.
- A project can be saved, reopened, migrated, and recovered after a simulated interrupted write.
- Trim/split/reorder/speed edits preserve source mapping and remain synchronized with audio, cursor, captions, and zoom.
- Automatic zoom suggestions are deterministic, editable, and suppressed when telemetry is absent.
- Preview and export match on transform matrices, timing, layer order, and representative pixels.
- Export cancellation leaves no corrupt final destination and preserves diagnostics.
- The installer works on supported Windows 10/11 x64 machines without developer tools installed.
- Dependency notices, SBOM, signatures, and licensing approvals are present.

## Commercial-release gates

Hardware matrix, long-duration stability, security fuzzing, crash recovery, localization/accessibility review, update signing, and professional legal review must all be complete.
