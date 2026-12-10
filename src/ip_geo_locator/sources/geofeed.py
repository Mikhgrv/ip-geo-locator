"""RFC 8805 geofeed CSV referenced from the inetnum object (``geofeed:`` or remarks)."""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

from ip_geo_locator import doh
from ip_geo_locator.http import NETWORK, TIMEOUT, HttpError, is_dns_failure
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


#: Region codes some geofeeds use for Crimea under a foreign country code.
CRIMEA_REGIONS = {"RU-CR": "Crimea", "RU-SEV": "Sevastopol", "UA-43": "Crimea",
                  "UA-40": "Sevastopol"}


class GeofeedSource(Source):
    """Downloads each geofeed at most once per run (kept on this instance only)."""

    name = GEOFEED
    can_give_up = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._feeds: Dict[str, Union[List[GeofeedEntry], HttpError]] = {}
        self._via_doh: Dict[str, str] = {}
        #: hosts that could not be reached in this run: one failure is enough
        self._dead_hosts: Dict[str, HttpError] = {}

    def _load(self, url: str) -> List[GeofeedEntry]:
        cached = self._feeds.get(url)
        if isinstance(cached, HttpError):
            raise cached
        if cached is not None:
            return cached
        try:
            body = self._download(url)
            entries = parse_geofeed(body.decode("utf-8", errors="replace"))
        except HttpError as exc:
            self._feeds[url] = exc
            raise
        self._feeds[url] = entries
        return entries

    def _download(self, url: str) -> bytes:
        """The geofeed file; a host that failed once in this run is not asked again."""
        host = doh.host_of(url) or url
        dead = self._dead_hosts.get(host)
        if dead is not None:
            raise HttpError(dead.kind, f"{dead} (сервер уже не відповів у цьому запуску)")
        try:
            return self._fetch(url)
        except HttpError as exc:
            if exc.kind in (TIMEOUT, NETWORK):
                self._dead_hosts[host] = exc
            raise

    def _fetch(self, url: str) -> bytes:
        """The geofeed file; when the local DNS fails, ask DNS-over-HTTPS once."""
        try:
            return self.http.get(url, max_bytes=MAX_BYTES).body
        except HttpError as exc:
            host = doh.host_of(url)
            if not (self.settings.geofeed_doh and host and is_dns_failure(exc)):
                raise
            try:
                addresses = doh.resolve(self.http, self.settings.doh_url, host)
            except HttpError as doh_exc:
                raise HttpError(exc.kind, f"{exc}; DoH: {doh_exc}") from None
            if not addresses:
                raise HttpError(exc.kind, f"{exc}; DoH: no address for {host}") from None
            body = self.http.get(url, max_bytes=MAX_BYTES,
                                 pinned={host: addresses[0]}).body
            self._via_doh[url] = addresses[0]
            return body

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        url = find_geofeed_url(ctx.shared.get("whois") or {})
        if not url:
            result.summary = "немає посилання"
            return
        result.info["url"] = url
        try:
            self._lookup_feed(ctx, result, url)
        finally:
            if url in self._via_doh:
                result.info["doh_address"] = self._via_doh[url]
                result.summary = f"{result.summary or '—'} (через DoH)"

    def _lookup_feed(self, ctx: LookupContext, result: SourceResult, url: str) -> None:
        entry = longest_match(self._load(url), ctx.ip)
        if entry is None:
            result.summary = "немає рядка"
            return
        if entry.country and entry.country != "UA":
            self.outside_ukraine(result, entry.country,
                                 CRIMEA_REGIONS.get((entry.region or "").upper()), entry.city)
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
