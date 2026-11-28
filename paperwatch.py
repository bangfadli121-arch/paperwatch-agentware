"""Launcher shim so `python -m paperwatch ...` works from the project root.

The real package lives in src/paperwatch/ (src layout). This file only
puts src/ on sys.path and hands off to the real CLI entry point.
No logic lives here.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_ROOT, "src"))

from paperwatch.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
