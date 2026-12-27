from __future__ import annotations

import sys
from pathlib import Path


# Support both documented module launches and the direct Windows command
# ``python screen_studio\main.py``.  The latter has no package context, so a
# relative import would otherwise fail before the Qt window can be created.
if __package__ in {None, ""}:  # pragma: no cover - exercised by CLI smoke test
    package_root = str(Path(__file__).resolve().parent.parent)
    if package_root not in sys.path:
        sys.path.insert(0, package_root)
    from screen_studio.app import main
else:
    from .app import main


if __name__ == "__main__":
    raise SystemExit(main())
