#include "studio_native/core.hpp"

#include <cassert>
#include <filesystem>

int main() {
    const auto directory = std::filesystem::temp_directory_path() / "screen-studio-native-test";
    std::filesystem::remove_all(directory);
    studio_native::CaptureEngine engine;
    studio_native::CaptureRequest request;
    request.output_dir = directory;
    assert(engine.start(request));
    assert(engine.add_cursor_event({100, -1.0, 2.0, "click", 1}));
    assert(engine.pause());
    assert(engine.resume());
    assert(engine.stop(1000));
    assert(engine.state() == studio_native::SessionState::Completed);
    assert(std::filesystem::exists(directory / "capture.manifest.json"));
    assert(std::filesystem::exists(directory / "cursor.telemetry.json"));
    std::filesystem::remove_all(directory);
    return 0;
}
