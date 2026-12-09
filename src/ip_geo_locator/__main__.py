"""Entry point for ``python -m ip_geo_locator``."""

from __future__ import annotations

import sys

from ip_geo_locator.cli import main

if __name__ == "__main__":
    sys.exit(main())
