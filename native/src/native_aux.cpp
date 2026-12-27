#include "studio_native/native_aux.hpp"

#ifdef _WIN32

#include <windows.h>
#include <audioclient.h>
#include <ksmedia.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mmdeviceapi.h>
#include <wrl/client.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <limits>
#include <mutex>
#include <sstream>
#include <thread>

using Microsoft::WRL::ComPtr;

namespace studio_native {
namespace {

std::string hresult_text(HRESULT value) {
    std::ostringstream out;
    out << "0x" << std::hex << std::uppercase << static_cast<unsigned long>(value);
    return out.str();
}

std::wstring wide(const std::string& value) {
    if (value.empty()) return {};
    const int size = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (size <= 0) return {};
    std::wstring result(static_cast<std::size_t>(size), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size);
    return result;
}

std::wstring allocated_string(IMFActivate* activate, REFGUID key) {
    wchar_t* value = nullptr;
    UINT32 length = 0;
    if (FAILED(activate->GetAllocatedString(key, &value, &length)) || !value) return {};
    std::wstring result(value, length);
    CoTaskMemFree(value);
    return result;
}

std::wstring camera_subtype_name(const GUID& subtype) {
    if (subtype == MFVideoFormat_MJPG) return L"mjpeg";
    if (subtype == MFVideoFormat_H264) return L"h264";
    if (subtype == MFVideoFormat_HEVC) return L"hevc";
    if (subtype == MFVideoFormat_NV12) return L"nv12";
    if (subtype == MFVideoFormat_RGB32) return L"rgb32";
    if (subtype == MFVideoFormat_YUY2) return L"yuy2";
    return L"unknown";
}

struct DeviceGuard {
    IMFMediaSource* source{nullptr};
    ~DeviceGuard() { if (source) source->Shutdown(); }
};

bool set_camera_type(IMFSourceReader* reader, const CaptureRequest& request, UINT32& width, UINT32& height, UINT32& fps_num, UINT32& fps_den) {
    ComPtr<IMFMediaType> selected;
    bool selected_is_exact = false;
    for (DWORD index = 0;; ++index) {
        ComPtr<IMFMediaType> candidate;
        const HRESULT hr = reader->GetNativeMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, index, &candidate);
        if (hr == MF_E_NO_MORE_TYPES) break;
        if (FAILED(hr)) continue;
        UINT32 candidate_width = 0, candidate_height = 0, candidate_num = 0, candidate_den = 1;
        if (FAILED(MFGetAttributeSize(candidate.Get(), MF_MT_FRAME_SIZE, &candidate_width, &candidate_height))) continue;
        MFGetAttributeRatio(candidate.Get(), MF_MT_FRAME_RATE, &candidate_num, &candidate_den);
        GUID subtype{};
        if (FAILED(candidate->GetGUID(MF_MT_SUBTYPE, &subtype))) continue;
        const std::wstring requested_format = wide(request.camera_format);
        const bool matches_format = requested_format.empty() || requested_format == L"auto"
            || camera_subtype_name(subtype) == requested_format;
        const bool matches_size = request.camera_width <= 0 || request.camera_height <= 0
            || (candidate_width == static_cast<UINT32>(request.camera_width) && candidate_height == static_cast<UINT32>(request.camera_height));
        const bool matches_fps = request.camera_fps <= 0 || candidate_den == 0
            || std::abs(static_cast<double>(candidate_num) / candidate_den - request.camera_fps) < 0.5;
        const bool exact = matches_format && matches_size && matches_fps;
        if (!selected || (exact && !selected_is_exact)) {
            selected = candidate;
            selected_is_exact = exact;
            width = candidate_width; height = candidate_height;
            fps_num = candidate_num; fps_den = candidate_den ? candidate_den : 1;
        }
        if (exact) break;
    }
    const bool has_format_constraint = !request.camera_format.empty() && request.camera_format != "auto";
    const bool has_size_constraint = request.camera_width > 0 && request.camera_height > 0;
    const bool has_fps_constraint = request.camera_fps > 0;
    if (!selected || ((has_format_constraint || has_size_constraint || has_fps_constraint) && !selected_is_exact)
        || FAILED(reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, nullptr, selected.Get()))) return false;
    return true;
}

bool set_rgb32_reader_type(IMFSourceReader* reader, UINT32 width, UINT32 height, UINT32 fps_num, UINT32 fps_den, std::string& error) {
    ComPtr<IMFMediaType> type;
    HRESULT hr = MFCreateMediaType(&type);
    if (FAILED(hr)) { error = "Camera RGB32 media type allocation failed: " + hresult_text(hr); return false; }
    type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
    MFSetAttributeSize(type.Get(), MF_MT_FRAME_SIZE, width, height);
    MFSetAttributeRatio(type.Get(), MF_MT_FRAME_RATE, fps_num ? fps_num : 30, fps_den ? fps_den : 1);
    MFSetAttributeRatio(type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
    type->SetUINT32(MF_MT_DEFAULT_STRIDE, width * 4);
    hr = reader->SetCurrentMediaType(MF_SOURCE_READER_FIRST_VIDEO_STREAM, nullptr, type.Get());
    if (FAILED(hr)) { error = "Camera could not provide RGB32 frames: " + hresult_text(hr); return false; }
    return true;
}

bool configure_video_writer(const std::filesystem::path& path, UINT32 width, UINT32 height, UINT32 fps_num, UINT32 fps_den, bool hardware,
    ComPtr<IMFSinkWriter>& writer, DWORD& stream, std::string& error) {
    ComPtr<IMFAttributes> attributes;
    HRESULT hr = MFCreateAttributes(&attributes, 2);
    if (FAILED(hr)) { error = "Camera writer attributes failed: " + hresult_text(hr); return false; }
    attributes->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, hardware ? TRUE : FALSE);
    attributes->SetUINT32(MF_SINK_WRITER_DISABLE_THROTTLING, TRUE);
    std::filesystem::create_directories(path.parent_path());
    hr = MFCreateSinkWriterFromURL(path.wstring().c_str(), nullptr, attributes.Get(), &writer);
    if (FAILED(hr)) { error = "Camera MP4 writer creation failed: " + hresult_text(hr); return false; }
    ComPtr<IMFMediaType> output_type;
    if (FAILED(MFCreateMediaType(&output_type))) { error = "Camera H.264 type allocation failed."; return false; }
    output_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    output_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_H264);
    MFSetAttributeSize(output_type.Get(), MF_MT_FRAME_SIZE, width, height);
    MFSetAttributeRatio(output_type.Get(), MF_MT_FRAME_RATE, fps_num ? fps_num : 30, fps_den ? fps_den : 1);
    MFSetAttributeRatio(output_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
    output_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
    output_type->SetUINT32(MF_MT_AVG_BITRATE, 12'000'000);
    hr = writer->AddStream(output_type.Get(), &stream);
    if (FAILED(hr)) { error = "Camera H.264 stream creation failed: " + hresult_text(hr); return false; }
    ComPtr<IMFMediaType> input_type;
    if (FAILED(MFCreateMediaType(&input_type))) { error = "Camera RGB32 type allocation failed."; return false; }
    input_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    input_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
    MFSetAttributeSize(input_type.Get(), MF_MT_FRAME_SIZE, width, height);
    MFSetAttributeRatio(input_type.Get(), MF_MT_FRAME_RATE, fps_num ? fps_num : 30, fps_den ? fps_den : 1);
    MFSetAttributeRatio(input_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
    input_type->SetUINT32(MF_MT_DEFAULT_STRIDE, width * 4);
    hr = writer->SetInputMediaType(stream, input_type.Get(), nullptr);
    if (FAILED(hr)) { error = "Camera RGB32 writer negotiation failed: " + hresult_text(hr); return false; }
    hr = writer->BeginWriting();
    if (FAILED(hr)) { error = "Camera writer could not begin: " + hresult_text(hr); return false; }
    return true;
}

bool write_sample(IMFSinkWriter* writer, DWORD stream, IMFMediaBuffer* source_buffer, std::size_t bytes, std::int64_t index, int fps, std::string& error) {
    BYTE* source = nullptr; DWORD max_length = 0, current_length = 0;
    HRESULT hr = source_buffer->Lock(&source, &max_length, &current_length);
    if (FAILED(hr)) { error = "Camera decoded frame lock failed: " + hresult_text(hr); return false; }
    ComPtr<IMFMediaBuffer> destination;
    hr = MFCreateMemoryBuffer(static_cast<DWORD>(bytes), &destination);
    if (FAILED(hr)) { source_buffer->Unlock(); error = "Camera output frame allocation failed: " + hresult_text(hr); return false; }
    BYTE* target = nullptr; DWORD target_max = 0, target_current = 0;
    hr = destination->Lock(&target, &target_max, &target_current);
    if (FAILED(hr)) { source_buffer->Unlock(); error = "Camera output frame lock failed: " + hresult_text(hr); return false; }
    std::memcpy(target, source, bytes);
    destination->Unlock();
    source_buffer->Unlock();
    destination->SetCurrentLength(static_cast<DWORD>(bytes));
    ComPtr<IMFSample> sample;
    if (FAILED(MFCreateSample(&sample))) { error = "Camera output sample allocation failed."; return false; }
    sample->AddBuffer(destination.Get());
    sample->SetSampleTime(index * 10'000'000LL / std::max(1, fps));
    sample->SetSampleDuration(10'000'000LL / std::max(1, fps));
    hr = writer->WriteSample(stream, sample.Get());
    if (FAILED(hr)) { error = "Camera sample write failed: " + hresult_text(hr); return false; }
    return true;
}

void write_u32(std::ofstream& stream, std::uint32_t value) {
    stream.write(reinterpret_cast<const char*>(&value), sizeof(value));
}

bool write_wav_placeholder(std::ofstream& stream, const WAVEFORMATEX* format, std::uint32_t format_size) {
    stream.write("RIFF", 4); write_u32(stream, 0); stream.write("WAVE", 4);
    stream.write("fmt ", 4); write_u32(stream, format_size);
    stream.write(reinterpret_cast<const char*>(format), format_size);
    stream.write("data", 4); write_u32(stream, 0);
    return stream.good();
}

void finish_wav(std::ofstream& stream, std::uint32_t format_size, std::uint64_t data_bytes) {
    const auto safe_size = static_cast<std::uint32_t>(std::min<std::uint64_t>(data_bytes, std::numeric_limits<std::uint32_t>::max()));
    const auto riff_size = static_cast<std::uint32_t>(36ULL + format_size + safe_size);
    stream.seekp(4, std::ios::beg); write_u32(stream, riff_size);
    stream.seekp(static_cast<std::streamoff>(12 + 8 + format_size + 4), std::ios::beg); write_u32(stream, safe_size);
    stream.seekp(0, std::ios::end);
}

}  // namespace

class NativeAuxCapture::Impl {
public:
    struct AudioJob {
        bool loopback{false};
        std::string device_id;
        std::filesystem::path output;
        int sample_rate{48000};
        int channels{2};
        int bits{16};
        std::string format{"wav_pcm"};
        std::thread thread;
        std::string error;
    };

    std::atomic<bool> stop_requested{false};
    std::mutex error_mutex;
    std::string error;
    std::thread camera_thread;
    bool camera_requested{false};
    std::string camera_error;
    std::vector<std::unique_ptr<AudioJob>> audio_jobs;

    void set_error(std::string message) {
        std::lock_guard lock(error_mutex);
        if (error.empty()) error = std::move(message);
    }

    void camera_loop(const CaptureRequest& request) {
        const HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        if (FAILED(com_hr) && com_hr != RPC_E_CHANGED_MODE) { set_error("Camera COM initialization failed: " + hresult_text(com_hr)); return; }
        ComPtr<IMFAttributes> attributes;
        IMFActivate** devices = nullptr; UINT32 count = 0;
        HRESULT hr = MFCreateAttributes(&attributes, 1);
        if (SUCCEEDED(hr)) hr = attributes->SetGUID(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID);
        if (SUCCEEDED(hr)) hr = MFEnumDeviceSources(attributes.Get(), &devices, &count);
        ComPtr<IMFMediaSource> source;
        for (UINT32 index = 0; SUCCEEDED(hr) && index < count; ++index) {
            if (allocated_string(devices[index], MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK) == wide(request.camera_id)) {
                hr = devices[index]->ActivateObject(IID_PPV_ARGS(&source));
                break;
            }
        }
        if (devices) {
            for (UINT32 index = 0; index < count; ++index) devices[index]->Release();
            CoTaskMemFree(devices);
        }
        if (!source) { if (SUCCEEDED(hr)) hr = MF_E_NOT_FOUND; set_error("Selected camera is unavailable: " + hresult_text(hr)); if (SUCCEEDED(com_hr)) CoUninitialize(); return; }
        DeviceGuard source_guard{source.Get()};
        ComPtr<IMFSourceReader> reader;
        ComPtr<IMFAttributes> reader_attributes;
        if (FAILED(MFCreateAttributes(&reader_attributes, 1))) { set_error("Camera source reader attributes failed."); if (SUCCEEDED(com_hr)) CoUninitialize(); return; }
        reader_attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);
        reader_attributes->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS,
            (request.camera_decoder_mode == "software" || request.decoder_mode == "software") ? FALSE : TRUE);
        hr = MFCreateSourceReaderFromMediaSource(source.Get(), reader_attributes.Get(), &reader);
        UINT32 width = 0, height = 0, fps_num = 30, fps_den = 1;
        if (SUCCEEDED(hr)) reader->SetStreamSelection(MF_SOURCE_READER_ALL_STREAMS, FALSE);
        if (SUCCEEDED(hr)) reader->SetStreamSelection(MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE);
        if (SUCCEEDED(hr) && !set_camera_type(reader.Get(), request, width, height, fps_num, fps_den)) hr = MF_E_INVALIDMEDIATYPE;
        if (SUCCEEDED(hr) && !set_rgb32_reader_type(reader.Get(), width, height, fps_num, fps_den, camera_error)) hr = MF_E_INVALIDMEDIATYPE;
        ComPtr<IMFSinkWriter> writer; DWORD stream = 0;
        if (SUCCEEDED(hr) && !configure_video_writer(request.output_dir / "camera.mp4", width, height, fps_num, fps_den, request.encoder_name.find("software") == std::string::npos, writer, stream, camera_error)) hr = MF_E_NOTACCEPTING;
        if (FAILED(hr)) { set_error(camera_error.empty() ? "Camera initialization failed: " + hresult_text(hr) : camera_error); if (SUCCEEDED(com_hr)) CoUninitialize(); return; }
        std::int64_t index = 0;
        const int fps = std::max(1, static_cast<int>(fps_num / std::max(1u, fps_den)));
        while (!stop_requested.load()) {
            DWORD flags = 0; LONGLONG timestamp = 0; ComPtr<IMFSample> sample;
            hr = reader->ReadSample(MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, nullptr, &flags, &timestamp, &sample);
            if (FAILED(hr)) { set_error("Camera capture failed: " + hresult_text(hr)); break; }
            if ((flags & MF_SOURCE_READERF_ENDOFSTREAM) != 0) break;
            if (!sample) continue;
            ComPtr<IMFMediaBuffer> buffer;
            if (FAILED(sample->ConvertToContiguousBuffer(&buffer))) { set_error("Camera sample conversion failed."); break; }
            BYTE* data = nullptr; DWORD max_length = 0, current_length = 0;
            if (FAILED(buffer->Lock(&data, &max_length, &current_length))) { set_error("Camera sample lock failed."); break; }
            const std::size_t bytes = static_cast<std::size_t>(width) * height * 4;
            buffer->Unlock();
            if (current_length < bytes) { set_error("Camera returned a truncated RGB32 frame."); break; }
            if (!write_sample(writer.Get(), stream, buffer.Get(), bytes, index++, fps, camera_error)) { set_error(camera_error); break; }
        }
        if (writer) writer->Finalize();
        if (SUCCEEDED(com_hr)) CoUninitialize();
    }

    void audio_loop(AudioJob& job) {
        const HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        if (FAILED(com_hr) && com_hr != RPC_E_CHANGED_MODE) { job.error = "Audio COM initialization failed: " + hresult_text(com_hr); return; }
        ComPtr<IMMDeviceEnumerator> enumerator;
        HRESULT hr = CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&enumerator));
        ComPtr<IMMDevice> device;
        if (SUCCEEDED(hr)) {
            if (job.device_id.empty()) {
                hr = enumerator->GetDefaultAudioEndpoint(job.loopback ? eRender : eCapture, eConsole, &device);
            } else {
                hr = enumerator->GetDevice(wide(job.device_id).c_str(), &device);
            }
        }
        ComPtr<IAudioClient> client;
        WAVEFORMATEX* format = nullptr;
        if (SUCCEEDED(hr)) hr = device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, &client);
        if (SUCCEEDED(hr)) hr = client->GetMixFormat(&format);
        const DWORD flags = job.loopback ? AUDCLNT_STREAMFLAGS_LOOPBACK : 0;
        if (SUCCEEDED(hr)) hr = client->Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 0, 0, format, nullptr);
        ComPtr<IAudioCaptureClient> capture;
        if (SUCCEEDED(hr)) hr = client->GetService(IID_PPV_ARGS(&capture));
        const int requested_rate = job.sample_rate == 44100 || job.sample_rate == 48000
            ? job.sample_rate : 48000;
        const int requested_channels = job.channels == 1 || job.channels == 2 ? job.channels : 2;
        const int requested_bits = job.bits == 16 || job.bits == 24 ? job.bits : 16;
        if (job.format != "wav_pcm") hr = E_INVALIDARG;
        WAVEFORMATEX output_format{};
        if (format) {
            output_format.wFormatTag = WAVE_FORMAT_PCM;
            output_format.nChannels = static_cast<WORD>(requested_channels);
            output_format.nSamplesPerSec = static_cast<DWORD>(requested_rate);
            output_format.wBitsPerSample = static_cast<WORD>(requested_bits);
            output_format.nBlockAlign = static_cast<WORD>(requested_channels * (requested_bits / 8));
            output_format.nAvgBytesPerSec = output_format.nSamplesPerSec * output_format.nBlockAlign;
            output_format.cbSize = 0;
        }
        const std::uint32_t format_size = format ? 16u : 0u;
        std::ofstream output(job.output, std::ios::binary | std::ios::trunc);
        if (SUCCEEDED(hr) && format && (!output || !write_wav_placeholder(output, &output_format, format_size))) hr = E_FAIL;
        if (FAILED(hr)) {
            job.error = "Native audio capture initialization failed: " + hresult_text(hr);
            if (format) CoTaskMemFree(format);
            if (SUCCEEDED(com_hr)) CoUninitialize();
            return;
        }
        hr = client->Start();
        std::uint64_t bytes_written = 0;
        const bool source_float = format->wFormatTag == WAVE_FORMAT_IEEE_FLOAT
            || (format->wFormatTag == WAVE_FORMAT_EXTENSIBLE
                && IsEqualGUID(reinterpret_cast<const WAVEFORMATEXTENSIBLE*>(format)->SubFormat, KSDATAFORMAT_SUBTYPE_IEEE_FLOAT));
        const int source_channels = std::max<int>(1, format->nChannels);
        const int source_rate = std::max<int>(1, static_cast<int>(format->nSamplesPerSec));
        const int source_bits = static_cast<int>(format->wBitsPerSample);
        const int source_sample_bytes = std::max(1, source_bits / 8);
        const auto source_value = [&](const BYTE* data, UINT32 frames, std::size_t frame, int channel) -> float {
            if (!data || frame >= frames) return 0.0f;
            channel = std::clamp(channel, 0, source_channels - 1);
            const std::size_t offset = frame * format->nBlockAlign + static_cast<std::size_t>(channel) * source_sample_bytes;
            if (source_float && source_bits == 32) {
                float value = 0.0f;
                std::memcpy(&value, data + offset, sizeof(value));
                return std::clamp(value, -1.0f, 1.0f);
            }
            if (source_bits == 16) {
                std::int16_t value = 0;
                std::memcpy(&value, data + offset, sizeof(value));
                return static_cast<float>(value) / 32768.0f;
            }
            if (source_bits == 24) {
                const auto* bytes = data + offset;
                std::int32_t value = static_cast<std::int32_t>(bytes[0])
                    | (static_cast<std::int32_t>(bytes[1]) << 8)
                    | (static_cast<std::int32_t>(bytes[2]) << 16);
                if ((value & 0x00800000) != 0) value |= 0xFF000000;
                return static_cast<float>(value) / 8388608.0f;
            }
            if (source_bits == 32) {
                std::int32_t value = 0;
                std::memcpy(&value, data + offset, sizeof(value));
                return static_cast<float>(value) / 2147483648.0f;
            }
            return 0.0f;
        };
        const auto append_packet = [&](const BYTE* data, UINT32 frames, bool silent) -> std::vector<std::uint8_t> {
            const auto output_frames = std::max<std::size_t>(1, static_cast<std::size_t>(std::llround(
                static_cast<double>(frames) * requested_rate / source_rate)));
            const std::size_t output_bytes = output_frames * output_format.nBlockAlign;
            std::vector<std::uint8_t> result(output_bytes, 0);
            if (silent || !data || frames == 0) return result;
            const auto channel_value = [&](std::size_t source_frame, int output_channel) -> float {
                if (requested_channels == 1) {
                    float sum = 0.0f;
                    for (int channel = 0; channel < source_channels; ++channel) sum += source_value(data, frames, source_frame, channel);
                    return sum / static_cast<float>(source_channels);
                }
                if (source_channels == 1) return source_value(data, frames, source_frame, 0);
                return source_value(data, frames, source_frame, std::min(output_channel, source_channels - 1));
            };
            for (std::size_t frame_index = 0; frame_index < output_frames; ++frame_index) {
                const double position = output_frames <= 1 || frames <= 1
                    ? 0.0 : static_cast<double>(frame_index) * (frames - 1) / (output_frames - 1);
                const auto left = static_cast<std::size_t>(std::floor(position));
                const auto right = std::min<std::size_t>(frames - 1, left + 1);
                const float amount = static_cast<float>(position - left);
                for (int channel = 0; channel < requested_channels; ++channel) {
                    const float value = std::clamp(
                        channel_value(left, channel) * (1.0f - amount) + channel_value(right, channel) * amount,
                        -1.0f, 1.0f);
                    auto* target = result.data() + frame_index * output_format.nBlockAlign + channel * (requested_bits / 8);
                    if (requested_bits == 16) {
                        const auto sample = static_cast<std::int16_t>(std::lround(value * 32767.0f));
                        std::memcpy(target, &sample, sizeof(sample));
                    } else {
                        const auto sample = static_cast<std::int32_t>(std::lround(value * 8388607.0f));
                        target[0] = static_cast<std::uint8_t>(sample & 0xFF);
                        target[1] = static_cast<std::uint8_t>((sample >> 8) & 0xFF);
                        target[2] = static_cast<std::uint8_t>((sample >> 16) & 0xFF);
                    }
                }
            }
            return result;
        };
        while (SUCCEEDED(hr) && !stop_requested.load()) {
            UINT32 packet_count = 0;
            hr = capture->GetNextPacketSize(&packet_count);
            if (FAILED(hr)) break;
            if (packet_count == 0) { std::this_thread::sleep_for(std::chrono::milliseconds(3)); continue; }
            while (packet_count > 0 && !stop_requested.load()) {
                BYTE* data = nullptr; UINT32 frames = 0; DWORD packet_flags = 0;
                hr = capture->GetBuffer(&data, &frames, &packet_flags, nullptr, nullptr);
                if (FAILED(hr)) break;
                const auto converted = append_packet(data, frames, (packet_flags & AUDCLNT_BUFFERFLAGS_SILENT) != 0);
                output.write(reinterpret_cast<const char*>(converted.data()), static_cast<std::streamsize>(converted.size()));
                bytes_written += converted.size();
                capture->ReleaseBuffer(frames);
                if (FAILED(capture->GetNextPacketSize(&packet_count))) { packet_count = 0; break; }
            }
        }
        client->Stop();
        finish_wav(output, format_size, bytes_written);
        output.close();
        CoTaskMemFree(format);
        if (SUCCEEDED(com_hr)) CoUninitialize();
        if (FAILED(hr) && !stop_requested.load()) job.error = "Native audio capture failed: " + hresult_text(hr);
    }
};

NativeAuxCapture::NativeAuxCapture() : impl_(std::make_unique<Impl>()) {}
NativeAuxCapture::~NativeAuxCapture() { std::string ignored; stop(ignored); }

bool NativeAuxCapture::start(const CaptureRequest& request, std::string& error) {
    if (!impl_) impl_ = std::make_unique<Impl>();
    impl_->stop_requested.store(false);
    impl_->error.clear();
    impl_->audio_jobs.clear();
    if (!request.camera_id.empty()) {
        impl_->camera_requested = true;
        impl_->camera_thread = std::thread([state = impl_.get(), request] { state->camera_loop(request); });
    }
    if (request.capture_system_audio) {
        auto job = std::make_unique<Impl::AudioJob>();
        job->loopback = true; job->output = request.output_dir / "system-audio.wav";
        job->sample_rate = request.microphone_sample_rate; job->channels = request.microphone_channels;
        job->bits = request.microphone_bits; job->format = request.microphone_format;
        job->thread = std::thread([state = impl_.get(), pointer = job.get()] { state->audio_loop(*pointer); });
        impl_->audio_jobs.push_back(std::move(job));
    }
    if (request.capture_microphone) {
        auto job = std::make_unique<Impl::AudioJob>();
        job->device_id = request.microphone_id; job->output = request.output_dir / "microphone.wav";
        job->sample_rate = request.microphone_sample_rate; job->channels = request.microphone_channels;
        job->bits = request.microphone_bits; job->format = request.microphone_format;
        job->thread = std::thread([state = impl_.get(), pointer = job.get()] { state->audio_loop(*pointer); });
        impl_->audio_jobs.push_back(std::move(job));
    }
    error.clear();
    return true;
}

bool NativeAuxCapture::stop(std::string& error) {
    if (!impl_) return true;
    impl_->stop_requested.store(true);
    if (impl_->camera_thread.joinable()) impl_->camera_thread.join();
    for (auto& job : impl_->audio_jobs) if (job->thread.joinable()) job->thread.join();
    std::lock_guard lock(impl_->error_mutex);
    error = impl_->error;
    if (error.empty()) {
        if (!impl_->camera_error.empty()) error = impl_->camera_error;
        for (const auto& job : impl_->audio_jobs) if (!job->error.empty()) { error = job->error; break; }
    }
    impl_->audio_jobs.clear();
    return error.empty();
}

}  // namespace studio_native

#else

namespace studio_native {
class NativeAuxCapture::Impl {};
NativeAuxCapture::NativeAuxCapture() : impl_(std::make_unique<Impl>()) {}
NativeAuxCapture::~NativeAuxCapture() = default;
bool NativeAuxCapture::start(const CaptureRequest&, std::string& error) { error = "Native audio/camera capture is only available on Windows."; return false; }
bool NativeAuxCapture::stop(std::string&) { return true; }
}  // namespace studio_native

#endif
