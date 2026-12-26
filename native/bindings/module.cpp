#include "studio_native/core.hpp"
#include "studio_native/native_media.hpp"
#include "studio_native/native_export.hpp"

#include <pybind11/pybind11.h>
#include <pybind11/stl/filesystem.h>

#include <algorithm>
#include <stdexcept>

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
    module.def("export_video_with_zoom", [](const std::string& input_path,
        const std::string& output_path, int width, int height, int fps,
        const py::list& region_items, const py::list& keyframe_items,
        const py::list& audio_items,
        const py::list& overlay_items,
        bool still_cursor, bool prefer_hardware) {
        std::vector<NativeZoomRegion> regions;
        for (const auto& item : region_items) {
            const auto value = item.cast<py::dict>();
            NativeZoomRegion region;
            if (value.contains("start_us")) region.start_us = value["start_us"].cast<std::int64_t>();
            if (value.contains("end_us")) region.end_us = value["end_us"].cast<std::int64_t>();
            if (value.contains("u")) region.u = value["u"].cast<double>();
            if (value.contains("v")) region.v = value["v"].cast<double>();
            if (value.contains("scale")) region.scale = value["scale"].cast<double>();
            regions.push_back(region);
        }
        std::vector<NativeZoomKeyframe> keyframes;
        for (const auto& item : keyframe_items) {
            const auto value = item.cast<py::dict>();
            NativeZoomKeyframe keyframe;
            if (value.contains("time_us")) keyframe.time_us = value["time_us"].cast<std::int64_t>();
            if (value.contains("u")) keyframe.u = value["u"].cast<double>();
            if (value.contains("v")) keyframe.v = value["v"].cast<double>();
            if (value.contains("scale")) keyframe.scale = value["scale"].cast<double>();
            keyframes.push_back(keyframe);
        }
        std::sort(keyframes.begin(), keyframes.end(), [](const auto& left, const auto& right) { return left.time_us < right.time_us; });
        std::vector<NativeAudioTrack> audio_tracks;
        for (const auto& item : audio_items) {
            const auto value = item.cast<py::dict>();
            if (value.contains("path")) audio_tracks.push_back({value["path"].cast<std::string>()});
        }
        std::vector<NativeVideoOverlay> video_overlays;
        for (const auto& item : overlay_items) {
            const auto value = item.cast<py::dict>();
            NativeVideoOverlay overlay;
            if (value.contains("path")) overlay.input_path = value["path"].cast<std::string>();
            if (value.contains("x")) overlay.x = value["x"].cast<double>();
            if (value.contains("y")) overlay.y = value["y"].cast<double>();
            if (value.contains("width")) overlay.width = value["width"].cast<double>();
            if (value.contains("height")) overlay.height = value["height"].cast<double>();
            video_overlays.push_back(overlay);
        }
        std::string error;
        py::gil_scoped_release release;
        if (!export_video_with_zoom(input_path, output_path, width, height, fps, regions, keyframes, audio_tracks, video_overlays, still_cursor, prefer_hardware, error)) {
            throw std::runtime_error(error.empty() ? "Native Media Foundation export failed." : error);
        }
        return true;
    }, py::arg("input_path"), py::arg("output_path"), py::arg("width"), py::arg("height"), py::arg("fps"),
       py::arg("regions"), py::arg("keyframes"), py::arg("audio_tracks"), py::arg("video_overlays"),
       py::arg("still_cursor") = false, py::arg("prefer_hardware") = true);
}
