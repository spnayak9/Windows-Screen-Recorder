#pragma once

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

namespace studio_native {

struct NativeVideoFrame {
    int width{0};
    int height{0};
    std::int64_t timestamp_us{0};
    // Straight-alpha RGBA8 pixels, row-major, top-to-bottom.
    std::vector<std::uint8_t> rgba;
};

// Decode one frame at or after the requested source timestamp using the
// Media Foundation Source Reader. Hardware transforms are deliberately
// disabled here: preview must remain reliable on systems whose H264/HEVC
// hardware MFT does not accept the selected D3D11 format.
bool decode_video_frame(
    const std::filesystem::path& input_path,
    std::int64_t requested_time_us,
    NativeVideoFrame& frame,
    std::string& error);

}  // namespace studio_native
