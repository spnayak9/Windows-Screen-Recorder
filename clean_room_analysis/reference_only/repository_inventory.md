# Reference Repository Inventory

## Scope and provenance

- Repository: local clone at `C:\Offline Documents\Shared\Recodly clone\Recordly`
- Git commit: `d6efddf035b7ab7b4470c78f39d6d680cabbf41b`
- Git description: `v2.0.0-287-gd6efddf0`
- Remote: `https://github.com/spnayak9/Recordly`
- Working tree: clean at inspection time
- Package version: `2.0.0`
- License observed: GNU AGPL-3.0 in `LICENSE.md`
- Inspection date: 2026-12-22

The clone was accessed read-only. No source, asset, license, or configuration file in the clone was modified.

## Tracked repository shape

The repository contains 3,051 tracked files. The dominant groups are:

| Group | Tracked files | Functional role |
|---|---:|---|
| `src/` | 1,654 | React editor, recording UI, playback, state, rendering, project models |
| `electron/` | 539 | Main process, IPC, native helpers, recording lifecycle, export orchestration |
| `services/` | 296 | Share/cloud services and MCP integration |
| `tests/` | 283 | Browser/UI fixtures and end-to-end scenarios |
| `public/` | 97 | Wallpapers and web/static resources |
| `scripts/` | 48 | Native helper builds, packaging, release and diagnostics scripts |
| `docs/` | 43 | Product and engineering documentation |
| `build/` | 22 | Packaging, installer, and legal build inputs |
| `.github/` | 18 | CI, release, quality, and issue workflows |
| `icons/` | 13 | Product icon resources |

The primary language/configuration counts are approximately 1,608 TypeScript files, 316 TSX files, 227 JSON files, 181 SVG files, 117 MJS files, 43 Markdown files, 14 C++ files, 13 C++ headers, 12 Rust files, and 9 Swift files. Binary assets and dependency/legal records are also tracked.

## Application and build model

`package.json` identifies an Electron 43 desktop application with Vite, React 19, TypeScript, and a renderer/editor split from the Electron main process. The package includes FFmpeg/FFprobe distribution, local speech runtime support, native input hooks, media demuxing, timeline drag/drop, Pixi-based rendering, and Playwright/Vitest testing.

Important build paths include:

- `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `playwright.config.ts`
- `electron-builder.json5`
- `scripts/build-windows-capture.mjs`
- `scripts/build-windows-gpu-export.mjs`
- `scripts/build-cursor-monitor.mjs`
- `scripts/build-whisper-runtime.mjs`
- `.github/workflows/windows-capture.yml`
- `.github/workflows/build.yml`
- `.github/workflows/quality.yml`

## Functional subsystem map

### Recording and native media

- `electron/ipc/recording/handlers/startWindowsCapture.ts`
- `electron/ipc/recording/handlers/stopWindowsCapture.ts`
- `electron/ipc/recording/windows.ts`
- `electron/native/wgc-capture/`
- `electron/native/windows-capture/`
- `electron/ipc/recording/diagnostics.ts`
- `electron/ipc/recording/interruption.ts`

### Cursor and mouse telemetry

- `electron/ipc/cursor/telemetry.ts`
- `electron/ipc/cursor/interaction.ts`
- `electron/ipc/cursor/monitor.ts`
- `src/components/video-editor/hooks/useCursorTelemetry.ts`
- `src/components/video-editor/videoPlayback/cursorMotionSampler.ts`
- `src/components/video-editor/videoPlayback/smoothedCursorState.ts`

### Zoom and camera behavior

- `src/components/video-editor/timeline/zoomSuggestionUtils.ts`
- `src/components/video-editor/timeline/cursorInteractionCandidates.ts`
- `src/components/video-editor/hooks/useAutoApplyZooms.ts`
- `src/components/video-editor/videoPlayback/cameraTransform.ts`
- `src/components/video-editor/videoPlayback/cursorFollowCamera.ts`
- `src/components/video-editor/videoPlayback/zoomRegionUtils.ts`
- `src/components/video-editor/videoPlayback/motionSmoothing.ts`

### Timeline and project state

- `src/components/video-editor/timeline/model/timelineModel.ts`
- `src/components/video-editor/timeline/core/timelineTypes.ts`
- `src/components/video-editor/timeline/core/`
- `src/components/video-editor/clipSequence.ts`
- `src/components/video-editor/projectPersistence.ts`
- `src/components/video-editor/projectPersistenceTypes.ts`
- `electron/ipc/project/atomicSave.ts`
- `electron/ipc/project/manager.ts`

### Playback, visual composition, and export

- `src/components/video-editor/videoPlayback/PlaybackView.tsx`
- `src/components/video-editor/videoPlayback/sceneMotion.ts`
- `src/components/video-editor/videoPlayback/canvasCursorRenderer.ts`
- `src/components/video-editor/videoPlayback/PlaybackCaptions.tsx`
- `src/components/video-editor/export/`
- `electron/ipc/export/nativeVideo/`
- `electron/ipc/ffmpeg/`

### Captions and audio

- `electron/ipc/captions/`
- `src/components/video-editor/captionTimeline.ts`
- `src/components/video-editor/audio/`
- `src/lib/exporter/audio*`

## High-level conclusion

The reference is a mature cross-platform Electron product rather than a Windows-only capture utility. Its observable product specification is broader than the requested first release: cloud sharing, account/licensing flows, library management, captions, webcam overlays, annotations, masks, background media, GIF export, and platform-specific native backends are all present. The target product should initially implement only the Windows-local workflow and treat cloud, collaboration, and platform-portability as out of scope unless separately approved.
