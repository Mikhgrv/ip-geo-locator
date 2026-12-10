"""Optional offline source: IP2Location LITE CSV database (DB3 or a larger edition).

The file is not shipped. Download ``IP2LOCATION-LITE-DB3.CSV`` (IPv4) or
``IP2LOCATION-LITE-DB3.IPV6.CSV`` (IPv4 + IPv6) from lite.ip2location.com and set
``[ip2location] file`` in config.ini. Lines are sorted by ``ip_from``; the file is
searched with a binary search on byte offsets, so it is never loaded into memory.
"""

from __future__ import annotations

import csv
import ipaddress
from pathlib import Path
from typing import BinaryIO, List, Optional, Tuple

from ip_geo_locator.models import IP2LOCATION, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

_V4_MAPPED = 0xFFFF << 32
_SCAN_LIMIT = 4096


def _parse(line: bytes) -> Optional[List[str]]:
    try:
        row = next(csv.reader([line.decode("utf-8", errors="replace")]))
    except (StopIteration, csv.Error):
        return None
    if len(row) < 3 or not row[0].isdigit() or not row[1].isdigit():
        return None
    return row


class RangeCsv:
    """Binary search over a CSV file whose lines are ``"from","to",...`` sorted by ``from``."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.size = self.path.stat().st_size
        self.ipv6_file = self._max_value() > 2 ** 32

    def _open(self) -> BinaryIO:
        return self.path.open("rb")

    def _max_value(self) -> int:
        with self._open() as fh:
            fh.seek(max(0, self.size - 4096))
            lines = fh.read().splitlines()
        for line in reversed(lines):
            row = _parse(line)
            if row:
                return int(row[1])
        return 0

    @staticmethod
    def _line_after(fh: BinaryIO, pos: int) -> Tuple[int, bytes]:
        """The first full line that starts at or after ``pos``."""
        fh.seek(pos)
        if pos:
            fh.readline()
        start = fh.tell()
        return start, fh.readline()

    def find(self, number: int) -> Optional[List[str]]:
        """The row whose range contains ``number``."""
        with self._open() as fh:
            lo, hi = 0, self.size
            while hi - lo > _SCAN_LIMIT:
                mid = (lo + hi) // 2
                _, line = self._line_after(fh, mid)
                row = _parse(line)
                if row is None or int(row[0]) > number:
                    hi = mid
                else:
                    lo = mid
            fh.seek(lo)
            if lo:
                fh.readline()
            while fh.tell() <= hi + _SCAN_LIMIT:
                line = fh.readline()
                if not line:
                    break
                row = _parse(line)
                if row is None:
                    continue
                start, end = int(row[0]), int(row[1])
                if start > number:
                    break
                if start <= number <= end:
                    return row
        return None

    def lookup(self, ip: str) -> Optional[List[str]]:
        """Row for an IPv4 or IPv6 address (IPv4 is mapped for the IPv6 edition)."""
        addr = ipaddress.ip_address(ip)
        number = int(addr)
        if addr.version == 6 and not self.ipv6_file:
            return None
        if addr.version == 4 and self.ipv6_file:
            number |= _V4_MAPPED
        return self.find(number)


class Ip2LocationSource(Source):
    """Region and city from the local IP2Location LITE CSV file."""

    name = IP2LOCATION

    def __init__(self, *args, database: Optional[RangeCsv] = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.database = database or RangeCsv(self.settings.ip2location_file)  # type: ignore

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        row = self.database.lookup(ctx.ip)
        result.raw = row
        if not row:
            result.summary = "немає рядка"
            return
        cells = row + ["", "", "", ""]
        country, region, city = cells[2].strip(), cells[4].strip(), cells[5].strip()
        if country in ("", "-"):
            result.summary = "—"
            return
        if country != "UA":
            self.outside_ukraine(result, country, region, city)
            return
        oblast = self.gazetteer.find_region(region if region != "-" else None)
        city_key, label = self.gazetteer.city_key_or_unknown(city if city != "-" else None)
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{region} / {city}", city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
