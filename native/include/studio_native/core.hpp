#pragma once

#include <cstdint>
#include <filesystem>
#include <mutex>
#include <string>
#include <memory>
#include <vector>

namespace studio_native {

enum class SessionState { Idle, Recording, Paused, Finalizing, Completed, Failed };

struct CaptureRequest {
    std::filesystem::path output_dir;
    std::string source_kind{"synthetic"};
    int width{1280};
    int height{720};
    int fps{30};
    std::filesystem::path output_file;
    int monitor_index{-1};
    std::string window_title;
    std::string encoder_name{"native_h264_auto"};
    std::string quality_mode{"high"};
    std::string video_format{"mp4_h264"};
    std::string decoder_mode{"auto"};
    bool capture_system_audio{false};
    bool capture_microphone{false};
    std::string microphone_id;
    int microphone_sample_rate{48000};
    int microphone_channels{2};
    int microphone_bits{16};
    std::string microphone_format{"wav_pcm"};
    std::string camera_id;
    int camera_width{0};
    int camera_height{0};
    int camera_fps{0};
    std::string camera_format{"auto"};
    std::string camera_decoder_mode{"auto"};
    int camera_rotation{0};
    bool camera_flip_horizontal{false};
    bool camera_flip_vertical{false};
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
    CaptureEngine();
    ~CaptureEngine();

    bool start(const CaptureRequest& request);
    bool pause();
    bool resume();
    bool add_cursor_event(CursorEvent event);
    bool stop(std::int64_t duration_us);
    SessionState state() const;
    SessionStats stats() const;
    std::string last_error() const;

private:
    bool write_artifacts(std::int64_t duration_us);
    bool native_start(std::string& error);
    bool native_pause();
    bool native_resume();
    bool native_stop(std::string& error, std::int64_t duration_us);

    mutable std::mutex mutex_;
    SessionState state_{SessionState::Idle};
    CaptureRequest request_{};
    SessionStats stats_{};
    std::vector<CursorEvent> events_{};
    std::unique_ptr<class NativeCaptureSession> native_session_{};
    std::string last_error_{};
};

// Read-only native capability discovery. JSON keeps the Python boundary small
// while preserving stable native identities and detailed media-type metadata.
std::string enumerate_native_sources_json();
std::string enumerate_native_encoders_json();

}  // namespace studio_native
