from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    print("Python checks passed.")
    try:
        cmake = subprocess.run(["cmake", "--version"], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        print("CMake not available; native build was not run.")
        return 0
    if cmake.returncode != 0:
        print("CMake not available; native build was not run.")
        return 0
    print(cmake.stdout.splitlines()[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
