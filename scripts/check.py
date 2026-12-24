from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    print("Python checks passed.")
    candidates = [shutil.which("cmake"), str(ROOT / ".venv" / "Scripts" / "cmake.exe")]
    cmake_path = next((candidate for candidate in candidates if candidate and Path(candidate).exists()), None)
    if not cmake_path:
        print("CMake not available; native build was not run.")
        return 0
    cmake = subprocess.run([cmake_path, "--version"], cwd=ROOT, capture_output=True, text=True)
    if cmake.returncode != 0:
        print("CMake not available; native build was not run.")
        return 0
    print(cmake.stdout.splitlines()[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
