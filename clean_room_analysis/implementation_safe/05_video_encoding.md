# Video Encoding

## Policy

Use Media Foundation as the default recording path where supported. Use FFmpeg only through an independently audited executable or approved libraries. Do not bundle an FFmpeg build until its exact configure flags, codec licenses, source obligations, and patents have been reviewed.

## Recording path

1. Accept D3D11 BGRA textures.
2. Convert to NV12 on GPU when the selected encoder requires it.
3. Submit monotonically increasing media timestamps.
4. Apply bounded backpressure; count dropped frames rather than blocking capture indefinitely.
5. Write to a temporary path with a finalization marker.
6. Flush, close, validate the container, and atomically move to the requested destination.

## Encoder selection

Probe H.264 hardware support first, then HEVC if explicitly requested and supported, then an approved software fallback. Store encoder name, profile, level, bitrate, keyframe interval, color format, and fallback reason in the session manifest.

## Crash tolerance

Prefer segmented or fragmented temporary output when a long recording makes a single-file failure unacceptable. A recovery scanner must identify the last valid segment, reconstruct audio sidecars, and mark the result as recovered rather than pretending it is complete.

## Acceptance targets

No unbounded frame queue; no silent timestamp regression; no false success when the output cannot be probed; and no destructive cleanup until the output and diagnostics have been preserved.
