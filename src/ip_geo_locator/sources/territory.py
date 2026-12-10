"""Operator territories (manually filled from the NKEK register): ``asn;oblast_codes``."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Optional, Set

from ip_geo_locator.config import ConfigError

#: Multiplier for a candidate outside the territory: the operator does not work there
#: (territory file) or it is physically too far (traceroute), so it is ruled out.
OUTSIDE_FACTOR = 0.0
#: When no source names an allowed oblast, up to this many allowed oblasts are shown
#: as equal candidates instead of "other".
MAX_SPREAD = 5


class Territory:
    """Mapping ASN -> set of allowed oblast codes; used as a constraint, not a vote."""

    def __init__(self, mapping: Optional[Dict[int, Set[str]]] = None) -> None:
        self.mapping: Dict[int, Set[str]] = mapping or {}

    @classmethod
    def load(cls, path: Optional[Path]) -> "Territory":
        """Read the CSV; an empty path gives an empty (no-op) territory."""
        if path is None:
            return cls()
        mapping: Dict[int, Set[str]] = {}
        with Path(path).open(encoding="utf-8-sig", newline="") as fh:
            for line_no, row in enumerate(csv.reader(fh, delimiter=";"), start=1):
                if not row or not row[0].strip() or row[0].strip().startswith("#"):
                    continue
                asn_raw = row[0].strip().upper().replace("AS", "")
                if not asn_raw.isdigit():
                    if line_no == 1:
                        continue  # header
                    raise ConfigError(f"{path}: рядок {line_no}: «{row[0]}» не є номером ASN")
                codes = set()
                for code in (row[1] if len(row) > 1 else "").split(","):
                    code = code.strip().upper()
                    if code:
                        codes.add(code if code.startswith("UA-") else "UA-" + code)
                if codes:
                    mapping.setdefault(int(asn_raw), set()).update(codes)
        return cls(mapping)

    def allowed(self, asn: Optional[int]) -> Optional[Set[str]]:
        """Allowed oblast codes for ``asn`` or None when there is no constraint."""
        if asn is None:
            return None
        return self.mapping.get(int(asn))
