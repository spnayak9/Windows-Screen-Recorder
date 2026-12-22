#include "studio_native/core.hpp"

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
        .def_readwrite("fps", &CaptureRequest::fps);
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
        .def("stats", &CaptureEngine::stats);
}
