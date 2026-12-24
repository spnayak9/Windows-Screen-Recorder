$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$cmakePath = Join-Path $root '.venv\Scripts\cmake.exe'
if (-not (Test-Path -LiteralPath $cmakePath)) { $cmakePath = (Get-Command cmake -ErrorAction Stop).Source }
$ctestPath = Join-Path $root '.venv\Scripts\ctest.exe'
if (-not (Test-Path -LiteralPath $ctestPath)) { $ctestPath = (Get-Command ctest -ErrorAction Stop).Source }
$devCandidates = @(
    'C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\Common7\Tools\VsDevCmd.bat',
    'C:\Program Files\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat'
)
$devCmd = $devCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($devCmd) {
    $command = 'call "' + $devCmd + '" -arch=x64 && cd /d "' + $root + '" && "' + $cmakePath + '" --preset release && "' + $cmakePath + '" --build --preset release && "' + $ctestPath + '" --test-dir "' + (Join-Path $root 'build/native-release') + '" --output-on-failure'
    cmd.exe /d /s /c $command
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    & $cmakePath --preset release
    & $cmakePath --build --preset release
    & $ctestPath --test-dir (Join-Path $root 'build/native-release') --output-on-failure
}
