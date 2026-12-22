# Native C++20 Capture Engine

## Responsibilities

Implement `capture_engine.pyd` with C++20, MSVC, Windows SDK, C++/WinRT, pybind11, CMake, RAII, COM smart pointers, and explicit worker-thread ownership.

- Create a D3D11 device with BGRA support and expose capability metadata.
- Create WGC items for displays/windows and crop rectangles in GPU memory.
- Configure `Direct3D11CaptureFramePool` at the requested rate.
- Disable OS cursor capture when supported.
- Feed textures to an encoder without Python frame callbacks.
- Capture system loopback and microphone data independently.
- Write telemetry using the session clock.
- Emit bounded diagnostic events and counters.

## Capture state machine

`Idle → Preparing → Armed → Recording → Paused → Recording → Finalizing → Completed` with terminal `Failed` and recoverable `Interrupted` states. Commands received in invalid states return structured errors; they do not silently mutate state.

## WGC requirements

- Support display, window, and one-display rectangle sources.
- Normalize dimensions to encoder-safe even values without inventing black borders.
- Detect source closure, display layout changes, resize, and device loss.
- Recreate the frame pool when content dimensions change.
- Keep a small fixed pool and account for frames skipped due to backpressure.
- Use QPC-derived timestamps at frame acquisition.

## Thread/resource model

- Capture callback thread: acquire frame, timestamp, enqueue texture handle, return quickly.
- GPU worker: crop/convert/reuse textures and submit to encoder.
- Audio workers: event-driven WASAPI capture into bounded PCM buffers.
- Telemetry worker: serialize events and update counters.
- Finalizer: drain queues, close sessions, flush encoders, and write manifest.

All COM/WinRT objects have a clear owning thread or synchronization guard. Stop is idempotent and waits for workers before releasing devices.
