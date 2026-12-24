$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$pythonPath = if (Test-Path -LiteralPath $venvPython) { $venvPython } elseif ($pythonCommand) { $pythonCommand.Source } else { $null }
if (-not $pythonPath) {
    $candidate = 'C:\Users\Shakti prasad Nayak\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $candidate) { $pythonPath = $candidate }
}
if (-not $pythonPath) { throw "Python 3.11+ was not found." }
& $pythonPath (Join-Path $root 'scripts/check.py')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$cmakePath = Join-Path $root '.venv\Scripts\cmake.exe'
$cmakeCommand = Get-Command cmake -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $cmakePath) -and $cmakeCommand) { $cmakePath = $cmakeCommand.Source }
$ctestPath = Join-Path $root '.venv\Scripts\ctest.exe'
$devCandidates = @(
    'C:\Program Files (x86)\Microsoft Visual Studio\18\BuildTools\Common7\Tools\VsDevCmd.bat',
    'C:\Program Files\Microsoft Visual Studio\2022\BuildTools\Common7\Tools\VsDevCmd.bat'
)
$devCmd = $devCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
$compiler = Get-Command cl,clang-cl,clang++,g++ -ErrorAction SilentlyContinue | Select-Object -First 1
if ((Test-Path -LiteralPath $cmakePath) -and $devCmd) {
    $command = 'call "' + $devCmd + '" -arch=x64 && cd /d "' + $root + '" && "' + $cmakePath + '" --preset debug && "' + $cmakePath + '" --build --preset debug && "' + $ctestPath + '" --test-dir "' + (Join-Path $root 'build/native-debug') + '" --output-on-failure'
    cmd.exe /d /s /c $command
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif ((Test-Path -LiteralPath $cmakePath) -and $compiler) {
    & $cmakePath --preset debug
    & $cmakePath --build --preset debug
    & $ctestPath --test-dir (Join-Path $root 'build/native-debug') --output-on-failure
} elseif (Test-Path -LiteralPath $cmakePath) {
    Write-Host "CMake is available but no Visual Studio developer environment or C++ compiler was found; native compilation was skipped."
} else {
    Write-Host "CMake not found; skipped native compilation."
}
