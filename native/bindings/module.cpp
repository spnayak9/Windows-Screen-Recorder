#include "studio_native/core.hpp"
#include "studio_native/native_media.hpp"

#include <pybind11/pybind11.h>
#include <pybind11/stl/filesystem.h>

namespace py = pybind11;
using namespace studio_native;

PYBIND11_MODULE(capture_engine, module) {
    module.doc() = "Screen Studio native session and telemetry engine";
    py::enum_<SessionState>(module, "SessionState")
        .value("Idle", SessionState::Idle)
        .value("Recording", SessionState::Recording)
        .value("Paused", SessionState::Paused)
        .value("Finalizing", SessionState::Finalizing)
        .value("Completed", SessionState::Completed)
        .value("Failed", SessionState::Failed);
    py::class_<CaptureRequest>(module, "CaptureRequest")
        .def(py::init<>())
        .def_readwrite("output_dir", &CaptureRequest::output_dir)
        .def_readwrite("source_kind", &CaptureRequest::source_kind)
        .def_readwrite("width", &CaptureRequest::width)
        .def_readwrite("height", &CaptureRequest::height)
        .def_readwrite("fps", &CaptureRequest::fps)
        .def_readwrite("output_file", &CaptureRequest::output_file)
        .def_readwrite("monitor_index", &CaptureRequest::monitor_index)
        .def_readwrite("window_title", &CaptureRequest::window_title)
        .def_readwrite("encoder_name", &CaptureRequest::encoder_name)
        .def_readwrite("quality_mode", &CaptureRequest::quality_mode)
        .def_readwrite("capture_system_audio", &CaptureRequest::capture_system_audio)
        .def_readwrite("capture_microphone", &CaptureRequest::capture_microphone)
        .def_readwrite("microphone_id", &CaptureRequest::microphone_id)
        .def_readwrite("camera_id", &CaptureRequest::camera_id)
        .def_readwrite("camera_width", &CaptureRequest::camera_width)
        .def_readwrite("camera_height", &CaptureRequest::camera_height)
        .def_readwrite("camera_fps", &CaptureRequest::camera_fps);
    py::class_<CursorEvent>(module, "CursorEvent")
        .def(py::init<>())
        .def_readwrite("time_us", &CursorEvent::time_us)
        .def_readwrite("u", &CursorEvent::u)
        .def_readwrite("v", &CursorEvent::v)
        .def_readwrite("type", &CursorEvent::type)
        .def_readwrite("button", &CursorEvent::button);
    py::class_<SessionStats>(module, "SessionStats")
        .def_readonly("cursor_events", &SessionStats::cursor_events)
        .def_readonly("dropped_frames", &SessionStats::dropped_frames)
        .def_readonly("written_frames", &SessionStats::written_frames);
    py::class_<CaptureEngine>(module, "CaptureEngine")
        .def(py::init<>())
        .def("start", &CaptureEngine::start)
        .def("pause", &CaptureEngine::pause)
        .def("resume", &CaptureEngine::resume)
        .def("add_cursor_event", &CaptureEngine::add_cursor_event)
        .def("stop", &CaptureEngine::stop)
        .def("state", &CaptureEngine::state)
        .def("stats", &CaptureEngine::stats)
        .def("last_error", &CaptureEngine::last_error);
    // Device and encoder enumeration can query several native drivers. Release
    // Python's GIL so a PySide UI thread remains responsive while a worker runs
    // these native calls.
    module.def("enumerate_sources_json", &enumerate_native_sources_json,
        py::call_guard<py::gil_scoped_release>());
    module.def("enumerate_encoders_json", &enumerate_native_encoders_json,
        py::call_guard<py::gil_scoped_release>());
}
