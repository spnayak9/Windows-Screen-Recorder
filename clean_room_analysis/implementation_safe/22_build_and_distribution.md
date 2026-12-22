# Windows Build and Distribution

## Toolchain

MSVC, Windows SDK, CMake, Ninja, Python 3.11+, a pinned virtual environment, pybind11, and a reproducible dependency lock. Use CMake presets for Debug, RelWithDebInfo, and Release.

## Packaging

Build a wheel or embedded Python runtime containing `capture_engine.pyd`, the PySide6 application, approved FFmpeg/runtime binaries, model manager, licenses, and a version manifest. Produce an x64 installer with an explicit minimum Windows version and VC runtime policy.

## Release gates

- Clean checkout builds offline from the declared cache.
- Native and Python tests pass.
- No unapproved DLL, codec, model, font, or icon enters the artifact.
- Dependency SBOM and notices match the artifact.
- Binaries are code-signed and signature-verified.
- Installer upgrade/uninstall and rollback are tested.
- Windows 10/11 capture, audio, export, and recovery smoke tests pass.
