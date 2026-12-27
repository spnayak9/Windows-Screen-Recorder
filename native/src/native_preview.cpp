#include "studio_native/native_preview.hpp"

#ifdef _WIN32

#include <windows.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <wrl/client.h>

#include <algorithm>
#include <map>
#include <mutex>
#include <sstream>

using Microsoft::WRL::ComPtr;

namespace studio_native {
namespace {

std::string hresult_text(HRESULT value) {
    std::ostringstream out;
    out << "0x" << std::hex << std::uppercase << static_cast<unsigned long>(value);
    return out.str();
}

std::mutex& preview_mutex() {
    static std::mutex mutex;
    return mutex;
}

// The old implementation opened and negotiated the MP4 on every playhead
// tick.  Keep one Source Reader per preview process and reuse it for sequential
// playback.  Random seeks still use SetCurrentPosition, while normal playback
// simply advances the already-decoded reader.
struct PreviewCache {
    ComPtr<IMFSourceReader> reader;
    ComPtr<IMFMediaType> type;
    std::int64_t timestamp_us{-1};
};

std::map<std::wstring, PreviewCache>& preview_caches() {
    static std::map<std::wstring, PreviewCache> caches;
    return caches;
}

HRESULT ensure_media_foundation() {
    static std::once_flag once;
    static HRESULT result = E_FAIL;
    std::call_once(once, [] { result = MFStartup(MF_VERSION, MFSTARTUP_FULL); });
    return result;
}

bool read_rgba(IMFSample* sample, IMFMediaType* type, NativeVideoFrame& frame, std::string& error) {
    UINT32 width = 0;
    UINT32 height = 0;
    if (FAILED(MFGetAttributeSize(type, MF_MT_FRAME_SIZE, &width, &height)) || width == 0 || height == 0) {
        error = "Media Foundation preview did not provide a valid video size.";
        return false;
    }

    UINT32 stride_attribute = 0;
    int stride = static_cast<int>(width) * 4;
    if (SUCCEEDED(type->GetUINT32(MF_MT_DEFAULT_STRIDE, &stride_attribute))) {
        stride = static_cast<std::int32_t>(stride_attribute);
    }
    const int absolute_stride = std::abs(stride);

    ComPtr<IMFMediaBuffer> buffer;
    if (FAILED(sample->ConvertToContiguousBuffer(&buffer))) {
        error = "Media Foundation could not expose the preview frame buffer.";
        return false;
    }
    BYTE* data = nullptr;
    DWORD maximum = 0;
    DWORD current = 0;
    if (FAILED(buffer->Lock(&data, &maximum, &current))) {
        error = "Media Foundation could not lock the preview frame buffer.";
        return false;
    }
    const std::size_t required = static_cast<std::size_t>(absolute_stride) * height;
    if (data == nullptr || current < required) {
        buffer->Unlock();
        error = "Media Foundation returned a truncated preview frame.";
        return false;
    }

    frame.width = static_cast<int>(width);
    frame.height = static_cast<int>(height);
    frame.rgba.resize(static_cast<std::size_t>(width) * height * 4);
    for (UINT32 y = 0; y < height; ++y) {
        const BYTE* source_row = nullptr;
        if (stride >= 0) {
            source_row = data + static_cast<std::size_t>(y) * absolute_stride;
        } else {
            source_row = data + static_cast<std::size_t>(height - 1 - y) * absolute_stride;
        }
        auto* destination_row = frame.rgba.data() + static_cast<std::size_t>(y) * width * 4;
        for (UINT32 x = 0; x < width; ++x) {
            const BYTE* source = source_row + static_cast<std::size_t>(x) * 4;
            // MFVideoFormat_RGB32 is laid out as B, G, R, X in memory.
            destination_row[x * 4 + 0] = source[2];
            destination_row[x * 4 + 1] = source[1];
            destination_row[x * 4 + 2] = source[0];
            destination_row[x * 4 + 3] = 255;
        }
    }
    buffer->Unlock();
    return true;
}

}  // namespace

bool decode_video_frame(
    const std::filesystem::path& input_path,
    std::int64_t requested_time_us,
    NativeVideoFrame& frame,
    std::string& error) {
    std::lock_guard lock(preview_mutex());
    frame = {};
    error.clear();

    const HRESULT com_result = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const bool owns_com = SUCCEEDED(com_result);
    if (FAILED(com_result) && com_result != RPC_E_CHANGED_MODE) {
        error = "COM initialization for preview failed: " + hresult_text(com_result);
        return false;
    }
    const HRESULT mf_result = ensure_media_foundation();
    if (FAILED(mf_result)) {
        if (owns_com) CoUninitialize();
        error = "Media Foundation preview initialization failed: " + hresult_text(mf_result);
        return false;
    }

    bool success = false;
    do {
        auto& cache = preview_caches()[input_path.wstring()];
        auto& reader = cache.reader;
        auto& current_type = cache.type;
        if (!reader) {
            ComPtr<IMFAttributes> attributes;
            if (FAILED(MFCreateAttributes(&attributes, 3))) {
                error = "Could not allocate Media Foundation preview attributes.";
                break;
            }
            attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
            attributes->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, FALSE);
            attributes->SetUINT32(MF_READWRITE_DISABLE_CONVERTERS, FALSE);
            const HRESULT open_result = MFCreateSourceReaderFromURL(input_path.wstring().c_str(), attributes.Get(), &reader);
            if (FAILED(open_result)) {
                error = "Could not open source video for preview: " + hresult_text(open_result);
                break;
            }
            reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
            reader->SetStreamSelection(MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE);

            ComPtr<IMFMediaType> rgb_type;
            if (FAILED(MFCreateMediaType(&rgb_type))) {
                error = "Could not allocate the RGB32 preview type.";
                break;
            }
            rgb_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
            rgb_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
            rgb_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
            if (FAILED(reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, nullptr, rgb_type.Get()))) {
                error = "Media Foundation could not negotiate an RGB32 preview decoder.";
                break;
            }
            if (FAILED(reader->GetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, &current_type))) {
                error = "Media Foundation did not return the negotiated preview type.";
                break;
            }
            cache.timestamp_us = -1;
        }

        PROPVARIANT position;
        PropVariantInit(&position);
        position.vt = VT_I8;
        position.hVal.QuadPart = static_cast<LONGLONG>(std::max<std::int64_t>(0, requested_time_us)) * 10;
        const std::int64_t requested = std::max<std::int64_t>(0, requested_time_us);
        const bool sequential = cache.timestamp_us >= 0
            && requested >= cache.timestamp_us
            && requested - cache.timestamp_us <= 500'000;
        if (sequential) {
            PropVariantClear(&position);
        } else {
            HRESULT seek_result = reader->SetCurrentPosition(GUID_NULL, position);
            PropVariantClear(&position);
            if (FAILED(seek_result)) {
                error = "Media Foundation could not seek the preview decoder: " + hresult_text(seek_result);
                break;
            }
        }

        for (;;) {
            DWORD flags = 0;
            LONGLONG timestamp = 0;
            ComPtr<IMFSample> sample;
            const HRESULT read_result = reader->ReadSample(
                MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, nullptr, &flags, &timestamp, &sample);
            if (FAILED(read_result)) {
                error = "Media Foundation preview decode failed: " + hresult_text(read_result);
                break;
            }
            if ((flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0) {
                error = "The preview position is beyond the end of the video.";
                break;
            }
            if (!sample) continue;
            frame.timestamp_us = timestamp > 0 ? static_cast<std::int64_t>(timestamp / 10) : requested;
            cache.timestamp_us = frame.timestamp_us;
            if (frame.timestamp_us < requested) continue;
            success = read_rgba(sample.Get(), current_type.Get(), frame, error);
            break;
        }
    } while (false);

    if (owns_com) CoUninitialize();
    return success;
}

}  // namespace studio_native

#else

namespace studio_native {
bool decode_video_frame(const std::filesystem::path&, std::int64_t, NativeVideoFrame&, std::string& error) {
    error = "Native Media Foundation preview is only available on Windows.";
    return false;
}
}  // namespace studio_native

#endif
