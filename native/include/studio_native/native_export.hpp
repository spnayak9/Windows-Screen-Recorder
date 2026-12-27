#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace studio_native {

struct NativeZoomRegion {
    std::int64_t start_us{0};
    std::int64_t end_us{0};
    double u{0.5};
    double v{0.5};
    double scale{1.0};
};

struct NativeZoomKeyframe {
    std::int64_t time_us{0};
    double u{0.5};
    double v{0.5};
    double scale{1.0};
};

struct NativeAudioTrack {
    std::filesystem::path input_path;
};

struct NativeVideoOverlay {
    std::filesystem::path input_path;
    double x{0.72};
    double y{0.66};
    double width{0.22};
    double height{0.165};
    std::int64_t start_us{0};
    std::int64_t end_us{0};
    std::string fit{"fit"};
    std::string frame{"rounded"};
    bool mirror{false};
    int rotation{0};
    bool flip_vertical{false};
};

struct NativeCursorSample {
    std::int64_t time_us{0};
    double u{0.5};
    double v{0.5};
    std::string event{"move"};
};

// Decodes and re-encodes a video entirely through Windows Media Foundation.
// The transform is deliberately independent from the capture session so an
// exported file is produced from the same project camera model as the preview.
bool export_video_with_zoom(
    const std::filesystem::path& input_path,
    const std::filesystem::path& output_path,
    int output_width,
    int output_height,
    int output_fps,
    const std::vector<NativeZoomRegion>& regions,
    const std::vector<NativeZoomKeyframe>& keyframes,
    const std::vector<NativeAudioTrack>& audio_tracks,
    const std::vector<NativeVideoOverlay>& video_overlays,
    bool still_cursor,
    bool prefer_hardware,
    const std::vector<NativeCursorSample>& cursor_samples,
    const std::string& cursor_effect,
    double cursor_size,
    std::string& error);

}  // namespace studio_native
