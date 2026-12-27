#include "studio_native/core.hpp"
#include "studio_native/native_media.hpp"

#include <algorithm>
#include <fstream>
#include <iomanip>
#include <sstream>

namespace studio_native {
namespace {

std::string escape_json(const std::string& value) {
    std::ostringstream out;
    for (const char ch : value) {
        if (ch == '\\') out << "\\\\";
        else if (ch == '"') out << "\\\"";
        else if (ch == '\n') out << "\\n";
        else out << ch;
    }
    return out.str();
}

}  // namespace

CaptureEngine::CaptureEngine() = default;
CaptureEngine::~CaptureEngine() = default;

bool CaptureEngine::start(const CaptureRequest& request) {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Idle && state_ != SessionState::Completed && state_ != SessionState::Failed) return false;
    if (request.width <= 0 || request.height <= 0 || request.fps <= 0 || request.output_dir.empty()) return false;
    std::filesystem::create_directories(request.output_dir);
    request_ = request;
    last_error_.clear();
    stats_ = {};
    events_.clear();
    if (request_.source_kind == "screen" || request_.source_kind == "monitor" || request_.source_kind == "window") {
        if (!native_start(last_error_)) {
            state_ = SessionState::Failed;
            return false;
        }
    }
    state_ = SessionState::Recording;
    return true;
}

bool CaptureEngine::pause() {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Recording) return false;
    if (native_session_ && !native_pause()) return false;
    state_ = SessionState::Paused;
    return true;
}

bool CaptureEngine::resume() {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Paused) return false;
    if (native_session_ && !native_resume()) return false;
    state_ = SessionState::Recording;
    return true;
}

bool CaptureEngine::add_cursor_event(CursorEvent event) {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Recording) return false;
    event.time_us = std::max<std::int64_t>(0, event.time_us);
    event.u = std::clamp(event.u, 0.0, 1.0);
    event.v = std::clamp(event.v, 0.0, 1.0);
    events_.push_back(std::move(event));
    std::stable_sort(events_.begin(), events_.end(), [](const auto& left, const auto& right) { return left.time_us < right.time_us; });
    ++stats_.cursor_events;
    return true;
}

bool CaptureEngine::stop(std::int64_t duration_us) {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Recording && state_ != SessionState::Paused) return false;
    state_ = SessionState::Finalizing;
    if (native_session_ && !native_stop(last_error_, std::max<std::int64_t>(0, duration_us))) {
        state_ = SessionState::Failed;
        return false;
    }
    if (native_session_) {
        stats_.dropped_frames = native_session_->dropped_frames();
        stats_.written_frames = native_session_->written_frames();
    }
    if (!write_artifacts(std::max<std::int64_t>(0, duration_us))) {
        state_ = SessionState::Failed;
        return false;
    }
    state_ = SessionState::Completed;
    return true;
}

SessionState CaptureEngine::state() const {
    std::lock_guard lock(mutex_);
    return state_;
}

SessionStats CaptureEngine::stats() const {
    std::lock_guard lock(mutex_);
    return stats_;
}

std::string CaptureEngine::last_error() const {
    std::lock_guard lock(mutex_);
    return last_error_;
}

bool CaptureEngine::write_artifacts(std::int64_t duration_us) {
    try {
        const auto bounded_duration_us = std::max<std::int64_t>(0, duration_us);
        const bool has_cursor_samples = !events_.empty();
        const auto cursor_sample_start_us = has_cursor_samples ? events_.front().time_us : 0;
        const auto cursor_sample_end_us = has_cursor_samples ? events_.back().time_us : 0;
        std::ofstream telemetry(request_.output_dir / "cursor.telemetry.json", std::ios::binary | std::ios::trunc);
        telemetry << "{\n  \"version\": 1,\n  \"clock\": \"QPC-relative-us\",\n"
                  << "  \"capture_start_us\": 0,\n  \"capture_end_us\": " << bounded_duration_us << ",\n"
                  << "  \"cursor_capture_start_us\": 0,\n  \"cursor_capture_end_us\": " << bounded_duration_us << ",\n"
                  << "  \"cursor_sample_start_us\": " << (has_cursor_samples ? std::to_string(cursor_sample_start_us) : "null") << ",\n"
                  << "  \"cursor_sample_end_us\": " << (has_cursor_samples ? std::to_string(cursor_sample_end_us) : "null") << ",\n"
                  << "  \"samples\": [\n";
        for (std::size_t i = 0; i < events_.size(); ++i) {
            const auto& event = events_[i];
            telemetry << "    {\"time_us\": " << event.time_us << ", \"u\": " << std::setprecision(10) << event.u
                      << ", \"v\": " << event.v << ", \"event\": \"" << escape_json(event.type)
                      << "\", \"button\": " << event.button << "}" << (i + 1 == events_.size() ? "\n" : ",\n");
        }
        telemetry << "  ]\n}\n";
        if (!telemetry.good()) return false;

        std::ofstream manifest(request_.output_dir / "capture.manifest.json", std::ios::binary | std::ios::trunc);
        manifest << "{\n  \"backend\": \"capture_engine_native\",\n  \"source_kind\": \"" << escape_json(request_.source_kind)
                 << "\",\n  \"width\": " << request_.width << ",\n  \"height\": " << request_.height
                 << ",\n  \"fps\": " << request_.fps << ",\n  \"duration_us\": " << bounded_duration_us
                 << ",\n  \"capture_start_us\": 0,\n  \"capture_end_us\": " << bounded_duration_us
                 << ",\n  \"cursor_capture_start_us\": 0,\n  \"cursor_capture_end_us\": " << bounded_duration_us
                 << ",\n  \"cursor_events\": " << stats_.cursor_events
                  << ",\n  \"dropped_frames\": " << stats_.dropped_frames
                  << ",\n  \"written_frames\": " << stats_.written_frames
                  << ",\n  \"video_format\": \"" << escape_json(request_.video_format) << "\""
                  << ",\n  \"encoder\": \"" << escape_json(request_.encoder_name) << "\""
                  << ",\n  \"decoder_mode\": \"" << escape_json(request_.decoder_mode) << "\""
                  << ",\n  \"microphone_sample_rate\": " << request_.microphone_sample_rate
                  << ",\n  \"microphone_channels\": " << request_.microphone_channels
                  << ",\n  \"microphone_bits\": " << request_.microphone_bits
                  << ",\n  \"microphone_format\": \"" << escape_json(request_.microphone_format) << "\""
                  << ",\n  \"output_file\": \"" << escape_json(native_session_ ? native_session_->output_path() : "")
                  << "\",\n  \"cursor_events_file\": \"cursor_events.bin\""
                  << ",\n  \"system_audio_requested\": " << (request_.capture_system_audio ? "true" : "false")
                  << ",\n  \"microphone_requested\": " << (request_.capture_microphone ? "true" : "false")
                  << ",\n  \"microphone_id\": \"" << escape_json(request_.microphone_id) << "\""
                  << ",\n  \"camera_id\": \"" << escape_json(request_.camera_id) << "\""
                  << ",\n  \"camera_format\": \"" << escape_json(request_.camera_format) << "\""
                  << ",\n  \"camera_decoder_mode\": \"" << escape_json(request_.camera_decoder_mode) << "\""
                  << ",\n  \"camera_rotation\": " << request_.camera_rotation
                  << ",\n  \"camera_flip_horizontal\": " << (request_.camera_flip_horizontal ? "true" : "false")
                  << ",\n  \"camera_flip_vertical\": " << (request_.camera_flip_vertical ? "true" : "false")
                  << ",\n  \"error\": \"" << escape_json(last_error_) << "\"\n}\n";
        return manifest.good();
    } catch (...) {
        return false;
    }
}

bool CaptureEngine::native_start(std::string& error) {
    if (!native_session_) native_session_ = std::make_unique<NativeCaptureSession>();
    return native_session_->start(request_, error);
}

bool CaptureEngine::native_pause() {
    return native_session_ && native_session_->pause();
}

bool CaptureEngine::native_resume() {
    return native_session_ && native_session_->resume();
}

bool CaptureEngine::native_stop(std::string& error, std::int64_t duration_us) {
    return native_session_ && native_session_->stop(error, duration_us);
}

}  // namespace studio_native
