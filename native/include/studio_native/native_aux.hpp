#pragma once

#include "studio_native/core.hpp"

#include <memory>
#include <string>

namespace studio_native {

class NativeAuxCapture {
public:
    NativeAuxCapture();
    ~NativeAuxCapture();

    NativeAuxCapture(const NativeAuxCapture&) = delete;
    NativeAuxCapture& operator=(const NativeAuxCapture&) = delete;

    bool start(const CaptureRequest& request, std::string& error);
    bool stop(std::string& error);

private:
    class Impl;
    std::unique_ptr<Impl> impl_;
};

}  // namespace studio_native
