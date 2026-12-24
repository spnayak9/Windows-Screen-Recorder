$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$cmakePath = Join-Path $root '.venv\Scripts\cmake.exe'
if (-not (Test-Path -LiteralPath $cmakePath)) { $cmakePath = (Get-Command cmake -ErrorAction Stop).Source }
& $cmakePath --preset release
& $cmakePath --build --preset release
$ctestPath = Join-Path $root '.venv\Scripts\ctest.exe'
if (-not (Test-Path -LiteralPath $ctestPath)) { $ctestPath = (Get-Command ctest -ErrorAction Stop).Source }
& $ctestPath --test-dir (Join-Path $root 'build/native-release') --output-on-failure
