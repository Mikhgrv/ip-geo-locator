#!/usr/bin/env python3
"""CLI launcher: add ``src/`` to ``sys.path`` and run the command line interface."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from ip_geo_locator.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
