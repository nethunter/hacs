"""Load vendored Studio Lighter library before external packages."""

from __future__ import annotations

import sys
from pathlib import Path


def install() -> None:
    vendor_path = Path(__file__).resolve().parent / "vendor"
    vendor = str(vendor_path)
    if vendor not in sys.path:
        sys.path.insert(0, vendor)
