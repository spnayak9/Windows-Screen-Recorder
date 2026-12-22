# Preliminary Dependency and License Audit

This is not legal advice or a final clearance. Confirm exact versions, build flags, transitive dependencies, model terms, codec patents, and redistribution obligations before shipping.

| Component | Proposed role | Preliminary license/risk | Release gate |
|---|---|---|---|
| Python 3.11+ | UI/orchestration runtime | PSF; verify embedded distribution obligations | Include notices and runtime policy |
| PySide6/Qt 6 | UI | Community wheels are LGPLv3/GPLv3; Qt commercial option exists | Choose commercial Qt or document LGPL compliance with counsel |
| pybind11 | Binding | BSD-3-Clause | Include notice |
| CMake | Build | BSD-3-Clause | Build-tool notice if redistributed |
| C++/WinRT | Windows projections | MIT-style upstream components; audit SDK distribution | Include notices as required |
| FFmpeg executable | Export/decode | LGPL/GPL depends on configuration; `--enable-gpl` and nonfree components change obligations | Pin build, flags, source offer/notice plan, and counsel review |
| libx264/libvpx/etc. | Codec libraries | Individual licenses and patent exposure | Audit each codec; do not assume FFmpeg clearance |
| faster-whisper | Optional ASR wrapper | Verify exact repository and transitive licenses | Optional feature license manifest |
| CTranslate2 | ASR runtime | MIT observed upstream | Include notice and audit packaged binaries |
| Model weights/tokenizers | ASR data | Model-specific terms; may be non-commercial or attribution-bound | Ship only reviewed models |
| NumPy/SciPy optional | Math/audio utilities | Permissive but transitive BLAS/runtime audit required | SBOM and notices |
| Installer/signing tools | Packaging | Tool license separate from application runtime | Review redistributables |
| Fonts/icons/cursor assets | Product assets | Individual copyright/brand terms | Use original or separately licensed assets |

Official references consulted: [Qt for Python licensing](https://doc.qt.io/qtforpython-6/commercial/index.html), [Qt licensing](https://doc.qt.io/qt-6/licensing.html), [FFmpeg legal considerations](https://ffmpeg.org/legal.html), [pybind11 license metadata](https://github.com/pybind/pybind11/blob/master/pyproject.toml), [CMake licensing](https://cmake.org/licensing/), and [CTranslate2 license](https://github.com/OpenNMT/CTranslate2/blob/master/LICENSE).

The AGPL-3.0 Recordly codebase, assets, schemas, and distinctive UI resources are not dependencies of the new product and must not be included in its SBOM.
