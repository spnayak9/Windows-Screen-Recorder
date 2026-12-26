#pragma once

#include "studio_native/core.hpp"
#include "studio_native/native_aux.hpp"

namespace studio_native {

class NativeCaptureSession {
public:
    NativeCaptureSession();
    ~NativeCaptureSession();

    NativeCaptureSession(const NativeCaptureSession&) = delete;
    NativeCaptureSession& operator=(const NativeCaptureSession&) = delete;

    bool start(const CaptureRequest& request, std::string& error);
    bool pause();
    bool resume();
    bool stop(std::string& error, std::int64_t requested_duration_us = 0);
    std::uint64_t dropped_frames() const;
    std::uint64_t written_frames() const;
    std::string output_path() const;

private:
    class Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace studio_native
