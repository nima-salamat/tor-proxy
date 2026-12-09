"""TorProxy source-checkout and PyInstaller entry point.

The application lifecycle lives in :mod:`torproxy.application`; this file only
makes the src-layout importable before delegating to that composition root.
"""
from __future__ import annotations

import sys
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parent / "src"
if SRC_ROOT.is_dir() and str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from torproxy.application import main


if __name__ == "__main__":
    raise SystemExit(main())
