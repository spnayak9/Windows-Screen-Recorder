$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
cmake --preset release
cmake --build --preset release
ctest --test-dir (Join-Path $root 'build/native-release') --output-on-failure
