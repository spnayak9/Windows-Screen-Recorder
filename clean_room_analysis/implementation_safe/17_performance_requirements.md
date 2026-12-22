# Performance Requirements

These are targets, not measured claims.

| Profile | Capture target | Preview target | Export target |
|---|---|---|---|
| Entry | 720p/30 and 1080p/30 without sustained queue growth | 30 FPS at proxy resolution | Complete a 60-second 1080p project within 6 minutes |
| Mainstream | 1080p/60 and 1440p/30 | 30/60 FPS at adaptive preview scale | At least 0.5× real time for H.264 hardware path |
| High-performance | 1440p/60 and 4K/30; 4K/60 where supported | 60 FPS at full preview when practical | At least 1× real time for a simple hardware path |

Measure dropped frames, capture jitter, CPU/GPU/RAM/VRAM, disk throughput, A/V drift, cursor timing error, startup, seek latency, and export speed. Every benchmark records hardware, drivers, power mode, source dimensions, codec, and build hash.

Use bounded queues, texture pooling, asynchronous I/O, proxy media, and adaptive preview resolution. Do not trade correctness for a benchmark without surfacing the degraded mode.
