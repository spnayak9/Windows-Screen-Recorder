#include "studio_native/core.hpp"
#include "studio_native/native_media.hpp"
#include "studio_native/native_export.hpp"
#include "studio_native/native_preview.hpp"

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
        .def_readwrite("video_format", &CaptureRequest::video_format)
        .def_readwrite("decoder_mode", &CaptureRequest::decoder_mode)
        .def_readwrite("capture_system_audio", &CaptureRequest::capture_system_audio)
        .def_readwrite("capture_microphone", &CaptureRequest::capture_microphone)
        .def_readwrite("microphone_id", &CaptureRequest::microphone_id)
        .def_readwrite("microphone_sample_rate", &CaptureRequest::microphone_sample_rate)
        .def_readwrite("microphone_channels", &CaptureRequest::microphone_channels)
        .def_readwrite("microphone_bits", &CaptureRequest::microphone_bits)
        .def_readwrite("microphone_format", &CaptureRequest::microphone_format)
        .def_readwrite("camera_id", &CaptureRequest::camera_id)
        .def_readwrite("camera_width", &CaptureRequest::camera_width)
        .def_readwrite("camera_height", &CaptureRequest::camera_height)
        .def_readwrite("camera_fps", &CaptureRequest::camera_fps)
        .def_readwrite("camera_format", &CaptureRequest::camera_format)
        .def_readwrite("camera_decoder_mode", &CaptureRequest::camera_decoder_mode)
        .def_readwrite("camera_rotation", &CaptureRequest::camera_rotation)
        .def_readwrite("camera_flip_horizontal", &CaptureRequest::camera_flip_horizontal)
        .def_readwrite("camera_flip_vertical", &CaptureRequest::camera_flip_vertical);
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
    module.def("decode_video_frame", [](const std::string& input_path, std::int64_t requested_time_us) {
        NativeVideoFrame frame;
        std::string error;
        bool success = false;
        {
            py::gil_scoped_release release;
            success = decode_video_frame(std::filesystem::u8path(input_path), requested_time_us, frame, error);
        }
        if (!success) {
            throw std::runtime_error(error.empty() ? "Native preview decode failed." : error);
        }
        py::dict result;
        result["width"] = frame.width;
        result["height"] = frame.height;
        result["timestamp_us"] = frame.timestamp_us;
        result["rgba"] = py::bytes(reinterpret_cast<const char*>(frame.rgba.data()), frame.rgba.size());
        return result;
    }, py::arg("input_path"), py::arg("requested_time_us") = 0);
    module.def("export_video_with_zoom", [](const std::string& input_path,
        const std::string& output_path, int width, int height, int fps,
        const py::list& region_items, const py::list& keyframe_items,
        const py::list& audio_items,
        const py::list& overlay_items,
        bool still_cursor, bool prefer_hardware,
        const py::list& cursor_items, const std::string& cursor_effect, double cursor_size) {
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
            if (value.contains("start_us")) overlay.start_us = value["start_us"].cast<std::int64_t>();
            if (value.contains("end_us")) overlay.end_us = value["end_us"].cast<std::int64_t>();
            if (value.contains("fit")) overlay.fit = value["fit"].cast<std::string>();
            if (value.contains("frame")) overlay.frame = value["frame"].cast<std::string>();
            if (value.contains("mirror")) overlay.mirror = value["mirror"].cast<bool>();
            if (value.contains("rotation")) overlay.rotation = value["rotation"].cast<int>();
            if (value.contains("flip_vertical")) overlay.flip_vertical = value["flip_vertical"].cast<bool>();
            video_overlays.push_back(overlay);
        }
        std::vector<NativeCursorSample> cursor_samples;
        for (const auto& item : cursor_items) {
            const auto value = item.cast<py::dict>();
            NativeCursorSample cursor;
            if (value.contains("time_us")) cursor.time_us = value["time_us"].cast<std::int64_t>();
            if (value.contains("u")) cursor.u = value["u"].cast<double>();
            if (value.contains("v")) cursor.v = value["v"].cast<double>();
            if (value.contains("event")) cursor.event = value["event"].cast<std::string>();
            cursor_samples.push_back(cursor);
        }
        std::string error;
        py::gil_scoped_release release;
        if (!export_video_with_zoom(input_path, output_path, width, height, fps, regions, keyframes, audio_tracks, video_overlays, still_cursor, prefer_hardware, cursor_samples, cursor_effect, cursor_size, error)) {
            throw std::runtime_error(error.empty() ? "Native Media Foundation export failed." : error);
        }
        return true;
    }, py::arg("input_path"), py::arg("output_path"), py::arg("width"), py::arg("height"), py::arg("fps"),
       py::arg("regions"), py::arg("keyframes"), py::arg("audio_tracks"), py::arg("video_overlays"),
       py::arg("still_cursor") = false, py::arg("prefer_hardware") = true,
       py::arg("cursor_samples") = py::list(), py::arg("cursor_effect") = "none", py::arg("cursor_size") = 1.0);
}
