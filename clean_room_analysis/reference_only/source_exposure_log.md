# Source Exposure Log

This log records source exposure for clean-room governance. The implementation team should receive only `implementation_safe/` and must not receive this directory or the reference clone.

## Access policy

- Read-only inspection only.
- No source, comments, names, assets, schemas, or serialization formats were copied into implementation-safe documents.
- No source-derived pseudocode was generated.
- Mathematical descriptions use established dynamics and newly chosen parameters.
- Distinctive product branding, icons, visual assets, and UI composition were excluded.

## Files inspected

The following source/configuration files were opened or searched in order to establish behavior:

- `package.json`, `README.md`, `LICENSE.md`, `THIRD_PARTY_NOTICES.md`
- `electron-builder.json5`, `vite.config.ts`, `tsconfig.json`, `vitest.config.ts`, `playwright.config.ts`
- `docs/timeline-sequence.md`, `docs/ffmpeg-distribution.md`
- `src/components/video-editor/types.ts`
- `src/components/video-editor/timeline/zoomSuggestionUtils.ts`
- `src/components/video-editor/timeline/cursorInteractionCandidates.ts`
- `src/components/video-editor/timeline/model/timelineModel.ts`
- `src/components/video-editor/timeline/core/timelineTypes.ts`
- `src/components/video-editor/hooks/useAutoApplyZooms.ts`
- `src/components/video-editor/videoPlayback/motionSmoothing.ts`
- `src/components/video-editor/videoPlayback/smoothedCursorState.ts`
- `src/components/video-editor/videoPlayback/cameraTransform.ts`
- `src/components/video-editor/videoPlayback/cursorFollowCamera.ts`
- `src/components/video-editor/videoPlayback/zoomRegionUtils.ts`
- `electron/ipc/cursor/telemetry.ts`, `interaction.ts`, `monitor.ts`
- `electron/ipc/recording/handlers/startWindowsCapture.ts`, `stopWindowsCapture.ts`
- `electron/native/wgc-capture/src/wgc_session.*`
- `electron/native/wgc-capture/src/mf_encoder.*`
- `electron/native/wgc-capture/src/wasapi_loopback.*`
- `electron/ipc/export/nativeVideo/`, `electron/ipc/ffmpeg/`
- `electron/ipc/project/atomicSave.ts`, `manager.ts`, `canonicalMediaSources.ts`
- Selected tests under `tests/ui/`, `src/components/video-editor/`, and `electron/`

## Sanitization result

The implementation-safe documents are independently written. They do not require access to the reference repository and do not reproduce source identifiers as application identifiers. Any names in the evidence log are historical file paths only.
