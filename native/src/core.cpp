#include "studio_native/core.hpp"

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

bool CaptureEngine::start(const CaptureRequest& request) {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Idle && state_ != SessionState::Completed && state_ != SessionState::Failed) return false;
    if (request.width <= 0 || request.height <= 0 || request.fps <= 0 || request.output_dir.empty()) return false;
    std::filesystem::create_directories(request.output_dir);
    request_ = request;
    stats_ = {};
    events_.clear();
    state_ = SessionState::Recording;
    return true;
}

bool CaptureEngine::pause() {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Recording) return false;
    state_ = SessionState::Paused;
    return true;
}

bool CaptureEngine::resume() {
    std::lock_guard lock(mutex_);
    if (state_ != SessionState::Paused) return false;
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

bool CaptureEngine::write_artifacts(std::int64_t duration_us) {
    try {
        std::ofstream telemetry(request_.output_dir / "cursor.telemetry.json", std::ios::binary | std::ios::trunc);
        telemetry << "{\n  \"version\": 1,\n  \"samples\": [\n";
        for (std::size_t i = 0; i < events_.size(); ++i) {
            const auto& event = events_[i];
            telemetry << "    {\"time_us\": " << event.time_us << ", \"u\": " << std::setprecision(10) << event.u
                      << ", \"v\": " << event.v << ", \"event\": \"" << escape_json(event.type)
                      << "\", \"button\": " << event.button << "}" << (i + 1 == events_.size() ? "\n" : ",\n");
        }
        telemetry << "  ]\n}\n";
        if (!telemetry.good()) return false;

        std::ofstream manifest(request_.output_dir / "capture.manifest.json", std::ios::binary | std::ios::trunc);
        manifest << "{\n  \"backend\": \"capture_engine\",\n  \"source_kind\": \"" << escape_json(request_.source_kind)
                 << "\",\n  \"width\": " << request_.width << ",\n  \"height\": " << request_.height
                 << ",\n  \"fps\": " << request_.fps << ",\n  \"duration_us\": " << duration_us
                 << ",\n  \"cursor_events\": " << stats_.cursor_events << "\n}\n";
        return manifest.good();
    } catch (...) {
        return false;
    }
}

}  // namespace studio_native
