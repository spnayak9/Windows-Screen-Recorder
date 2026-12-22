# Python/C++ Interface

Expose a small pybind11 API based on immutable request/response records and callbacks delivered through a bounded event queue.

## Required operations

- `enumerate_sources()`
- `probe_capabilities()`
- `start_session(request)`
- `pause_session()` / `resume_session()`
- `stop_session()`
- `cancel_session()`
- `read_session_events(max_items)`
- `get_session_diagnostics()`

Requests contain validated scalar settings and output paths. The native module returns typed status codes, not arbitrary exceptions for expected device/encoder failures.

## Binding rules

- Never invoke Python while holding a native device lock.
- Release the GIL for long native operations.
- Copy only small metadata and event batches into Python.
- Make callback ownership explicit; prefer polling from a Python worker.
- Convert HRESULT, Win32, WASAPI, and encoder failures to a structured error with stage and recoverability.
- Provide a native ABI/version string and reject incompatible adapters.
