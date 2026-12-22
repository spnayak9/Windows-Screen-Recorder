# Preview Renderer

## Layer order

1. Background canvas.
2. Source video after clip/time mapping.
3. Crop and camera transform.
4. Cursor sprite and optional trail.
5. Click effects.
6. Webcam layer.
7. Captions and annotations.
8. Output color conversion.

Use a QOpenGLWidget or an equivalent Qt GPU surface. The renderer may use proxy media and reduced resolution while editing, but the transform math and layer order must match export.

## Preview behavior

- Seek resolves a fresh deterministic state.
- Playback drops preview frames rather than accumulating latency.
- The playhead, audio clock, and displayed frame report their actual state.
- Missing cursor assets show a safe fallback and a diagnostic badge, not a crash.
- Device loss rebuilds the preview context and keeps project state intact.

## Render specification

Define a serializable `RenderPlan` containing source asset references, time mappings, transforms, style, overlay geometry, audio routing, captions, and encoder settings. Preview consumes it directly; export consumes a validated immutable copy.
