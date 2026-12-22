# Reference Feature Inventory

This document is evidence about the reference product, not an implementation specification for the proprietary product. “Verified” means supported by repository documentation, tests, configuration, or named feature modules. “Inferred” means a behavior implied by implementation or test naming but not independently observed in a running release. “Unknown” means the clone does not establish the behavior.

| Area | Feature | Evidence classification | Sanitized behavior summary |
|---|---|---|---|
| Recording | Full display capture | Verified | A display can be selected and recorded through a platform-native path. |
| Recording | Window capture | Verified | A selected window can be recorded; geometry and focus failures are surfaced. |
| Recording | Fixed region capture | Verified | A rectangular display region can be recorded and cropped to even encoder dimensions. |
| Recording | Countdown | Verified | Recording can begin after a configurable countdown overlay. |
| Recording | Pause/resume | Verified | Pause intervals are removed from the active recording clock and telemetry clock. |
| Recording | System audio | Verified | Windows native capture can emit a separate system-audio sidecar. |
| Recording | Microphone audio | Verified | Windows native capture can emit a separate microphone sidecar, with fallback paths. |
| Recording | Webcam | Verified | Webcam preview, replacement, positioning, crop, mask, mirror, shadow, and zoom response exist. |
| Recording | Cursor-free source video | Verified | The Windows Graphics Capture session disables OS cursor compositing. |
| Recording | Interruption recovery | Verified | Partial recording files are preserved, validated, and recovered where possible. |
| Cursor | Normalized position | Verified | Cursor positions are stored relative to the capture source in normalized coordinates. |
| Cursor | Mouse button events | Verified | Down/up events distinguish primary, secondary, and middle buttons. |
| Cursor | Double-click classification | Verified | Nearby primary clicks are classified using a time and spatial threshold. |
| Cursor | Cursor visibility/type | Verified | Visibility transitions and cursor visual identifiers are represented in telemetry. |
| Cursor | Manual zoom marker | Verified | A user can mark a zoom location during recording through a shortcut. |
| Cursor | Cursor smoothing | Verified | Playback applies configurable dynamic smoothing and can reset on seeks/discontinuities. |
| Cursor | Click effects | Verified | Ripple/spotlight/burst/ring-like effects and click bounce settings are exposed. |
| Zoom | Automatic suggestions | Verified | Fresh recordings can receive interaction-based zoom suggestions from telemetry. |
| Zoom | Click clustering | Verified | Nearby interactions are grouped to avoid excessive camera movement. |
| Zoom | Dwell heuristics | Inferred | Dwell and post-click movement analysis exist, but the automatic path currently prioritizes explicit click events. |
| Zoom | Manual zoom blocks | Verified | Zoom blocks can be added, resized, repositioned, and focused manually. |
| Zoom | Transition envelope | Verified | Zoom strength has entry and exit ramps with configurable durations. |
| Zoom | Connected zoom movement | Verified | Nearby zoom regions may blend scale/focus to create a continuous move. |
| Timeline | Primary clip sequence | Verified | Primary footage is packed into a contiguous sequence with source-time mappings. |
| Timeline | Trim/split/reorder | Verified | Clip trimming, splitting, deletion, insertion, and speed changes are represented. |
| Timeline | Multi-track layout | Verified | Zoom, primary clips, audio, annotations, and captions have distinct timeline rows. |
| Timeline | Snapping | Verified | Editing blocks snap to nearby boundaries within a display-space tolerance. |
| Timeline | Undo/redo | Verified | Editing operations maintain a history and browser tests cover undo behavior. |
| Timeline | Audio placement | Verified | Imported audio retains an anchor and can be moved, trimmed, muted, or gain-adjusted. |
| Visuals | Backgrounds | Verified | Solid, gradient, image, wallpaper, and video backgrounds are supported. |
| Visuals | Padding/corners/shadow | Verified | Output canvas styling includes per-side padding, rounding, and shadow. |
| Visuals | Aspect ratio/crop | Verified | Crop and output dimensions can be changed for wide or vertical formats. |
| Visuals | Annotations | Verified | Text, arrows, images, blur/masks, and visibility timing are supported. |
| Captions | Local speech transcription | Verified | A local model is downloaded on first use and produces editable caption cues. |
| Captions | Caption animation/style | Verified | Caption font, color, size, timing, and entrance presentation are configurable. |
| Export | MP4 | Verified | Local MP4 export supports quality/resolution settings and progress. |
| Export | GIF | Verified | GIF export supports frame rate, size, looping, and size optimization. |
| Export | Hardware/native paths | Verified | Export probes hardware capabilities and has native/static-layout paths with fallback. |
| Projects | Project file | Verified | A versioned project file stores editor state and media references. |
| Projects | Atomic save/recovery | Verified | Project writes use staging, replacement, backup generations, and recovery reads. |
| Projects | Missing media/relink | Verified | Projects can report missing media and resolve approved/relinked sources. |
| Library | Project library | Verified | Recent projects, folders, thumbnails, sorting/search, and cleanup operations exist. |
| Sharing | Cloud share links/comments | Verified | The reference includes authenticated publishing and comments, but this is out of scope for the first proprietary release. |
| Privacy | Redaction scanning | Verified on limited platform | Automatic redaction/masks are documented for macOS; Windows parity is unknown. |
| Distribution | Installer/update | Verified | Electron Builder, Windows NSIS/ZIP, native helper packaging, and release checks exist. |
