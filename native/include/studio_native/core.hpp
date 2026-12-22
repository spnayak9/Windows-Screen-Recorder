#pragma once

#include <cstdint>
#include <filesystem>
#include <mutex>
#include <string>
#include <vector>

namespace studio_native {

enum class SessionState { Idle, Recording, Paused, Finalizing, Completed, Failed };

struct CaptureRequest {
    std::filesystem::path output_dir;
    std::string source_kind{"synthetic"};
    int width{1280};
    int height{720};
    int fps{30};
};

struct CursorEvent {
    std::int64_t time_us{0};
    double u{0.5};
    double v{0.5};
    std::string type{"move"};
    int button{0};
};

struct SessionStats {
    std::uint64_t cursor_events{0};
    std::uint64_t dropped_frames{0};
    std::uint64_t written_frames{0};
};

class CaptureEngine {
public:
    CaptureEngine() = default;

    bool start(const CaptureRequest& request);
    bool pause();
    bool resume();
    bool add_cursor_event(CursorEvent event);
    bool stop(std::int64_t duration_us);
    SessionState state() const;
    SessionStats stats() const;

private:
    bool write_artifacts(std::int64_t duration_us);

    mutable std::mutex mutex_;
    SessionState state_{SessionState::Idle};
    CaptureRequest request_{};
    SessionStats stats_{};
    std::vector<CursorEvent> events_{};
};

}  // namespace studio_native
