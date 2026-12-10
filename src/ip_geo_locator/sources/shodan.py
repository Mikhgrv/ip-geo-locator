"""Shodan host lookup: the city Shodan shows for the address (needs an API key).

Shodan uses its own commercial geolocation, which often knows where a regional
network really is when the registry and the free databases only say "Kyiv".
"""

from __future__ import annotations

import threading
import time
import urllib.parse

from ip_geo_locator.http import AUTH, NOT_FOUND, HttpError
from ip_geo_locator.models import SHODAN, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

URL = "https://api.shodan.io/shodan/host/{ip}?{query}"
#: Shodan allows about one request per second.
MIN_INTERVAL = 1.05


class ShodanSource(Source):
    """City, region and country from ``/shodan/host/{ip}`` (minified answer)."""

    name = SHODAN

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self._last = 0.0

    def _wait(self) -> None:
        with self._lock:
            delay = self._last + MIN_INTERVAL - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()

    def describe_error(self, exc: HttpError) -> str:
        if exc.kind == AUTH:
            return "ключ не підходить або тариф не дає доступу (keys.ini, [shodan])"
        return exc.user_text

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        self._wait()
        query = urllib.parse.urlencode({"key": self.settings.shodan_key, "minify": "true"})
        try:
            data = self.http.get_json(URL.format(ip=ctx.ip, query=query))
        except HttpError as exc:
            if exc.kind == NOT_FOUND:
                result.summary = "немає даних"
                return
            raise
        if not isinstance(data, dict):
            result.summary = "немає даних"
            return
        result.raw = {k: data.get(k) for k in (
            "city", "region_code", "country_code", "latitude", "longitude", "org", "isp",
            "asn", "hostnames")}
        country = str(data.get("country_code") or "")
        if country and country != "UA":
            self.outside_ukraine(result, country, None, data.get("city"))
            return
        region = str(data.get("region_code") or "")
        oblast = self.gazetteer.find_region(None, region) if region else None
        city_key, label = self.gazetteer.city_key_or_unknown(data.get("city"))
        if city_key and not city_key.startswith("?") and not oblast:
            oblast = self.gazetteer.city_oblast(city_key)
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{region} / {data.get('city') or ''}",
            city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
