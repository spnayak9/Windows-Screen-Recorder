$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
$pythonPath = if ($pythonCommand) { $pythonCommand.Source } else { $null }
if (-not $pythonPath) {
    $candidate = 'C:\Users\Shakti prasad Nayak\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $candidate) { $pythonPath = $candidate }
}
if (-not $pythonPath) { throw "Python 3.11+ was not found." }
& $pythonPath (Join-Path $root 'scripts/check.py')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$cmake = Get-Command cmake -ErrorAction SilentlyContinue
if ($cmake) {
    & $cmake.Source --preset debug
    & $cmake.Source --build --preset debug
    ctest --test-dir (Join-Path $root 'build/native-debug') --output-on-failure
} else {
    Write-Host "CMake not found; skipped native compilation."
}
