#include "studio_native/native_export.hpp"

#ifdef _WIN32

#include <windows.h>
#include <codecapi.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <sstream>

using Microsoft::WRL::ComPtr;

namespace studio_native {
namespace {

std::string hresult_text(HRESULT value) {
    std::ostringstream out;
    out << "0x" << std::hex << std::uppercase << static_cast<unsigned long>(value);
    return out.str();
}

double clamp01(double value) {
    return std::clamp(value, 0.0, 1.0);
}

double smoothstep(double value) {
    const double t = clamp01(value);
    return t * t * (3.0 - 2.0 * t);
}

struct CameraState {
    double u{0.5};
    double v{0.5};
    double scale{1.0};
};

CameraState normalized_state(CameraState state) {
    state.scale = std::max(1.0, state.scale);
    const double half = 1.0 / (2.0 * state.scale);
    state.u = std::clamp(state.u, half, 1.0 - half);
    state.v = std::clamp(state.v, half, 1.0 - half);
    return state;
}

CameraState interpolate(CameraState left, CameraState right, double amount) {
    const double t = smoothstep(amount);
    return normalized_state({
        left.u + (right.u - left.u) * t,
        left.v + (right.v - left.v) * t,
        left.scale + (right.scale - left.scale) * t,
    });
}

CameraState camera_at(
    std::int64_t time_us,
    const std::vector<NativeZoomRegion>& regions,
    const std::vector<NativeZoomKeyframe>& keyframes) {
    if (!keyframes.empty()) {
        if (time_us <= keyframes.front().time_us) {
            return normalized_state({keyframes.front().u, keyframes.front().v, keyframes.front().scale});
        }
        if (time_us >= keyframes.back().time_us) {
            return normalized_state({keyframes.back().u, keyframes.back().v, keyframes.back().scale});
        }
        for (std::size_t index = 1; index < keyframes.size(); ++index) {
            const auto& left = keyframes[index - 1];
            const auto& right = keyframes[index];
            if (time_us <= right.time_us) {
                const auto span = std::max<std::int64_t>(1, right.time_us - left.time_us);
                return interpolate(
                    {left.u, left.v, left.scale},
                    {right.u, right.v, right.scale},
                    static_cast<double>(time_us - left.time_us) / static_cast<double>(span));
            }
        }
    }

    const CameraState neutral{};
    for (std::size_t index = 0; index < regions.size(); ++index) {
        const auto& region = regions[index];
        if (time_us < region.start_us) return neutral;
        if (time_us <= region.end_us) {
            const auto duration = std::max<std::int64_t>(1, region.end_us - region.start_us);
            const auto entry = std::min<std::int64_t>(350'000, std::max<std::int64_t>(60'000, duration / 4));
            const auto exit_span = std::min<std::int64_t>(450'000, std::max<std::int64_t>(80'000, duration / 4));
            const CameraState target = normalized_state({region.u, region.v, region.scale});
            CameraState next = neutral;
            if (index + 1 < regions.size()) {
                const auto& following = regions[index + 1];
                if (following.start_us - region.end_us <= 900'000) {
                    next = normalized_state({following.u, following.v, following.scale});
                }
            }
            if (time_us < region.start_us + entry) {
                return interpolate(neutral, target,
                    static_cast<double>(time_us - region.start_us) / static_cast<double>(entry));
            }
            if (time_us > region.end_us - exit_span) {
                return interpolate(target, next,
                    static_cast<double>(time_us - (region.end_us - exit_span)) / static_cast<double>(exit_span));
            }
            return target;
        }
    }
    return neutral;
}

void crop_and_scale(
    const std::uint8_t* source,
    int source_width,
    int source_height,
    int source_stride,
    std::uint8_t* destination,
    int destination_width,
    int destination_height,
    CameraState state,
    bool still_cursor) {
    state = normalized_state(state);
    const int crop_width = std::max(1, std::min(source_width, static_cast<int>(std::lround(source_width / state.scale))));
    const int crop_height = std::max(1, std::min(source_height, static_cast<int>(std::lround(source_height / state.scale))));
    const int center_x = static_cast<int>(std::lround(state.u * source_width));
    const int center_y = static_cast<int>(std::lround(state.v * source_height));
    const int left = std::clamp(center_x - crop_width / 2, 0, source_width - crop_width);
    const int top = std::clamp(center_y - crop_height / 2, 0, source_height - crop_height);
    for (int y = 0; y < destination_height; ++y) {
        const int source_y = std::clamp(top + static_cast<int>((static_cast<double>(y) + 0.5) * crop_height / destination_height), 0, source_height - 1);
        const auto* source_row = source + static_cast<std::size_t>(source_y) * source_stride;
        auto* destination_row = destination + static_cast<std::size_t>(y) * destination_width * 4;
        for (int x = 0; x < destination_width; ++x) {
            const int source_x = std::clamp(left + static_cast<int>((static_cast<double>(x) + 0.5) * crop_width / destination_width), 0, source_width - 1);
            std::memcpy(destination_row + static_cast<std::size_t>(x) * 4, source_row + static_cast<std::size_t>(source_x) * 4, 4);
        }
    }
    if (still_cursor) {
        const int cx = destination_width / 2;
        const int cy = destination_height / 2;
        for (int y = std::max(0, cy - 5); y < std::min(destination_height, cy + 5); ++y) {
            for (int x = std::max(0, cx - 5); x < std::min(destination_width, cx + 5); ++x) {
                if (std::abs(x - cx) <= 1 || std::abs(y - cy) <= 1) {
                    auto* pixel = destination + (static_cast<std::size_t>(y) * destination_width + x) * 4;
                    pixel[0] = 255; pixel[1] = 255; pixel[2] = 255; pixel[3] = 255;
                }
            }
        }
    }
}

struct CursorPoint {
    double u{0.5};
    double v{0.5};
    bool valid{false};
};

CursorPoint cursor_at(std::int64_t time_us, const std::vector<NativeCursorSample>& samples, std::int64_t& click_age_us) {
    click_age_us = std::numeric_limits<std::int64_t>::max();
    if (samples.empty()) return {};
    const NativeCursorSample* previous = nullptr;
    const NativeCursorSample* next = nullptr;
    for (const auto& sample : samples) {
        if (sample.time_us <= time_us) {
            previous = &sample;
            if (sample.event == "click" || sample.event == "double-click" || sample.event == "right-click" || sample.event == "middle-click") {
                click_age_us = std::min(click_age_us, time_us - sample.time_us);
            }
        } else {
            next = &sample;
            break;
        }
    }
    if (!previous) previous = &samples.front();
    if (!next || next->time_us <= previous->time_us) return {previous->u, previous->v, true};
    const double amount = std::clamp(
        static_cast<double>(time_us - previous->time_us) / static_cast<double>(next->time_us - previous->time_us), 0.0, 1.0);
    return {
        previous->u + (next->u - previous->u) * amount,
        previous->v + (next->v - previous->v) * amount,
        true,
    };
}

void cursor_pixel(std::vector<std::uint8_t>& pixels, int width, int height, int x, int y, std::uint8_t red, std::uint8_t green, std::uint8_t blue) {
    if (x < 0 || y < 0 || x >= width || y >= height) return;
    auto* pixel = pixels.data() + (static_cast<std::size_t>(y) * width + x) * 4;
    pixel[0] = blue;
    pixel[1] = green;
    pixel[2] = red;
    pixel[3] = 255;
}

void cursor_ring(std::vector<std::uint8_t>& pixels, int width, int height, double center_x, double center_y, double radius, double thickness,
    std::uint8_t red, std::uint8_t green, std::uint8_t blue) {
    const int left = std::max(0, static_cast<int>(std::floor(center_x - radius - thickness - 1)));
    const int right = std::min(width - 1, static_cast<int>(std::ceil(center_x + radius + thickness + 1)));
    const int top = std::max(0, static_cast<int>(std::floor(center_y - radius - thickness - 1)));
    const int bottom = std::min(height - 1, static_cast<int>(std::ceil(center_y + radius + thickness + 1)));
    const double inner = std::max(0.0, radius - thickness);
    const double outer = radius + thickness;
    for (int y = top; y <= bottom; ++y) {
        for (int x = left; x <= right; ++x) {
            const double dx = static_cast<double>(x) + 0.5 - center_x;
            const double dy = static_cast<double>(y) + 0.5 - center_y;
            const double distance = std::sqrt(dx * dx + dy * dy);
            if (distance >= inner && distance <= outer) cursor_pixel(pixels, width, height, x, y, red, green, blue);
        }
    }
}

void draw_cursor(std::vector<std::uint8_t>& pixels, int width, int height, CameraState state, bool still_cursor,
    const std::vector<NativeCursorSample>& samples, const std::string& effect, double size, std::int64_t time_us) {
    std::int64_t click_age = 0;
    const CursorPoint point = cursor_at(time_us, samples, click_age);
    if (!point.valid) return;
    const double cursor_u = still_cursor ? 0.5 : (point.u - state.u) * state.scale + 0.5;
    const double cursor_v = still_cursor ? 0.5 : (point.v - state.v) * state.scale + 0.5;
    const double x = cursor_u * width;
    const double y = cursor_v * height;
    const double scale = std::clamp(size, 0.5, 2.0);
    const double base = 9.0 * scale;
    cursor_ring(pixels, width, height, x, y, base, std::max(1.0, 2.0 * scale), 255, 255, 255);
    cursor_ring(pixels, width, height, x, y, 15.0 * scale, std::max(1.0, 2.0 * scale), 47, 128, 237);
    if (click_age < 280'000) {
        const double progress = static_cast<double>(click_age) / 280'000.0;
        const double radius = (16.0 + 28.0 * (1.0 - progress)) * scale;
        if (effect == "burst") {
            cursor_ring(pixels, width, height, x, y, radius, 3.0 * scale, 255, 183, 77);
            cursor_ring(pixels, width, height, x, y, radius * 0.65, 2.0 * scale, 255, 255, 255);
        } else if (effect == "spotlight") {
            cursor_ring(pixels, width, height, x, y, radius * 0.75, 3.0 * scale, 255, 255, 255);
        } else if (effect != "none") {
            cursor_ring(pixels, width, height, x, y, radius, 3.0 * scale, 47, 128, 237);
        }
    }
}

struct AudioOutput {
    ComPtr<IMFSourceReader> reader;
    bool end_of_stream{false};
    ComPtr<IMFSample> pending;
    LONGLONG pending_time{0};
    std::size_t pending_offset{0};
};

struct VideoOverlay {
    ComPtr<IMFSourceReader> reader;
    UINT32 width{0};
    UINT32 height{0};
    bool end_of_stream{false};
    ComPtr<IMFSample> pending;
    LONGLONG pending_time{0};
    std::vector<std::uint8_t> pixels;
};

bool read_video_overlay_until(VideoOverlay& overlay, LONGLONG limit, std::string& error) {
    while (!overlay.end_of_stream) {
        DWORD flags = 0; LONGLONG timestamp = 0;
        ComPtr<IMFSample> sample;
        if (overlay.pending) {
            sample = std::move(overlay.pending);
            timestamp = overlay.pending_time;
        } else {
            const HRESULT hr = overlay.reader->ReadSample(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, nullptr, &flags, &timestamp, &sample);
            if (FAILED(hr)) { error = "Native camera overlay decode failed: " + hresult_text(hr); return false; }
            if ((flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0) { overlay.end_of_stream = true; return true; }
            if (!sample) continue;
        }
        if (timestamp > limit) {
            overlay.pending = std::move(sample);
            overlay.pending_time = timestamp;
            return true;
        }
        ComPtr<IMFMediaBuffer> buffer;
        if (FAILED(sample->ConvertToContiguousBuffer(&buffer))) { error = "Native camera overlay frame conversion failed."; return false; }
        BYTE* data = nullptr; DWORD max_length = 0, current_length = 0;
        if (FAILED(buffer->Lock(&data, &max_length, &current_length))) { error = "Native camera overlay frame lock failed."; return false; }
        const std::size_t bytes = static_cast<std::size_t>(overlay.width) * overlay.height * 4;
        if (current_length < bytes) {
            buffer->Unlock();
            error = "Native camera overlay returned a truncated frame.";
            return false;
        }
        overlay.pixels.assign(data, data + bytes);
        buffer->Unlock();
    }
    return true;
}

void composite_overlay(std::vector<std::uint8_t>& destination, int destination_width, int destination_height, const VideoOverlay& overlay,
    const NativeVideoOverlay& placement) {
    if (overlay.pixels.empty()) return;
    int left = std::clamp(static_cast<int>(std::lround(placement.x * destination_width)), 0, destination_width - 1);
    int top = std::clamp(static_cast<int>(std::lround(placement.y * destination_height)), 0, destination_height - 1);
    int width = std::max(1, std::min(destination_width - left, static_cast<int>(std::lround(placement.width * destination_width))));
    int height = std::max(1, std::min(destination_height - top, static_cast<int>(std::lround(placement.height * destination_height))));
    const auto frame = placement.frame;
    if (frame == "circle") {
        const int side = std::min(width, height);
        left += (width - side) / 2;
        top += (height - side) / 2;
        width = height = side;
    }
    const auto fit = placement.fit;
    const int rotation = ((placement.rotation % 360) + 360) % 360;
    const bool quarter_turn = rotation == 90 || rotation == 270;
    const double source_width = quarter_turn ? overlay.height : overlay.width;
    const double source_height = quarter_turn ? overlay.width : overlay.height;
    const double source_aspect = source_width / std::max(1.0, source_height);
    const double target_aspect = static_cast<double>(width) / std::max(1, height);
    double scale = 1.0;
    double offset_x = 0.0;
    double offset_y = 0.0;
    if (fit == "fit") {
        scale = std::min(static_cast<double>(width) / source_width, static_cast<double>(height) / source_height);
        offset_x = (width - source_width * scale) * 0.5;
        offset_y = (height - source_height * scale) * 0.5;
    } else if (fit == "center") {
        scale = std::max(static_cast<double>(width) / source_width, static_cast<double>(height) / source_height);
        offset_x = (width - source_width * scale) * 0.5;
        offset_y = (height - source_height * scale) * 0.5;
    }
    (void)source_aspect;
    (void)target_aspect;
    auto inside_shape = [&](int x, int y) {
        const double u = (static_cast<double>(x) + 0.5) / width;
        const double v = (static_cast<double>(y) + 0.5) / height;
        if (frame == "circle") {
            const double dx = (u - 0.5) * 2.0;
            const double dy = (v - 0.5) * 2.0;
            return dx * dx + dy * dy <= 1.0;
        }
        if (frame == "pill") {
            const double dx = std::abs(u - 0.5) - 0.5 + 0.5 * (static_cast<double>(height) / width);
            const double dy = std::abs(v - 0.5) - 0.5 * (static_cast<double>(height) / width);
            return dx <= 0.0 || dy <= 0.0 || dx * dx + dy * dy <= 0.25 * static_cast<double>(height * height) / (width * width);
        }
        if (frame == "hexagon") {
            return std::abs(u - 0.5) * 0.866025 + std::abs(v - 0.5) * 0.5 <= 0.5;
        }
        if (frame == "custom") {
            return std::abs(u - 0.5) + std::abs(v - 0.5) <= 0.72;
        }
        if (frame == "rounded") {
            const double radius = 0.14;
            const double dx = std::max(std::abs(u - 0.5) - (0.5 - radius), 0.0);
            const double dy = std::max(std::abs(v - 0.5) - (0.5 - radius), 0.0);
            return dx * dx + dy * dy <= radius * radius;
        }
        return true;
    };
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            if (!inside_shape(x, y)) continue;
            double rotated_x = 0.0;
            double rotated_y = 0.0;
            if (fit == "stretch") {
                rotated_x = (static_cast<double>(x) + 0.5) * source_width / width;
                rotated_y = (static_cast<double>(y) + 0.5) * source_height / height;
            } else {
                rotated_x = (x + 0.5 - offset_x) / std::max(0.0001, scale);
                rotated_y = (y + 0.5 - offset_y) / std::max(0.0001, scale);
                if (rotated_x < 0.0 || rotated_y < 0.0 || rotated_x >= source_width || rotated_y >= source_height) continue;
            }
            double u = std::clamp(rotated_x / std::max(1.0, source_width), 0.0, 1.0);
            double v = std::clamp(rotated_y / std::max(1.0, source_height), 0.0, 1.0);
            if (placement.mirror) u = 1.0 - u;
            if (placement.flip_vertical) v = 1.0 - v;
            double original_u = u;
            double original_v = v;
            if (rotation == 90) {
                original_u = v;
                original_v = 1.0 - u;
            } else if (rotation == 180) {
                original_u = 1.0 - u;
                original_v = 1.0 - v;
            } else if (rotation == 270) {
                original_u = 1.0 - v;
                original_v = u;
            }
            const int source_x = std::clamp(static_cast<int>(original_u * overlay.width), 0, static_cast<int>(overlay.width) - 1);
            const int source_y = std::clamp(static_cast<int>(original_v * overlay.height), 0, static_cast<int>(overlay.height) - 1);
            const auto* source = overlay.pixels.data() + (static_cast<std::size_t>(source_y) * overlay.width + source_x) * 4;
            auto* target = destination.data() + (static_cast<std::size_t>(top + y) * destination_width + left + x) * 4;
            std::memcpy(target, source, 4);
        }
    }
}

bool read_audio_pending(AudioOutput& audio, std::string& error) {
    if (audio.pending || audio.end_of_stream) return true;
    DWORD flags = 0;
    LONGLONG timestamp = 0;
    ComPtr<IMFSample> sample;
    const HRESULT read_hr = audio.reader->ReadSample(
        MF_SOURCE_READER_FIRST_AUDIO_STREAM, 0, nullptr, &flags, &timestamp, &sample);
    if (FAILED(read_hr)) {
        error = "Native audio decode failed: " + hresult_text(read_hr);
        return false;
    }
    if ((flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0) {
        audio.end_of_stream = true;
        return true;
    }
    if (sample) {
        audio.pending = std::move(sample);
        audio.pending_time = std::max<LONGLONG>(0, timestamp);
        audio.pending_offset = 0;
    }
    return true;
}

// Mix all selected WAV sidecars into one AAC stream.  Keeping one output
// stream is important: many Windows players select only the first audio track
// in an MP4, which made the microphone appear to be missing even though the
// separate AAC track was present.
bool write_mixed_audio_until(std::vector<AudioOutput>& audio_outputs, IMFSinkWriter* writer, DWORD writer_stream,
    UINT32 channels, UINT32 sample_rate, LONGLONG limit, bool drain, std::string& error) {
    const std::size_t block_alignment = static_cast<std::size_t>(channels) * 2;
    for (;;) {
        LONGLONG next_time = std::numeric_limits<LONGLONG>::max();
        bool any_audio = false;
        for (auto& audio : audio_outputs) {
            if (!read_audio_pending(audio, error)) return false;
            if (audio.pending) {
                any_audio = true;
                next_time = std::min(next_time, audio.pending_time);
            }
        }
        if (!any_audio) return true;
        if (!drain && next_time > limit) return true;

        // Read one common PCM block at the earliest timestamp.  Capture
        // sidecars use the same 48 kHz block cadence; the offset bookkeeping
        // also handles a decoder returning a larger block than its peer.
        std::vector<std::vector<std::uint8_t>> blocks(audio_outputs.size());
        std::size_t frame_count = 0;
        for (std::size_t index = 0; index < audio_outputs.size(); ++index) {
            auto& audio = audio_outputs[index];
            if (!audio.pending || audio.pending_time != next_time) continue;
            ComPtr<IMFMediaBuffer> buffer;
            if (FAILED(audio.pending->ConvertToContiguousBuffer(&buffer))) {
                error = "Could not access decoded audio block.";
                return false;
            }
            BYTE* data = nullptr;
            DWORD max_length = 0;
            DWORD current_length = 0;
            if (FAILED(buffer->Lock(&data, &max_length, &current_length))) {
                error = "Could not lock decoded audio block.";
                return false;
            }
            const std::size_t available = current_length > audio.pending_offset
                ? static_cast<std::size_t>(current_length) - audio.pending_offset : 0;
            const std::size_t aligned = available - (available % block_alignment);
            blocks[index].assign(data + audio.pending_offset, data + audio.pending_offset + aligned);
            buffer->Unlock();
            frame_count = std::max(frame_count, blocks[index].size() / block_alignment);
        }
        if (frame_count == 0) {
            for (auto& audio : audio_outputs) {
                if (audio.pending && audio.pending_time == next_time) {
                    audio.pending.Reset();
                    audio.pending_offset = 0;
                }
            }
            continue;
        }

        std::vector<std::uint8_t> mixed(frame_count * block_alignment, 0);
        for (std::size_t frame = 0; frame < frame_count; ++frame) {
            for (UINT32 channel = 0; channel < channels; ++channel) {
                int mixed_sample = 0;
                for (const auto& block : blocks) {
                    const std::size_t sample_offset = (frame * channels + channel) * sizeof(std::int16_t);
                    if (sample_offset + sizeof(std::int16_t) > block.size()) continue;
                    std::int16_t value = 0;
                    std::memcpy(&value, block.data() + sample_offset, sizeof(value));
                    mixed_sample += static_cast<int>(value);
                }
                mixed_sample = std::clamp(mixed_sample, -32768, 32767);
                const std::size_t output_offset = (frame * channels + channel) * sizeof(std::int16_t);
                const auto value = static_cast<std::int16_t>(mixed_sample);
                std::memcpy(mixed.data() + output_offset, &value, sizeof(value));
            }
        }

        ComPtr<IMFMediaBuffer> output_buffer;
        if (FAILED(MFCreateMemoryBuffer(static_cast<DWORD>(mixed.size()), &output_buffer))) {
            error = "Could not allocate mixed audio block.";
            return false;
        }
        BYTE* output_data = nullptr;
        DWORD output_max = 0;
        DWORD output_current = 0;
        if (FAILED(output_buffer->Lock(&output_data, &output_max, &output_current))) {
            error = "Could not lock mixed audio block.";
            return false;
        }
        std::memcpy(output_data, mixed.data(), mixed.size());
        output_buffer->Unlock();
        output_buffer->SetCurrentLength(static_cast<DWORD>(mixed.size()));
        ComPtr<IMFSample> output_sample;
        if (FAILED(MFCreateSample(&output_sample))) {
            error = "Could not create mixed audio sample.";
            return false;
        }
        output_sample->AddBuffer(output_buffer.Get());
        output_sample->SetSampleTime(next_time);
        output_sample->SetSampleDuration(static_cast<LONGLONG>(frame_count) * 10'000'000LL / sample_rate);
        const HRESULT write_hr = writer->WriteSample(writer_stream, output_sample.Get());
        if (FAILED(write_hr)) {
            error = "Native mixed AAC audio write failed: " + hresult_text(write_hr);
            return false;
        }

        const LONGLONG consumed = static_cast<LONGLONG>(frame_count) * 10'000'000LL / sample_rate;
        for (std::size_t index = 0; index < audio_outputs.size(); ++index) {
            auto& audio = audio_outputs[index];
            if (!audio.pending || audio.pending_time != next_time) continue;
            const std::size_t consumed_bytes = std::min(blocks[index].size(), mixed.size());
            const std::size_t total_length = blocks[index].size() + audio.pending_offset;
            if (audio.pending_offset + consumed_bytes >= total_length) {
                audio.pending.Reset();
                audio.pending_offset = 0;
            } else {
                audio.pending_offset += consumed_bytes;
                audio.pending_time += consumed;
            }
        }
    }
}

bool fail(std::string& error, const std::string& message) {
    error = message;
    return false;
}

}  // namespace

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
    std::string& error) {
    error.clear();
    const HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const bool owns_com = SUCCEEDED(com_hr);
    if (FAILED(com_hr) && com_hr != RPC_E_CHANGED_MODE) return fail(error, "COM initialization failed: " + hresult_text(com_hr));
    const HRESULT mf_hr = MFStartup(MF_VERSION);
    if (FAILED(mf_hr)) {
        if (owns_com) CoUninitialize();
        return fail(error, "Media Foundation initialization failed: " + hresult_text(mf_hr));
    }

    ComPtr<IMFSourceReader> reader;
    ComPtr<IMFSinkWriter> writer;
    bool success = false;
    do {
        ComPtr<IMFAttributes> reader_attributes;
        if (FAILED(MFCreateAttributes(&reader_attributes, 2))) { error = "MFCreateAttributes for source reader failed."; break; }
        reader_attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
        reader_attributes->SetUINT32(MF_READWRITE_DISABLE_CONVERTERS, FALSE);
        HRESULT hr = MFCreateSourceReaderFromURL(input_path.wstring().c_str(), reader_attributes.Get(), &reader);
        if (FAILED(hr)) { error = "Could not open source video: " + hresult_text(hr); break; }
        reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
        reader->SetStreamSelection(MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE);

        ComPtr<IMFMediaType> native_type;
        hr = reader->GetNativeMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, &native_type);
        if (FAILED(hr)) { error = "Source video has no readable media type: " + hresult_text(hr); break; }
        UINT32 source_width = 0, source_height = 0;
        if (FAILED(MFGetAttributeSize(native_type.Get(), MF_MT_FRAME_SIZE, &source_width, &source_height)) || source_width == 0 || source_height == 0) {
            error = "Source video has no valid frame size."; break;
        }
        UINT32 source_fps_num = 0, source_fps_den = 1;
        MFGetAttributeRatio(native_type.Get(), MF_MT_FRAME_RATE, &source_fps_num, &source_fps_den);
        const int width = output_width > 0 ? output_width : static_cast<int>(source_width);
        const int height = output_height > 0 ? output_height : static_cast<int>(source_height);
        const int fps = output_fps > 0 ? output_fps : static_cast<int>(source_fps_den ? (source_fps_num / source_fps_den) : 60);
        if (width <= 0 || height <= 0 || fps <= 0) { error = "Invalid native export dimensions or frame rate."; break; }

        ComPtr<IMFMediaType> reader_type;
        if (FAILED(MFCreateMediaType(&reader_type))) { error = "Could not create RGB32 source type."; break; }
        reader_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        reader_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        MFSetAttributeSize(reader_type.Get(), MF_MT_FRAME_SIZE, source_width, source_height);
        MFSetAttributeRatio(reader_type.Get(), MF_MT_FRAME_RATE, source_fps_num ? source_fps_num : static_cast<UINT32>(fps), source_fps_den ? source_fps_den : 1);
        MFSetAttributeRatio(reader_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        reader_type->SetUINT32(MF_MT_DEFAULT_STRIDE, source_width * 4);
        hr = reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, nullptr, reader_type.Get());
        if (FAILED(hr)) { error = "Source video could not be converted to RGB32: " + hresult_text(hr); break; }

        std::filesystem::create_directories(output_path.parent_path());
        ComPtr<IMFAttributes> writer_attributes;
        if (FAILED(MFCreateAttributes(&writer_attributes, 2))) { error = "MFCreateAttributes for sink writer failed."; break; }
        writer_attributes->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, prefer_hardware ? TRUE : FALSE);
        writer_attributes->SetUINT32(MF_SINK_WRITER_DISABLE_THROTTLING, TRUE);
        hr = MFCreateSinkWriterFromURL(output_path.wstring().c_str(), nullptr, writer_attributes.Get(), &writer);
        if (FAILED(hr)) { error = "Could not create native MP4 writer: " + hresult_text(hr); break; }
        ComPtr<IMFMediaType> output_type;
        if (FAILED(MFCreateMediaType(&output_type))) { error = "Could not create H.264 output type."; break; }
        output_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        output_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_H264);
        MFSetAttributeSize(output_type.Get(), MF_MT_FRAME_SIZE, width, height);
        MFSetAttributeRatio(output_type.Get(), MF_MT_FRAME_RATE, static_cast<UINT32>(fps), 1);
        MFSetAttributeRatio(output_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        output_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        output_type->SetUINT32(MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_High);
        const std::uint64_t pixels_per_second = static_cast<std::uint64_t>(width) * height * fps;
        const auto bitrate = std::clamp<std::uint64_t>(pixels_per_second / 2, 40'000'000, 160'000'000);
        output_type->SetUINT32(MF_MT_AVG_BITRATE, static_cast<UINT32>(std::min<std::uint64_t>(bitrate, std::numeric_limits<UINT32>::max())));
        DWORD stream_index = 0;
        hr = writer->AddStream(output_type.Get(), &stream_index);
        if (FAILED(hr)) { error = "Native H.264 output is unavailable: " + hresult_text(hr); break; }
        ComPtr<IMFMediaType> input_type;
        if (FAILED(MFCreateMediaType(&input_type))) { error = "Could not create RGB32 sink type."; break; }
        input_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        input_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        MFSetAttributeSize(input_type.Get(), MF_MT_FRAME_SIZE, width, height);
        MFSetAttributeRatio(input_type.Get(), MF_MT_FRAME_RATE, static_cast<UINT32>(fps), 1);
        MFSetAttributeRatio(input_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        input_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        input_type->SetUINT32(MF_MT_DEFAULT_STRIDE, width * 4);
        hr = writer->SetInputMediaType(stream_index, input_type.Get(), nullptr);
        if (FAILED(hr)) { error = "Native RGB32 output negotiation failed: " + hresult_text(hr); break; }

        std::vector<AudioOutput> audio_outputs;
        constexpr UINT32 mixed_audio_channels = 2;
        constexpr UINT32 mixed_audio_sample_rate = 48'000;
        DWORD audio_stream_index = 0;
        for (const auto& track : audio_tracks) {
            if (!std::filesystem::is_regular_file(track.input_path)) {
                error = "Audio sidecar does not exist: " + track.input_path.string();
                break;
            }
            AudioOutput audio;
            ComPtr<IMFAttributes> audio_reader_attributes;
            if (FAILED(MFCreateAttributes(&audio_reader_attributes, 1))) { error = "Native audio reader attributes failed."; break; }
            hr = MFCreateSourceReaderFromURL(track.input_path.wstring().c_str(), audio_reader_attributes.Get(), &audio.reader);
            if (FAILED(hr)) { error = "Could not open audio sidecar: " + hresult_text(hr); break; }
            audio.reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
            audio.reader->SetStreamSelection(MF_SOURCE_READER_FIRST_AUDIO_STREAM, TRUE);
            ComPtr<IMFMediaType> pcm_input;
            if (SUCCEEDED(MFCreateMediaType(&pcm_input))) {
                pcm_input->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
                pcm_input->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_PCM);
                pcm_input->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, mixed_audio_channels);
                pcm_input->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, mixed_audio_sample_rate);
                pcm_input->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
                pcm_input->SetUINT32(MF_MT_AUDIO_VALID_BITS_PER_SAMPLE, 16);
                pcm_input->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, mixed_audio_channels * 2);
                pcm_input->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, mixed_audio_sample_rate * mixed_audio_channels * 2);
            } else {
                error = "PCM input type allocation failed.";
                break;
            }
            hr = audio.reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_AUDIO_STREAM, nullptr, pcm_input.Get());
            if (FAILED(hr)) { error = "Native audio PCM conversion failed: " + hresult_text(hr); break; }
            audio_outputs.push_back(std::move(audio));
        }
        if (!error.empty()) break;
        if (!audio_outputs.empty()) {
            ComPtr<IMFMediaType> audio_output;
            if (FAILED(MFCreateMediaType(&audio_output))) { error = "AAC output type allocation failed."; break; }
            audio_output->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
            audio_output->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_AAC);
            audio_output->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, mixed_audio_channels);
            audio_output->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, mixed_audio_sample_rate);
            audio_output->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, 1);
            audio_output->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
            audio_output->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, 24'000);
            audio_output->SetUINT32(MF_MT_FIXED_SIZE_SAMPLES, TRUE);
            audio_output->SetUINT32(MF_MT_ALL_SAMPLES_INDEPENDENT, TRUE);
            audio_output->SetUINT32(MF_MT_AAC_PAYLOAD_TYPE, 0);
            audio_output->SetUINT32(MF_MT_AAC_AUDIO_PROFILE_LEVEL_INDICATION, 0x29);
            hr = writer->AddStream(audio_output.Get(), &audio_stream_index);
            if (FAILED(hr)) { error = "Native AAC stream creation failed: " + hresult_text(hr); break; }
            // Sink writers need the uncompressed input type for the encoder.
            ComPtr<IMFMediaType> audio_input;
            if (FAILED(MFCreateMediaType(&audio_input))) {
                error = "PCM output type allocation failed.";
                break;
            }
            audio_input->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Audio);
            audio_input->SetGUID(MF_MT_SUBTYPE, MFAudioFormat_PCM);
            audio_input->SetUINT32(MF_MT_AUDIO_NUM_CHANNELS, mixed_audio_channels);
            audio_input->SetUINT32(MF_MT_AUDIO_SAMPLES_PER_SECOND, mixed_audio_sample_rate);
            audio_input->SetUINT32(MF_MT_AUDIO_BITS_PER_SAMPLE, 16);
            audio_input->SetUINT32(MF_MT_AUDIO_VALID_BITS_PER_SAMPLE, 16);
            audio_input->SetUINT32(MF_MT_AUDIO_BLOCK_ALIGNMENT, mixed_audio_channels * 2);
            audio_input->SetUINT32(MF_MT_AUDIO_AVG_BYTES_PER_SECOND, mixed_audio_sample_rate * mixed_audio_channels * 2);
            hr = writer->SetInputMediaType(audio_stream_index, audio_input.Get(), nullptr);
            if (FAILED(hr)) { error = "Native PCM-to-AAC negotiation failed: " + hresult_text(hr); break; }
        }

        std::vector<VideoOverlay> overlays;
        for (const auto& placement : video_overlays) {
            if (!std::filesystem::is_regular_file(placement.input_path)) {
                error = "Camera overlay sidecar does not exist: " + placement.input_path.string();
                break;
            }
            VideoOverlay overlay;
            ComPtr<IMFAttributes> overlay_attributes;
            if (FAILED(MFCreateAttributes(&overlay_attributes, 1))) { error = "Camera overlay reader attributes failed."; break; }
            overlay_attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
            hr = MFCreateSourceReaderFromURL(placement.input_path.wstring().c_str(), overlay_attributes.Get(), &overlay.reader);
            if (FAILED(hr)) { error = "Could not open camera overlay: " + hresult_text(hr); break; }
            overlay.reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
            overlay.reader->SetStreamSelection(MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE);
            ComPtr<IMFMediaType> native_overlay_type;
            hr = overlay.reader->GetNativeMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, &native_overlay_type);
            if (FAILED(hr) || FAILED(MFGetAttributeSize(native_overlay_type.Get(), MF_MT_FRAME_SIZE, &overlay.width, &overlay.height))) {
                error = "Camera overlay has no readable video format."; break;
            }
            UINT32 overlay_num = 30, overlay_den = 1;
            MFGetAttributeRatio(native_overlay_type.Get(), MF_MT_FRAME_RATE, &overlay_num, &overlay_den);
            ComPtr<IMFMediaType> rgb_type;
            if (FAILED(MFCreateMediaType(&rgb_type))) { error = "Camera overlay RGB32 type allocation failed."; break; }
            rgb_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
            rgb_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
            MFSetAttributeSize(rgb_type.Get(), MF_MT_FRAME_SIZE, overlay.width, overlay.height);
            MFSetAttributeRatio(rgb_type.Get(), MF_MT_FRAME_RATE, overlay_num, overlay_den ? overlay_den : 1);
            MFSetAttributeRatio(rgb_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
            rgb_type->SetUINT32(MF_MT_DEFAULT_STRIDE, overlay.width * 4);
            hr = overlay.reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, nullptr, rgb_type.Get());
            if (FAILED(hr)) { error = "Camera overlay RGB32 negotiation failed: " + hresult_text(hr); break; }
            overlays.push_back(std::move(overlay));
        }
        if (!error.empty()) break;
        hr = writer->BeginWriting();
        if (FAILED(hr)) { error = "Native MP4 writer could not begin: " + hresult_text(hr); break; }

        std::int64_t frame_index = 0;
        for (;;) {
            DWORD stream_flags = 0;
            LONGLONG timestamp = 0;
            ComPtr<IMFSample> sample;
            hr = reader->ReadSample(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, nullptr, &stream_flags, &timestamp, &sample);
            if (FAILED(hr)) { error = "Native source decode failed: " + hresult_text(hr); break; }
            if ((stream_flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0) break;
            if (!sample) continue;
            ComPtr<IMFMediaBuffer> source_buffer;
            if (FAILED(sample->ConvertToContiguousBuffer(&source_buffer))) { error = "Could not access decoded video frame."; break; }
            BYTE* source_data = nullptr; DWORD source_max = 0, source_current = 0;
            if (FAILED(source_buffer->Lock(&source_data, &source_max, &source_current))) { error = "Could not lock decoded video frame."; break; }
            const std::int64_t time_us = timestamp > 0 ? static_cast<std::int64_t>(timestamp / 10) : frame_index * 1'000'000LL / fps;
            std::vector<std::uint8_t> pixels(static_cast<std::size_t>(width) * height * 4);
            const CameraState render_state = camera_at(time_us, regions, keyframes);
            crop_and_scale(source_data, static_cast<int>(source_width), static_cast<int>(source_height), static_cast<int>(source_width) * 4,
                pixels.data(), width, height, render_state, still_cursor);
            source_buffer->Unlock();
            draw_cursor(pixels, width, height, render_state, still_cursor, cursor_samples, cursor_effect, cursor_size, time_us);
            const LONGLONG output_time = frame_index * 10'000'000LL / fps;
            for (std::size_t overlay_index = 0; overlay_index < overlays.size(); ++overlay_index) {
                if (!read_video_overlay_until(overlays[overlay_index], output_time, error)) break;
                const auto& placement = video_overlays[overlay_index];
                const std::int64_t output_us = static_cast<std::int64_t>(output_time / 10);
                if ((placement.start_us > 0 && output_us < placement.start_us)
                    || (placement.end_us > 0 && output_us > placement.end_us)) {
                    continue;
                }
                composite_overlay(pixels, width, height, overlays[overlay_index], placement);
            }
            if (!error.empty()) break;
            if (!audio_outputs.empty()
                && !write_mixed_audio_until(audio_outputs, writer.Get(), audio_stream_index,
                    mixed_audio_channels, mixed_audio_sample_rate, output_time, false, error)) {
                break;
            }
            if (!error.empty()) break;
            ComPtr<IMFMediaBuffer> destination_buffer;
            if (FAILED(MFCreateMemoryBuffer(static_cast<DWORD>(pixels.size()), &destination_buffer))) { error = "Could not allocate output video frame."; break; }
            BYTE* destination_data = nullptr; DWORD destination_max = 0, destination_current = 0;
            if (FAILED(destination_buffer->Lock(&destination_data, &destination_max, &destination_current))) { error = "Could not lock output video frame."; break; }
            std::memcpy(destination_data, pixels.data(), pixels.size());
            destination_buffer->Unlock();
            destination_buffer->SetCurrentLength(static_cast<DWORD>(pixels.size()));
            ComPtr<IMFSample> destination_sample;
            if (FAILED(MFCreateSample(&destination_sample))) { error = "Could not create output video sample."; break; }
            destination_sample->AddBuffer(destination_buffer.Get());
            destination_sample->SetSampleTime(output_time);
            destination_sample->SetSampleDuration(10'000'000LL / fps);
            hr = writer->WriteSample(stream_index, destination_sample.Get());
            if (FAILED(hr)) { error = "Native MP4 frame write failed: " + hresult_text(hr); break; }
            ++frame_index;
        }
        if (!error.empty()) break;
        if (!audio_outputs.empty()
            && !write_mixed_audio_until(audio_outputs, writer.Get(), audio_stream_index,
                mixed_audio_channels, mixed_audio_sample_rate, 0, true, error)) {
            break;
        }
        if (!error.empty()) break;
        hr = writer->Finalize();
        if (FAILED(hr)) { error = "Native MP4 finalization failed: " + hresult_text(hr); break; }
        success = true;
    } while (false);
    writer.Reset();
    reader.Reset();
    MFShutdown();
    if (owns_com) CoUninitialize();
    return success;
}

}  // namespace studio_native

#else

namespace studio_native {
bool export_video_with_zoom(
    const std::filesystem::path&, const std::filesystem::path&, int, int, int,
    const std::vector<NativeZoomRegion>&, const std::vector<NativeZoomKeyframe>&,
    const std::vector<NativeAudioTrack>&,
    const std::vector<NativeVideoOverlay>&,
    bool, bool, const std::vector<NativeCursorSample>&, const std::string&, double, std::string& error) {
    error = "Native Media Foundation export is only available on Windows.";
    return false;
}
}  // namespace studio_native

#endif
