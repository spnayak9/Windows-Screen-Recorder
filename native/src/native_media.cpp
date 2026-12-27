#include "studio_native/native_media.hpp"

#ifdef _WIN32

#include <windows.h>
#include <audioclient.h>
#include <codecapi.h>
#include <d3d11.h>
#include <dxgi1_2.h>
#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mmdeviceapi.h>
#include <propkey.h>
#include <propvarutil.h>
#include <functiondiscoverykeys_devpkey.h>
#include <wrl/client.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstring>
#include <deque>
#include <fstream>
#include <limits>
#include <sstream>
#include <thread>
#include <unordered_map>

using Microsoft::WRL::ComPtr;
using winrt::Windows::Graphics::SizeInt32;
using winrt::Windows::Graphics::Capture::GraphicsCaptureItem;
using winrt::Windows::Graphics::Capture::GraphicsCaptureSession;
using winrt::Windows::Graphics::Capture::Direct3D11CaptureFramePool;
using winrt::Windows::Graphics::DirectX::DirectXPixelFormat;
using winrt::Windows::Graphics::DirectX::Direct3D11::IDirect3DDevice;

namespace studio_native {
namespace {

std::wstring json_escape(const std::wstring& value) {
    std::wostringstream out;
    for (wchar_t ch : value) {
        switch (ch) {
        case L'"': out << L"\\\""; break;
        case L'\\': out << L"\\\\"; break;
        case L'\n': out << L"\\n"; break;
        case L'\r': out << L"\\r"; break;
        case L'\t': out << L"\\t"; break;
        default:
            if (ch < 0x20) out << L"\\u" << std::hex << static_cast<unsigned int>(ch) << std::dec;
            else out << ch;
        }
    }
    return out.str();
}

std::string utf8(const std::wstring& value) {
    if (value.empty()) return {};
    const int size = WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0, nullptr, nullptr);
    if (size <= 0) return {};
    std::string result(static_cast<std::size_t>(size), '\0');
    WideCharToMultiByte(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size, nullptr, nullptr);
    return result;
}

std::wstring wide(const std::string& value) {
    if (value.empty()) return {};
    const int size = MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);
    if (size <= 0) return {};
    std::wstring result(static_cast<std::size_t>(size), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size);
    return result;
}

std::string hresult_text(HRESULT value) {
    wchar_t buffer[64]{};
    swprintf_s(buffer, L"0x%08lX", static_cast<unsigned long>(value));
    return utf8(buffer);
}

std::wstring window_text(HWND handle) {
    const int length = GetWindowTextLengthW(handle);
    if (length <= 0) return {};
    std::wstring title(static_cast<std::size_t>(length + 1), L'\0');
    GetWindowTextW(handle, title.data(), length + 1);
    title.resize(wcslen(title.c_str()));
    return title;
}

HWND find_visible_window(const std::wstring& title) {
    struct Search { const std::wstring* title; HWND result; } search{&title, nullptr};
    EnumWindows([](HWND handle, LPARAM value) -> BOOL {
        auto* search = reinterpret_cast<Search*>(value);
        if (!IsWindowVisible(handle) || IsIconic(handle)) return TRUE;
        if (window_text(handle) == *search->title) {
            search->result = handle;
            return FALSE;
        }
        return TRUE;
    }, reinterpret_cast<LPARAM>(&search));
    return search.result;
}

std::vector<MONITORINFO> display_infos() {
    std::vector<MONITORINFO> result;
    EnumDisplayMonitors(nullptr, nullptr, [](HMONITOR handle, HDC, LPRECT, LPARAM data) -> BOOL {
        auto* result = reinterpret_cast<std::vector<MONITORINFO>*>(data);
        MONITORINFO info{};
        info.cbSize = sizeof(info);
        if (GetMonitorInfoW(handle, &info)) result->push_back(info);
        return TRUE;
    }, reinterpret_cast<LPARAM>(&result));
    return result;
}

HMONITOR monitor_for_index(int index) {
    const auto monitors = display_infos();
    if (monitors.empty()) return nullptr;
    const int safe_index = index < 0 ? 0 : index;
    if (safe_index >= static_cast<int>(monitors.size())) return nullptr;
    std::pair<int, HMONITOR> state{safe_index, nullptr};
    EnumDisplayMonitors(nullptr, nullptr, [](HMONITOR handle, HDC, LPRECT, LPARAM data) -> BOOL {
        auto* state = reinterpret_cast<std::pair<int, HMONITOR>*>(data);
        if (state->first-- == 0) { state->second = handle; return FALSE; }
        return TRUE;
    }, reinterpret_cast<LPARAM>(&state));
    return state.second;
}

std::wstring allocated_string(IMFActivate* activate, REFGUID key) {
    wchar_t* value = nullptr;
    UINT32 length = 0;
    if (FAILED(activate->GetAllocatedString(key, &value, &length)) || !value) return {};
    std::wstring result(value, length);
    CoTaskMemFree(value);
    return result;
}

std::wstring property_string(IMMDevice* device, REFPROPERTYKEY key) {
    ComPtr<IPropertyStore> store;
    if (FAILED(device->OpenPropertyStore(STGM_READ, &store))) return {};
    PROPVARIANT value;
    PropVariantInit(&value);
    std::wstring result;
    if (SUCCEEDED(store->GetValue(key, &value)) && value.vt == VT_LPWSTR && value.pwszVal) result = value.pwszVal;
    PropVariantClear(&value);
    return result;
}

std::wstring subtype_name(const GUID& subtype) {
    if (subtype == MFVideoFormat_MJPG) return L"mjpeg";
    if (subtype == MFVideoFormat_H264) return L"h264";
    if (subtype == MFVideoFormat_HEVC) return L"hevc";
    if (subtype == MFVideoFormat_NV12) return L"nv12";
    if (subtype == MFVideoFormat_RGB32) return L"rgb32";
    if (subtype == MFVideoFormat_YUY2) return L"yuy2";
    return L"unknown";
}

std::wstring camera_types(IMFMediaSource* source) {
    ComPtr<IMFSourceReader> reader;
    if (FAILED(MFCreateSourceReaderFromMediaSource(source, nullptr, &reader))) return L"[]";
    std::wostringstream out;
    out << L"[";
    bool first = true;
    for (DWORD index = 0;; ++index) {
        ComPtr<IMFMediaType> type;
        const HRESULT hr = reader->GetNativeMediaType(static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM), index, &type);
        if (hr == MF_E_NO_MORE_TYPES) break;
        if (FAILED(hr)) continue;
        GUID subtype{};
        UINT32 width = 0, height = 0, numerator = 0, denominator = 1;
        if (FAILED(type->GetGUID(MF_MT_SUBTYPE, &subtype)) || FAILED(MFGetAttributeSize(type.Get(), MF_MT_FRAME_SIZE, &width, &height))) continue;
        if (FAILED(MFGetAttributeRatio(type.Get(), MF_MT_FRAME_RATE, &numerator, &denominator))) {
            if (FAILED(MFGetAttributeRatio(type.Get(), MF_MT_FRAME_RATE_RANGE_MAX, &numerator, &denominator))) continue;
        }
        if (!first) out << L",";
        first = false;
        const UINT32 safe_denominator = denominator ? denominator : 1;
        out << L"{\"width\":" << width << L",\"height\":" << height
            << L",\"fps\":" << (static_cast<double>(numerator) / safe_denominator)
            << L",\"fps_num\":" << numerator << L",\"fps_den\":" << safe_denominator
            << L",\"format\":\"" << json_escape(subtype_name(subtype)) << L"\",\"default\":"
            << (index == 0 ? L"true" : L"false") << L"}";
    }
    out << L"]";
    return out.str();
}

std::wstring audio_formats(IMMDevice* device) {
    ComPtr<IAudioClient> client;
    if (FAILED(device->Activate(__uuidof(IAudioClient), CLSCTX_ALL, nullptr, &client))) return L"[]";
    WAVEFORMATEX* format = nullptr;
    if (FAILED(client->GetMixFormat(&format)) || !format) return L"[]";
    const wchar_t* representation = format->wFormatTag == WAVE_FORMAT_IEEE_FLOAT ? L"float" : L"pcm";
    std::wostringstream out;
    out << L"[";
    bool first = true;
    const auto emit = [&](int sample_rate, int channels, int bits, const wchar_t* value_representation, bool native, bool conversion_required) {
        if (!first) out << L",";
        first = false;
        out << L"{\"sample_rate\":" << sample_rate
            << L",\"channels\":" << channels
            << L",\"bits_per_sample\":" << bits
            << L",\"representation\":\"" << value_representation
            << L"\",\"mode\":\"shared_mix\",\"native\":" << (native ? L"true" : L"false")
            << L",\"conversion_required\":" << (conversion_required ? L"true" : L"false") << L"}";
    };
    emit(static_cast<int>(format->nSamplesPerSec), static_cast<int>(format->nChannels), static_cast<int>(format->wBitsPerSample), representation, true, false);
    // The recorder performs this small PCM conversion natively after WASAPI
    // capture. Advertising the bounded set here keeps the settings dialog
    // honest while preserving the actual endpoint's native mix format above.
    for (const int sample_rate : {44100, 48000}) {
        for (const int channels : {1, 2}) {
            for (const int bits : {16, 24}) {
                const bool same = static_cast<int>(format->nSamplesPerSec) == sample_rate
                    && static_cast<int>(format->nChannels) == channels
                    && static_cast<int>(format->wBitsPerSample) == bits
                    && std::wstring(representation) == L"pcm";
                if (!same) emit(sample_rate, channels, bits, L"pcm", false, true);
            }
        }
    }
    out << L"]";
    CoTaskMemFree(format);
    return out.str();
}

std::wstring sources_json() {
    std::wostringstream out;
    out << L"{\"displays\":[";
    const auto monitors = display_infos();
    for (std::size_t index = 0; index < monitors.size(); ++index) {
        if (index) out << L",";
        const auto& rect = monitors[index].rcMonitor;
        out << L"{\"index\":" << index << L",\"name\":\"Display " << (index + 1)
            << L"\",\"left\":" << rect.left << L",\"top\":" << rect.top
            << L",\"width\":" << (rect.right - rect.left) << L",\"height\":" << (rect.bottom - rect.top)
            << L",\"primary\":" << ((monitors[index].dwFlags & MONITORINFOF_PRIMARY) ? L"true" : L"false") << L"}";
    }
    out << L"],\"windows\":[";
    struct WindowList { std::vector<std::wstring> titles; } windows;
    EnumWindows([](HWND handle, LPARAM value) -> BOOL {
        auto* windows = reinterpret_cast<WindowList*>(value);
        if (IsWindowVisible(handle) && !IsIconic(handle)) {
            const auto title = window_text(handle);
            if (!title.empty()) windows->titles.push_back(title);
        }
        return TRUE;
    }, reinterpret_cast<LPARAM>(&windows));
    for (std::size_t index = 0; index < windows.titles.size(); ++index) {
        if (index) out << L",";
        out << L"{\"title\":\"" << json_escape(windows.titles[index]) << L"\"}";
    }
    out << L"],\"cameras\":[";

    MFStartup(MF_VERSION);
    ComPtr<IMFAttributes> video_attributes;
    IMFActivate** video_devices = nullptr;
    UINT32 video_count = 0;
    if (SUCCEEDED(MFCreateAttributes(&video_attributes, 1)) &&
        SUCCEEDED(video_attributes->SetGUID(MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE, MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_GUID)) &&
        SUCCEEDED(MFEnumDeviceSources(video_attributes.Get(), &video_devices, &video_count))) {
        for (UINT32 index = 0; index < video_count; ++index) {
            if (index) out << L",";
            const auto name = allocated_string(video_devices[index], MF_DEVSOURCE_ATTRIBUTE_FRIENDLY_NAME);
            const auto link = allocated_string(video_devices[index], MF_DEVSOURCE_ATTRIBUTE_SOURCE_TYPE_VIDCAP_SYMBOLIC_LINK);
            ComPtr<IMFMediaSource> source;
            const bool available = SUCCEEDED(video_devices[index]->ActivateObject(IID_PPV_ARGS(&source)));
            out << L"{\"name\":\"" << json_escape(name) << L"\",\"device_id\":\"" << json_escape(link)
                << L"\",\"symbolic_link\":\"" << json_escape(link) << L"\",\"available\":"
                << (available ? L"true" : L"false") << L",\"capabilities\":"
                << (available ? camera_types(source.Get()) : L"[]") << L"}";
            if (source) source->Shutdown();
            video_devices[index]->Release();
        }
        CoTaskMemFree(video_devices);
    }
    out << L"],\"audio\":[";
    ComPtr<IMMDeviceEnumerator> enumerator;
    if (SUCCEEDED(CoCreateInstance(__uuidof(MMDeviceEnumerator), nullptr, CLSCTX_ALL, IID_PPV_ARGS(&enumerator)))) {
        ComPtr<IMMDeviceCollection> collection;
        if (SUCCEEDED(enumerator->EnumAudioEndpoints(eCapture, DEVICE_STATE_ACTIVE | DEVICE_STATE_DISABLED | DEVICE_STATE_UNPLUGGED, &collection))) {
            UINT count = 0;
            collection->GetCount(&count);
            std::wstring default_id;
            ComPtr<IMMDevice> default_device;
            if (SUCCEEDED(enumerator->GetDefaultAudioEndpoint(eCapture, eConsole, &default_device))) {
                wchar_t* id = nullptr; if (SUCCEEDED(default_device->GetId(&id)) && id) { default_id = id; CoTaskMemFree(id); }
            }
            for (UINT index = 0; index < count; ++index) {
                ComPtr<IMMDevice> device;
                if (FAILED(collection->Item(index, &device))) continue;
                wchar_t* raw_id = nullptr;
                std::wstring id;
                if (SUCCEEDED(device->GetId(&raw_id)) && raw_id) { id = raw_id; CoTaskMemFree(raw_id); }
                if (index) out << L",";
                DWORD state = 0; device->GetState(&state);
                out << L"{\"name\":\"" << json_escape(property_string(device.Get(), PKEY_Device_FriendlyName))
                    << L"\",\"device_id\":\"" << json_escape(id) << L"\",\"available\":"
                    << (state == DEVICE_STATE_ACTIVE ? L"true" : L"false")
                    << L",\"default\":" << (id == default_id ? L"true" : L"false")
                    << L",\"capabilities\":" << audio_formats(device.Get()) << L"}";
            }
        }
    }
    out << L"]}";
    MFShutdown();
    return out.str();
}

std::wstring encoders_json() {
    std::wostringstream out;
    out << L"[";
    bool first = true;
    MFStartup(MF_VERSION);
    IMFActivate** activates = nullptr;
    UINT32 count = 0;
    if (SUCCEEDED(MFTEnumEx(MFT_CATEGORY_VIDEO_ENCODER, MFT_ENUM_FLAG_ALL, nullptr, nullptr, &activates, &count))) {
        for (UINT32 index = 0; index < count; ++index) {
            const auto name = allocated_string(activates[index], MFT_FRIENDLY_NAME_Attribute);
            wchar_t* url = nullptr; UINT32 length = 0;
            const bool hardware = SUCCEEDED(activates[index]->GetAllocatedString(MFT_ENUM_HARDWARE_URL_Attribute, &url, &length)) && url && length > 0;
            if (url) CoTaskMemFree(url);
            if (!first) out << L",";
            first = false;
            out << L"{\"name\":\"" << json_escape(name) << L"\",\"kind\":\""
                << (hardware ? L"hardware" : L"software") << L"\",\"verified\":false}";
            activates[index]->Release();
        }
        CoTaskMemFree(activates);
    }
    out << L"]";
    MFShutdown();
    return out.str();
}

std::wstring source_path(const CaptureRequest& request) {
    if (!request.output_file.empty()) return request.output_file.wstring();
    return (request.output_dir / "screen.mp4").wstring();
}

struct RawFrame {
    std::vector<std::uint8_t> pixels;
    std::int64_t time_us{0};
    UINT32 width{0};
    UINT32 height{0};
};

}  // namespace

class NativeCaptureSession::Impl {
public:
    struct MouseEventRecord {
        std::int64_t qpc{0};
        LONG x{0};
        LONG y{0};
        DWORD message{0};
        DWORD mouse_data{0};
    };

    static inline std::atomic<Impl*> active_mouse{nullptr};

    CaptureRequest request;
    GraphicsCaptureItem item{nullptr};
    Direct3D11CaptureFramePool frame_pool{nullptr};
    GraphicsCaptureSession capture_session{nullptr};
    winrt::event_token frame_token{};
    IDirect3DDevice winrt_device{nullptr};
    ComPtr<ID3D11Device> d3d_device;
    ComPtr<ID3D11DeviceContext> context;
    ComPtr<ID3D11Texture2D> staging;
    ComPtr<IMFSinkWriter> writer;
    DWORD writer_stream{0};
    std::thread writer_thread;
    std::mutex queue_mutex;
    std::condition_variable queue_cv;
    std::deque<RawFrame> queue;
    std::mutex state_mutex;
    std::condition_variable ready_cv;
    bool writer_ready{false};
    bool writer_failed{false};
    bool stop_requested{false};
    bool paused{false};
    bool com_initialized{false};
    bool mf_initialized{false};
    std::string error;
    std::uint64_t dropped{0};
    std::uint64_t written{0};
    std::int64_t stop_duration_us{0};
    std::thread mouse_thread;
    DWORD mouse_thread_id{0};
    HHOOK mouse_hook{nullptr};
    std::mutex mouse_mutex;
    std::condition_variable mouse_ready_cv;
    bool mouse_ready{false};
    std::vector<MouseEventRecord> mouse_events;
    LARGE_INTEGER qpc_start{};
    LARGE_INTEGER qpc_frequency{};
    LARGE_INTEGER qpc_stop{};
    UINT32 width{0};
    UINT32 height{0};
    std::unique_ptr<NativeAuxCapture> auxiliary;

    static LRESULT CALLBACK mouse_proc(int code, WPARAM message, LPARAM data) {
        if (code == HC_ACTION) {
            if (auto* owner = active_mouse.load()) {
                const auto* hook = reinterpret_cast<const MSLLHOOKSTRUCT*>(data);
                LARGE_INTEGER now{};
                QueryPerformanceCounter(&now);
                std::lock_guard lock(owner->mouse_mutex);
                owner->mouse_events.push_back(MouseEventRecord{now.QuadPart, hook->pt.x, hook->pt.y,
                    static_cast<DWORD>(message), hook->mouseData});
            }
        }
        return CallNextHookEx(nullptr, code, message, data);
    }

    void start_mouse_hook() {
        {
            std::lock_guard lock(mouse_mutex);
            mouse_events.clear();
            mouse_ready = false;
        }
        mouse_thread = std::thread([this] {
            mouse_thread_id = GetCurrentThreadId();
            MSG bootstrap{};
            PeekMessageW(&bootstrap, nullptr, WM_USER, WM_USER, PM_NOREMOVE);
            active_mouse.store(this);
            mouse_hook = SetWindowsHookExW(WH_MOUSE_LL, &Impl::mouse_proc, GetModuleHandleW(nullptr), 0);
            {
                std::lock_guard lock(mouse_mutex);
                mouse_ready = true;
            }
            mouse_ready_cv.notify_one();
            if (mouse_hook) {
                MSG message{};
                while (GetMessageW(&message, nullptr, 0, 0) > 0) DispatchMessageW(&message);
                UnhookWindowsHookEx(mouse_hook);
                mouse_hook = nullptr;
            }
            active_mouse.store(nullptr);
        });
        std::unique_lock lock(mouse_mutex);
        mouse_ready_cv.wait_for(lock, std::chrono::seconds(1), [this] { return mouse_ready; });
    }

    void stop_mouse_hook() {
        if (mouse_thread.joinable()) {
            if (mouse_thread_id != 0) PostThreadMessageW(mouse_thread_id, WM_QUIT, 0, 0);
            mouse_thread.join();
        }
        QueryPerformanceCounter(&qpc_stop);
        const auto path = request.output_dir / "cursor_events.bin";
        std::vector<MouseEventRecord> copy;
        {
            std::lock_guard lock(mouse_mutex);
            copy = mouse_events;
        }
        std::ofstream stream(path, std::ios::binary | std::ios::trunc);
        if (!stream) return;
        const std::uint32_t version = 1;
        const std::uint32_t record_size = sizeof(MouseEventRecord);
        const std::uint64_t count = copy.size();
        stream.write("SCRCUR1", 7);
        stream.write(reinterpret_cast<const char*>(&version), sizeof(version));
        stream.write(reinterpret_cast<const char*>(&record_size), sizeof(record_size));
        stream.write(reinterpret_cast<const char*>(&count), sizeof(count));
        if (!copy.empty()) stream.write(reinterpret_cast<const char*>(copy.data()), static_cast<std::streamsize>(copy.size() * sizeof(MouseEventRecord)));
        std::ofstream metadata(request.output_dir / "cursor_events.meta.json", std::ios::binary | std::ios::trunc);
        if (metadata) {
            metadata << "{\n  \"format\": \"screenstudio-cursor-qpc\",\n  \"version\": 1,\n"
                     << "  \"clock\": \"QPC\",\n  \"qpc_start\": " << qpc_start.QuadPart
                     << ",\n  \"qpc_end\": " << qpc_stop.QuadPart
                     << ",\n  \"qpc_frequency\": " << qpc_frequency.QuadPart
                     << ",\n  \"cursor_events_file\": \"cursor_events.bin\"\n}\n";
        }
    }

    void on_frame(Direct3D11CaptureFramePool const& sender, winrt::Windows::Foundation::IInspectable const&) {
        try {
            {
                std::lock_guard lock(state_mutex);
                if (stop_requested || paused) return;
            }
            auto frame = sender.TryGetNextFrame();
            if (!frame) return;
            const auto size = frame.ContentSize();
            if (size.Width <= 0 || size.Height <= 0) return;
            if (width != static_cast<UINT32>(size.Width) || height != static_cast<UINT32>(size.Height)) {
                width = static_cast<UINT32>(size.Width) & ~1u;
                height = static_cast<UINT32>(size.Height) & ~1u;
                if (width == 0 || height == 0) return;
                frame_pool.Recreate(winrt_device, DirectXPixelFormat::B8G8R8A8UIntNormalized, 3, SizeInt32{static_cast<int>(width), static_cast<int>(height)});
                std::lock_guard lock(state_mutex);
                error = "Capture source dimensions changed during recording; restart the session to keep a stable encoder format.";
                return;
            }
            auto access = frame.Surface().as<::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess>();
            ComPtr<ID3D11Texture2D> source;
            if (FAILED(access->GetInterface(IID_PPV_ARGS(&source)))) return;
            if (!staging) {
                D3D11_TEXTURE2D_DESC desc{};
                source->GetDesc(&desc);
                desc.Usage = D3D11_USAGE_STAGING;
                desc.BindFlags = 0;
                desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                desc.MiscFlags = 0;
                if (FAILED(d3d_device->CreateTexture2D(&desc, nullptr, &staging))) return;
            }
            context->CopyResource(staging.Get(), source.Get());
            D3D11_MAPPED_SUBRESOURCE mapped{};
            if (FAILED(context->Map(staging.Get(), 0, D3D11_MAP_READ, 0, &mapped))) return;
            RawFrame raw;
            raw.width = width;
            raw.height = height;
            raw.pixels.resize(static_cast<std::size_t>(width) * height * 4);
            for (UINT32 row = 0; row < height; ++row) {
                std::memcpy(raw.pixels.data() + static_cast<std::size_t>(row) * width * 4,
                    static_cast<const std::uint8_t*>(mapped.pData) + static_cast<std::size_t>(row) * mapped.RowPitch,
                    static_cast<std::size_t>(width) * 4);
            }
            context->Unmap(staging.Get(), 0);
            LARGE_INTEGER now{};
            QueryPerformanceCounter(&now);
            raw.time_us = static_cast<std::int64_t>((now.QuadPart - qpc_start.QuadPart) * 1'000'000LL / std::max<LONGLONG>(1, qpc_frequency.QuadPart));
            {
                std::lock_guard lock(queue_mutex);
                if (queue.size() >= 4) {
                    queue.pop_front();
                    ++dropped;
                }
                queue.push_back(std::move(raw));
            }
            queue_cv.notify_one();
        } catch (const winrt::hresult_error& exc) {
            std::lock_guard lock(state_mutex);
            error = "WGC frame callback failed: " + hresult_text(exc.code());
        } catch (...) {
            std::lock_guard lock(state_mutex);
            error = "WGC frame callback failed.";
        }
    }

    bool make_encoder() {
        const auto output = source_path(request);
        std::filesystem::create_directories(std::filesystem::path(output).parent_path());
        ComPtr<IMFAttributes> attributes;
        if (FAILED(MFCreateAttributes(&attributes, 2))) return fail("MFCreateAttributes failed");
        attributes->SetUINT32(MF_READWRITE_ENABLE_HARDWARE_TRANSFORMS, request.encoder_name.find("software") == std::string::npos ? TRUE : FALSE);
        attributes->SetUINT32(MF_SINK_WRITER_DISABLE_THROTTLING, TRUE);
        HRESULT hr = MFCreateSinkWriterFromURL(output.c_str(), nullptr, attributes.Get(), &writer);
        if (FAILED(hr)) return fail("MFCreateSinkWriterFromURL failed: " + hresult_text(hr));

        ComPtr<IMFMediaType> output_type;
        if (FAILED(MFCreateMediaType(&output_type))) return fail("MFCreateMediaType output failed");
        output_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        output_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_H264);
        MFSetAttributeSize(output_type.Get(), MF_MT_FRAME_SIZE, width, height);
        MFSetAttributeRatio(output_type.Get(), MF_MT_FRAME_RATE, std::max(1, request.fps), 1);
        MFSetAttributeRatio(output_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        output_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        output_type->SetUINT32(MF_MT_MPEG2_PROFILE, eAVEncH264VProfile_High);
        const std::uint64_t pixels_per_second = static_cast<std::uint64_t>(width) * height * std::max(1, request.fps);
        const std::uint64_t bitrate = request.quality_mode == "maximum" || request.quality_mode == "lossless_friendly"
            ? std::clamp<std::uint64_t>(pixels_per_second / 2, 40'000'000, 160'000'000)
            : std::clamp<std::uint64_t>(pixels_per_second / 4, 20'000'000, 100'000'000);
        output_type->SetUINT32(MF_MT_AVG_BITRATE, static_cast<UINT32>(std::min<std::uint64_t>(bitrate, std::numeric_limits<UINT32>::max())));
        hr = writer->AddStream(output_type.Get(), &writer_stream);
        if (FAILED(hr)) return fail("Media Foundation H.264 output is unavailable: " + hresult_text(hr));

        ComPtr<IMFMediaType> input_type;
        if (FAILED(MFCreateMediaType(&input_type))) return fail("MFCreateMediaType input failed");
        input_type->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
        input_type->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
        MFSetAttributeSize(input_type.Get(), MF_MT_FRAME_SIZE, width, height);
        MFSetAttributeRatio(input_type.Get(), MF_MT_FRAME_RATE, std::max(1, request.fps), 1);
        MFSetAttributeRatio(input_type.Get(), MF_MT_PIXEL_ASPECT_RATIO, 1, 1);
        input_type->SetUINT32(MF_MT_INTERLACE_MODE, MFVideoInterlace_Progressive);
        input_type->SetUINT32(MF_MT_DEFAULT_STRIDE, width * 4);
        hr = writer->SetInputMediaType(writer_stream, input_type.Get(), nullptr);
        if (FAILED(hr)) return fail("Media Foundation RGB32 input negotiation failed: " + hresult_text(hr));
        hr = writer->BeginWriting();
        if (FAILED(hr)) return fail("Media Foundation encoder could not begin: " + hresult_text(hr));
        return true;
    }

    bool write_frame(const RawFrame& raw) {
        ComPtr<IMFMediaBuffer> buffer;
        const DWORD bytes = static_cast<DWORD>(raw.pixels.size());
        HRESULT hr = MFCreateMemoryBuffer(bytes, &buffer);
        if (FAILED(hr)) return fail("MFCreateMemoryBuffer failed: " + hresult_text(hr));
        BYTE* destination = nullptr; DWORD max_length = 0; DWORD current_length = 0;
        hr = buffer->Lock(&destination, &max_length, &current_length);
        if (FAILED(hr)) return fail("Media buffer lock failed: " + hresult_text(hr));
        std::memcpy(destination, raw.pixels.data(), raw.pixels.size());
        buffer->Unlock();
        buffer->SetCurrentLength(bytes);
        ComPtr<IMFSample> sample;
        if (FAILED(MFCreateSample(&sample))) return fail("MFCreateSample failed");
        sample->AddBuffer(buffer.Get());
        const LONGLONG sample_time = static_cast<LONGLONG>(raw.time_us) * 10;
        const LONGLONG duration = 10'000'000LL / std::max(1, request.fps);
        sample->SetSampleTime(sample_time);
        sample->SetSampleDuration(duration);
        hr = writer->WriteSample(writer_stream, sample.Get());
        if (FAILED(hr)) return fail("Media Foundation WriteSample failed: " + hresult_text(hr));
        ++written;
        return true;
    }

    bool fail(std::string message) {
        std::lock_guard lock(state_mutex);
        error = std::move(message);
        writer_failed = true;
        return false;
    }

    void writer_loop() {
        CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        const bool ready = make_encoder();
        {
            std::lock_guard lock(state_mutex);
            writer_ready = true;
            if (!ready) writer_failed = true;
        }
        ready_cv.notify_all();
        if (ready) {
            RawFrame latest;
            bool have_latest = false;
            std::int64_t next_time_us = 0;
            const std::int64_t frame_period_us = std::max<std::int64_t>(1, 1'000'000LL / std::max(1, request.fps));
            for (;;) {
                {
                    std::unique_lock lock(queue_mutex);
                    queue_cv.wait_for(lock, std::chrono::milliseconds(5), [this] {
                        std::lock_guard state_lock(state_mutex);
                        return stop_requested || !queue.empty();
                    });
                    while (!queue.empty()) {
                        latest = std::move(queue.front());
                        queue.pop_front();
                        have_latest = true;
                    }
                }
                bool finishing = false;
                std::int64_t target_time_us = -1;
                {
                    std::lock_guard lock(state_mutex);
                    finishing = stop_requested;
                    if (finishing) target_time_us = stop_duration_us;
                }
                if (!finishing && have_latest) target_time_us = latest.time_us;
                while (have_latest && next_time_us <= target_time_us) {
                    RawFrame output = latest;
                    output.time_us = next_time_us;
                    if (!write_frame(output)) break;
                    next_time_us += frame_period_us;
                }
                if (writer_failed) break;
                if (finishing) break;
            }
            if (writer && !writer_failed) writer->Finalize();
        }
        writer.Reset();
        CoUninitialize();
    }
};

NativeCaptureSession::NativeCaptureSession() : impl_(std::make_unique<Impl>()) {}
NativeCaptureSession::~NativeCaptureSession() { std::string ignored; stop(ignored); }

bool NativeCaptureSession::start(const CaptureRequest& request, std::string& error) {
    if (!impl_) impl_ = std::make_unique<Impl>();
    if (impl_->writer_thread.joinable() || impl_->capture_session || impl_->mf_initialized || impl_->com_initialized) {
        std::string ignored;
        stop(ignored);
    }
    {
        std::lock_guard lock(impl_->state_mutex);
        impl_->queue.clear();
        impl_->writer_ready = false;
        impl_->writer_failed = false;
        impl_->stop_requested = false;
        impl_->paused = false;
        impl_->error.clear();
        impl_->dropped = 0;
        impl_->written = 0;
        impl_->stop_duration_us = 0;
    }
    impl_->request = request;
    if (impl_->request.output_file.empty()) impl_->request.output_file = impl_->request.output_dir / "screen.mp4";
    std::filesystem::create_directories(impl_->request.output_file.parent_path());
    const HRESULT com_hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    if (FAILED(com_hr) && com_hr != RPC_E_CHANGED_MODE) { error = "COM initialization failed: " + hresult_text(com_hr); return false; }
    impl_->com_initialized = SUCCEEDED(com_hr);
    const HRESULT mf_hr = MFStartup(MF_VERSION);
    if (FAILED(mf_hr)) { error = "Media Foundation initialization failed: " + hresult_text(mf_hr); return false; }
    impl_->mf_initialized = true;
    QueryPerformanceCounter(&impl_->qpc_start);
    impl_->auxiliary = std::make_unique<NativeAuxCapture>();
    if (!impl_->auxiliary->start(impl_->request, error)) return false;
    D3D_FEATURE_LEVEL feature_level{};
    const HRESULT d3d_hr = D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
        nullptr, 0, D3D11_SDK_VERSION, &impl_->d3d_device, &feature_level, &impl_->context);
    if (FAILED(d3d_hr)) { error = "D3D11 device creation failed: " + hresult_text(d3d_hr); return false; }
    ComPtr<IDXGIDevice> dxgi_device;
    if (FAILED(impl_->d3d_device.As(&dxgi_device))) { error = "DXGI device query failed."; return false; }
    winrt::com_ptr<IInspectable> inspectable;
    if (FAILED(CreateDirect3D11DeviceFromDXGIDevice(dxgi_device.Get(), inspectable.put()))) { error = "Windows Direct3D interop device creation failed."; return false; }
    impl_->winrt_device = inspectable.as<IDirect3DDevice>();

    HMONITOR monitor = monitor_for_index(impl_->request.monitor_index);
    HRESULT item_hr = E_FAIL;
    auto interop = winrt::get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
    if (impl_->request.source_kind == "window") {
        HWND window = find_visible_window(wide(impl_->request.window_title));
        if (!window) { error = "The selected window is no longer visible."; return false; }
        item_hr = interop->CreateForWindow(window, winrt::guid_of<GraphicsCaptureItem>(), winrt::put_abi(impl_->item));
    } else {
        if (!monitor) { error = "The selected display is unavailable."; return false; }
        item_hr = interop->CreateForMonitor(monitor, winrt::guid_of<GraphicsCaptureItem>(), winrt::put_abi(impl_->item));
    }
    if (FAILED(item_hr) || !impl_->item) { error = "Windows Graphics Capture source creation failed: " + hresult_text(item_hr); return false; }
    const auto size = impl_->item.Size();
    impl_->width = static_cast<UINT32>(size.Width) & ~1u;
    impl_->height = static_cast<UINT32>(size.Height) & ~1u;
    if (impl_->width == 0 || impl_->height == 0) { error = "The capture source has no drawable pixels."; return false; }
    QueryPerformanceFrequency(&impl_->qpc_frequency);
    impl_->start_mouse_hook();
    impl_->writer_thread = std::thread([state = impl_.get()] { state->writer_loop(); });
    {
        std::unique_lock lock(impl_->state_mutex);
        impl_->ready_cv.wait(lock, [state = impl_.get()] { return state->writer_ready; });
        if (impl_->writer_failed) { error = impl_->error; impl_->stop_requested = true; impl_->queue_cv.notify_all(); impl_->writer_thread.join(); return false; }
    }
    impl_->frame_pool = Direct3D11CaptureFramePool::CreateFreeThreaded(impl_->winrt_device, DirectXPixelFormat::B8G8R8A8UIntNormalized, 3, SizeInt32{static_cast<int>(impl_->width), static_cast<int>(impl_->height)});
    impl_->frame_token = impl_->frame_pool.FrameArrived({impl_.get(), &Impl::on_frame});
    impl_->capture_session = impl_->frame_pool.CreateCaptureSession(impl_->item);
    try { impl_->capture_session.IsCursorCaptureEnabled(false); } catch (...) { /* older Windows builds may not expose the property */ }
    impl_->capture_session.StartCapture();
    return true;
}

bool NativeCaptureSession::pause() {
    if (!impl_) return false;
    std::lock_guard lock(impl_->state_mutex);
    impl_->paused = true;
    return true;
}

bool NativeCaptureSession::resume() {
    if (!impl_) return false;
    std::lock_guard lock(impl_->state_mutex);
    impl_->paused = false;
    return true;
}

bool NativeCaptureSession::stop(std::string& error, std::int64_t requested_duration_us) {
    if (!impl_ || (!impl_->writer_thread.joinable() && !impl_->capture_session && !impl_->mf_initialized && !impl_->com_initialized)) return true;
    try {
        if (impl_->capture_session) impl_->capture_session.Close();
        if (impl_->frame_pool) {
            impl_->frame_pool.FrameArrived(impl_->frame_token);
            impl_->frame_pool.Close();
        }
    } catch (...) {
        // Continue finalization; the writer still needs to close its container.
    }
    impl_->stop_mouse_hook();
    LARGE_INTEGER stopped{};
    QueryPerformanceCounter(&stopped);
    {
        std::lock_guard lock(impl_->state_mutex);
        const std::int64_t measured_duration_us = impl_->qpc_frequency.QuadPart > 0
            ? static_cast<std::int64_t>((stopped.QuadPart - impl_->qpc_start.QuadPart) * 1'000'000LL / impl_->qpc_frequency.QuadPart)
            : 0;
        impl_->stop_duration_us = requested_duration_us > 0 ? requested_duration_us : measured_duration_us;
        impl_->stop_requested = true;
    }
    impl_->queue_cv.notify_all();
    if (impl_->writer_thread.joinable()) impl_->writer_thread.join();
    std::string auxiliary_error;
    // Screen capture is the primary stream. Camera and WASAPI workers are
    // optional sidecars, so a device disappearing during shutdown must not
    // discard an otherwise valid screen recording. Preserve the detail for
    // the UI instead of turning it into a generic finalization failure.
    if (impl_->auxiliary && !impl_->auxiliary->stop(auxiliary_error) && !auxiliary_error.empty()) {
        std::ofstream warning(impl_->request.output_dir / "capture.warnings.log", std::ios::binary | std::ios::trunc);
        if (warning) warning << "Optional capture stream warning: " << auxiliary_error << "\n";
    }
    impl_->auxiliary.reset();
    impl_->capture_session = nullptr;
    impl_->frame_pool = nullptr;
    impl_->item = nullptr;
    const bool failed = impl_->writer_failed || !impl_->error.empty() || !error.empty();
    if (failed) error = impl_->error.empty() ? "Native Media Foundation capture failed." : impl_->error;
    if (impl_->com_initialized) { CoUninitialize(); impl_->com_initialized = false; }
    if (impl_->mf_initialized) { MFShutdown(); impl_->mf_initialized = false; }
    return !failed;
}

std::uint64_t NativeCaptureSession::dropped_frames() const { return impl_ ? impl_->dropped : 0; }
std::uint64_t NativeCaptureSession::written_frames() const { return impl_ ? impl_->written : 0; }
std::string NativeCaptureSession::output_path() const { return impl_ ? utf8(source_path(impl_->request)) : std::string{}; }

std::string enumerate_native_sources_json() {
    const HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const std::string result = utf8(sources_json());
    if (SUCCEEDED(hr)) CoUninitialize();
    return result;
}

std::string enumerate_native_encoders_json() {
    const HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const std::string result = utf8(encoders_json());
    if (SUCCEEDED(hr)) CoUninitialize();
    return result;
}

}  // namespace studio_native

#else

namespace studio_native {

class NativeCaptureSession::Impl {};
NativeCaptureSession::NativeCaptureSession() : impl_(std::make_unique<Impl>()) {}
NativeCaptureSession::~NativeCaptureSession() = default;
bool NativeCaptureSession::start(const CaptureRequest&, std::string& error) { error = "Native Windows capture is only available on Windows."; return false; }
bool NativeCaptureSession::pause() { return false; }
bool NativeCaptureSession::resume() { return false; }
bool NativeCaptureSession::stop(std::string&, std::int64_t) { return false; }
std::uint64_t NativeCaptureSession::dropped_frames() const { return 0; }
std::uint64_t NativeCaptureSession::written_frames() const { return 0; }
std::string NativeCaptureSession::output_path() const { return {}; }
std::string enumerate_native_sources_json() { return R"({"displays":[],"windows":[],"cameras":[],"audio":[]})"; }
std::string enumerate_native_encoders_json() { return "[]"; }

}  // namespace studio_native

#endif
