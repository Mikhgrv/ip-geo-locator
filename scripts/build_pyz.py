#!/usr/bin/env python3
"""Build ``dist/ip_geo_locator.pyz`` (a zipapp) from ``src/ip_geo_locator``."""

from __future__ import annotations

import shutil
import sys
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = '''"""zipapp entry point."""
import sys
from ip_geo_locator.cli import main
sys.exit(main())
'''


def build(output: Path) -> Path:
    """Copy the package into a temporary folder and pack it with zipapp."""
    with tempfile.TemporaryDirectory() as tmp:
        staging = Path(tmp) / "app"
        shutil.copytree(ROOT / "src" / "ip_geo_locator", staging / "ip_geo_locator",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "gui.py"))
        (staging / "__main__.py").write_text(MAIN, encoding="utf-8")
        output.parent.mkdir(parents=True, exist_ok=True)
        zipapp.create_archive(staging, target=output, interpreter="/usr/bin/env python3",
                              compressed=True)
    return output


def main() -> int:
    """Build into dist/ (or the path given as the first argument)."""
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist" / "ip_geo_locator.pyz"
    print(f"Збираю {build(target)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
