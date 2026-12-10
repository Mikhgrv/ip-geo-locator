"""RFC 8805 geofeed CSV referenced from the inetnum object (``geofeed:`` or remarks)."""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

from ip_geo_locator.http import HttpError
from ip_geo_locator.models import GEOFEED, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

MAX_BYTES = 20 * 1024 * 1024
_REMARK_RE = re.compile(r"geofeed:?\s+(https://\S+)", re.IGNORECASE)

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


@dataclass
class GeofeedEntry:
    """One line of a geofeed file."""

    network: Network
    country: str
    region: str
    city: str


def find_geofeed_url(attrs: Dict[str, List[str]]) -> Optional[str]:
    """Return the https geofeed URL from whois attributes, if any."""
    for value in attrs.get("geofeed", []):
        value = value.strip()
        if value.lower().startswith("https://"):
            return value
    for value in attrs.get("remarks", []):
        match = _REMARK_RE.search(value)
        if match:
            return match.group(1)
    return None


def parse_geofeed(text: str) -> List[GeofeedEntry]:
    """Parse ``prefix,country,region,city,postal`` lines, ignoring comments and junk."""
    entries: List[GeofeedEntry] = []
    for row in csv.reader(io.StringIO(text)):
        if not row or row[0].strip().startswith("#"):
            continue
        try:
            network = ipaddress.ip_network(row[0].strip(), strict=False)
        except ValueError:
            continue
        cells = [c.strip() for c in row[1:]] + ["", "", ""]
        entries.append(GeofeedEntry(network, cells[0].upper(), cells[1].upper(), cells[2]))
    return entries


def longest_match(entries: List[GeofeedEntry], ip: str) -> Optional[GeofeedEntry]:
    """The entry with the longest prefix that contains ``ip``."""
    addr = ipaddress.ip_address(ip)
    best: Optional[GeofeedEntry] = None
    for entry in entries:
        if entry.network.version != addr.version or addr not in entry.network:
            continue
        if best is None or entry.network.prefixlen > best.network.prefixlen:
            best = entry
    return best


class GeofeedSource(Source):
    """Downloads each geofeed at most once per run (kept on this instance only)."""

    name = GEOFEED

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._feeds: Dict[str, Union[List[GeofeedEntry], HttpError]] = {}

    def _load(self, url: str) -> List[GeofeedEntry]:
        cached = self._feeds.get(url)
        if isinstance(cached, HttpError):
            raise cached
        if cached is not None:
            return cached
        try:
            body = self.http.get(url, max_bytes=MAX_BYTES).body
            entries = parse_geofeed(body.decode("utf-8", errors="replace"))
        except HttpError as exc:
            self._feeds[url] = exc
            raise
        self._feeds[url] = entries
        return entries

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        url = find_geofeed_url(ctx.shared.get("whois") or {})
        if not url:
            result.summary = "немає посилання"
            return
        result.info["url"] = url
        entry = longest_match(self._load(url), ctx.ip)
        if entry is None:
            result.summary = "немає рядка"
            return
        if entry.country and entry.country != "UA":
            self.outside_ukraine(result, entry.country)
            return
        oblast = self.gazetteer.find_region(None, entry.region) if entry.region else None
        city_key, label = self.gazetteer.city_key_or_unknown(entry.city)
        if not oblast and city_key and not city_key.startswith("?"):
            oblast = self.gazetteer.city_oblast(city_key)
        if not oblast and not city_key:
            result.summary = "без міста"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{entry.network} {entry.region} {entry.city}".strip(),
            city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
