# Feature Requirements Matrix

| ID | Requirement | Priority | Evidence class | Verification |
|---|---|---:|---|---|
| REC-001 | Select a display and record its physical pixel content. | P0 | Reference capability + target requirement | 10-minute capture at 30/60 FPS |
| REC-002 | Select a visible top-level window and reject invalid or moved targets. | P0 | Reference capability + target requirement | Window move/close test |
| REC-003 | Select a rectangle on one display and persist its physical bounds. | P0 | Reference capability + target requirement | Region capture geometry test |
| REC-004 | Provide countdown, pause, resume, stop, and cancellation states. | P0 | Reference capability + target requirement | State-machine tests |
| REC-005 | Keep source video free of the native cursor when the OS permits. | P0 | Reference capability + target requirement | Pixel inspection |
| REC-006 | Record system and microphone audio independently. | P0 | Reference capability + target requirement | Dual-track sync test |
| REC-007 | Recover a valid partial recording after interruption where possible. | P1 | Reference capability + target requirement | Kill-process recovery test |
| REC-008 | Show capture FPS, dropped frames, queue depth, and storage warnings. | P1 | Proposed enhancement | Diagnostics acceptance test |
| AUD-001 | Enumerate default and selectable WASAPI endpoints. | P0 | Target requirement | Device matrix |
| AUD-002 | Timestamp audio against the recording session clock. | P0 | Target requirement | A/V drift test |
| AUD-003 | Handle endpoint disconnection and format negotiation. | P1 | Target requirement | Disconnect/reconnect test |
| CUR-001 | Capture normalized cursor position samples only while recording. | P0 | Reference capability + target requirement | Privacy and telemetry test |
| CUR-002 | Capture button down/up, wheel, visibility, shape, and hotspot metadata where available. | P1 | Target requirement | Synthetic hook event test |
| CUR-003 | Ignore or redact keyboard contents, clipboard contents, and unrelated input. | P0 | Target requirement | Privacy audit |
| CUR-004 | Reconstruct cursor sprites and click effects at export time. | P0 | Reference capability + target requirement | Render comparison |
| CUR-005 | Provide deterministic smoothing that resets correctly after seeks. | P0 | Reference capability + target requirement | Golden math tests |
| ZOM-001 | Generate editable zoom suggestions from explicit interaction events. | P0 | Reference capability + target requirement | Synthetic telemetry test |
| ZOM-002 | Merge nearby events and suppress camera chatter. | P0 | Reference capability + target requirement | Rapid-click acceptance test |
| ZOM-003 | Allow manual zoom blocks with editable time, focus, scale, and easing. | P0 | Reference capability + target requirement | UI and model tests |
| ZOM-004 | Clamp camera focus to valid crop bounds. | P0 | Reference capability + target requirement | Edge-focus tests |
| ZOM-005 | Support optional cursor-following while zoomed. | P1 | Reference capability + target requirement | Safe-zone playback test |
| TML-001 | Maintain a non-destructive primary clip sequence. | P0 | Reference capability + target requirement | Trim/split/reorder tests |
| TML-002 | Preserve source-time mapping through trims, splits, speed changes, and reordering. | P0 | Reference capability + target requirement | Mapping property tests |
| TML-003 | Provide video, system-audio, mic, webcam, cursor, zoom, captions, and overlay tracks. | P0 | Reference capability + target requirement | Track model tests |
| TML-004 | Support selection, multi-selection, snapping, trimming, splitting, movement, deletion, undo, and redo. | P0 | Reference capability + target requirement | Interaction suite |
| TML-005 | Keep preview and export on the same timeline clock. | P0 | Target requirement | Frame-accurate comparison |
| VIS-001 | Support solid/gradient/image/video backgrounds and per-side padding. | P1 | Reference capability + target requirement | Render tests |
| VIS-002 | Support rounded corners, shadows, crop, output aspect ratios, and webcam masks. | P1 | Reference capability + target requirement | Pixel fixtures |
| VIS-003 | Support text, arrows, image overlays, and privacy blur regions. | P1 | Reference capability + target requirement | Overlay tests |
| CAP-001 | Offer optional offline transcription with word timestamps. | P1 | Reference capability + target requirement | Model fixture test |
| CAP-002 | Edit caption text/timing and export SRT/VTT. | P1 | Reference capability + target requirement | Round-trip tests |
| EXP-001 | Export MP4 with H.264/AAC baseline support. | P0 | Reference capability + target requirement | Media probe and playback |
| EXP-002 | Probe hardware encoders and provide safe fallback. | P0 | Reference capability + target requirement | Encoder matrix |
| EXP-003 | Report progress, ETA, cancellation, cleanup, and final validation. | P0 | Reference capability + target requirement | Export lifecycle tests |
| PRJ-001 | Persist a versioned proprietary project format. | P0 | Reference capability + target requirement | Schema validation |
| PRJ-002 | Save atomically with backup and recovery generation. | P0 | Reference capability + target requirement | Power-loss simulation |
| PRJ-003 | Relink missing media only through explicit user approval. | P1 | Reference capability + target requirement | Path-security tests |
| SEC-001 | Keep media and AI processing local by default. | P0 | Target requirement | Network isolation test |
| SEC-002 | Validate project files and restrict subprocess arguments. | P0 | Target requirement | Fuzz/security tests |
| LIC-001 | Ship only dependencies and codec configurations approved for proprietary distribution. | P0 | Legal requirement | Release license gate |
