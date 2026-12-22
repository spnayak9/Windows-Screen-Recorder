# Optional Local AI

Use an optional service boundary around `faster-whisper`/CTranslate2. The base installer must work without models, CUDA, or network access.

## Requirements

- Model catalog with license, checksum, size, language, and runtime requirements.
- Explicit user action for model download.
- CPU and GPU execution modes with cancellation.
- Segment and word timestamps mapped to project time.
- Editable caption cues and SRT/VTT export.
- No audio upload or telemetry by default.
- Model failures never prevent ordinary recording/editing/export.

Model weights, tokenizer assets, VAD assets, and runtime binaries require separate license and attribution review. Do not describe a model as commercially safe solely because its Python wrapper is permissively licensed.
