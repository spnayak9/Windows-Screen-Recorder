# Product Requirements

## Objective

Build a Windows-first, local, proprietary desktop studio that records screen activity without baking in the operating-system cursor, reconstructs cursor motion during editing, creates editable camera/zoom suggestions, and exports polished videos.

## First-release scope

- Windows 10/11 x64, with a Windows 11 validation path for the newest capture APIs.
- Display, window, and rectangle capture.
- 30/60 FPS capture targets, 720p through 4K where hardware permits.
- Separate system-audio and microphone recording.
- Cursor/mouse telemetry collected only during an explicit session.
- Non-destructive timeline editing with trim, split, speed, audio, zoom, cursor, captions, and visual styling.
- Local MP4 export with a licensed/approved FFmpeg configuration or a native encoder path.
- Optional local transcription.
- Crash recovery, diagnostics, and signed Windows packaging.

## Non-goals for the first release

Cloud publishing, account systems, collaboration, Linux/macOS capture, automatic redaction, remote telemetry, and proprietary reference interoperability are excluded unless separately approved.

## Product principles

1. Capture data locally and minimize permissions.
2. Keep capture latency and memory bounded.
3. Make automatic edits suggestions, never irreversible transformations.
4. Use one authoritative timeline/render specification for preview and export.
5. Treat device loss, encoder failure, missing media, and low disk space as expected states.
6. Do not promise a performance level until measured on representative hardware.
7. Require legal review for Qt, FFmpeg, codecs, fonts, models, and installer contents.

## Evidence classification

The reference-only feature inventory informed the capability list. All module names, schemas, parameter defaults, and implementation decisions in this directory are new proposals. “Verified reference behavior” is not a claim that the new product may copy implementation details.
