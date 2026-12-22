# Reference Evidence Log

The following evidence was consulted to establish product-level behavior. No source text is reproduced here.

| Evidence | Observations used |
|---|---|
| `README.md` | Product positioning; display/window/area recording; mic/system audio/webcam; auto/manual zoom; cursor effects; backgrounds; annotations; captions; audio; export; projects; library; sharing. |
| `package.json` | Electron/Vite/React/TypeScript stack; FFmpeg/FFprobe; native helper build scripts; speech runtime; test commands and packaging surface. |
| `electron-builder.json5` | Windows x64 NSIS/ZIP targets, native resources, FFmpeg/FFprobe unpacking, updater fuses, installer settings. |
| `docs/timeline-sequence.md` | Contiguous primary sequence, source-to-timeline mapping, clip packing, boundary snapping, shared media clock, preview/export timing expectations. |
| `src/components/video-editor/types.ts` | Reference concepts for normalized cursor points, zoom regions, clips, webcam settings, zoom depth, and editor defaults. Values were not copied into the implementation specification as required defaults. |
| `src/components/video-editor/timeline/zoomSuggestionUtils.ts` | Click clustering, source-to-timeline projection, reserved spans, lead-in/exit room, and suggestion lifecycle. The target design uses a fresh decision model. |
| `src/components/video-editor/timeline/cursorInteractionCandidates.ts` | Interaction categories and examples of post-click classification. The target design treats these as behavior categories, not copied algorithm structure. |
| `src/components/video-editor/videoPlayback/motionSmoothing.ts` | Established damped-spring concepts, damping regimes, time-step handling, and deterministic seek/reset requirements. |
| `src/components/video-editor/videoPlayback/smoothedCursorState.ts` | Cursor smoothing lifecycle, press approach behavior, trail handling, and seek reset requirements. |
| `src/components/video-editor/videoPlayback/cameraTransform.ts` and `cursorFollowCamera.ts` | Camera focus clamping, safe-zone following, transition direction, and seek behavior. |
| `electron/ipc/cursor/telemetry.ts` and `interaction.ts` | Telemetry normalization, pause-aware clocking, normalized source coordinates, button events, cursor visibility/type, persistence, and global hook lifecycle. |
| `electron/native/wgc-capture/src/` | WGC/D3D11 capture, cursor disabling, frame-pool resizing, even-dimension padding, Media Foundation and WASAPI native boundaries. |
| `electron/ipc/recording/handlers/startWindowsCapture.ts` and `stopWindowsCapture.ts` | Temporary-file workflow, separate audio sidecars, helper process lifecycle, validation, diagnostics, stop/recovery handling. |
| `electron/ipc/export/nativeVideo/` and `electron/ipc/ffmpeg/` | Encoder probing, filter/export orchestration, timeline maps, audio muxing, progress, diagnostics, hardware fallback. |
| `electron/ipc/project/atomicSave.ts` and `manager.ts` | Atomic project writes, backup generations, path approval, media relinking, thumbnails, and recovery. |
| `tests/ui/` and unit-test modules | User-facing interaction coverage for zooms, cursor effects, timeline editing, recording recovery, exports, captions, webcam, and project loading. |
| `LICENSE.md` and `THIRD_PARTY_NOTICES.md` | AGPL-3.0 status and reference dependency notice practices; not a license grant for the new product. |

## Evidence limitations

No user study, independent black-box test session, or complete release-binary audit was performed. Product behavior documented here should be validated through the reference application's public documentation or observable behavior if any requirement is material to the new product. The source files were used only to disambiguate functional requirements and engineering constraints.
