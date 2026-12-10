"""Internet scanners besides Shodan: Censys, Netlas, Criminal IP, ZoomEye.

Each one shows a place for the hosts it has scanned; a host missing from Shodan is
often in another scanner. All need a free API key in keys.ini and are skipped
without one. The answers differ in shape, so the place is taken from whatever
fields named like city / region / country the answer has.
"""

from __future__ import annotations

import base64
import json
import threading
import time
from typing import Any, Dict, Iterator, Optional, Tuple

from ip_geo_locator.http import AUTH, NOT_FOUND, HttpError
from ip_geo_locator.models import CENSYS, CRIMINALIP, NETLAS, ZOOMEYE, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

CITY_KEYS = ("city", "city_name", "city.name", "cityname")
REGION_KEYS = ("province", "province.name", "region", "region_name", "subdivision",
               "subdivisions", "state", "province_name")
COUNTRY_KEYS = ("country_code", "country", "country.name", "country_name", "iso_code",
                "country.code")
_SKIP = {"whois", "asn_info", "contacts", "admin", "tech", "abuse", "registrant"}


def _walk(data: Any, path: str = "") -> Iterator[Tuple[str, Any]]:
    """``(lowercase key, value)`` of every leaf, nested keys first-found order."""
    if isinstance(data, dict):
        for key, value in data.items():
            low = str(key).lower()
            yield low, value
            if low not in _SKIP:
                yield from _walk(value, low)
    elif isinstance(data, list):
        for item in data[:5]:
            yield from _walk(item, path)


def _text(value: Any) -> str:
    if isinstance(value, dict):
        for key in ("name", "en", "code", "iso_code"):
            if isinstance(value.get(key), str):
                return value[key]
        names = value.get("names")
        if isinstance(names, dict) and isinstance(names.get("en"), str):
            return names["en"]
        return ""
    if isinstance(value, list):
        return next((t for t in (_text(v) for v in value) if t), "")
    return value.strip() if isinstance(value, str) else ""


def find_place(data: Any) -> Dict[str, str]:
    """``{"city", "region", "country"}`` from the first fields that have them."""
    found = {"city": "", "region": "", "country": ""}
    wanted = (("city", CITY_KEYS), ("region", REGION_KEYS), ("country", COUNTRY_KEYS))
    for key, value in _walk(data):
        for name, keys in wanted:
            if not found[name] and key in keys:
                found[name] = _text(value)
    return found


def is_ukraine(country: str) -> bool:
    return country.strip().lower() in ("ua", "ukraine", "україна", "украина", "ukr")


class ScannerSource(Source):
    """Base for one scanner: subclasses build the request."""

    key_name = ""
    min_interval = 1.1

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self._last = 0.0

    @property
    def key(self) -> str:
        return self.settings.scanner_keys.get(self.name, "")

    def _wait(self) -> None:
        with self._lock:
            delay = self._last + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()

    def describe_error(self, exc: HttpError) -> str:
        if exc.kind == AUTH:
            return f"ключ не підходить або тариф не дає доступу (keys.ini, [{self.name}])"
        return exc.user_text

    def request(self, ip: str) -> Any:
        raise NotImplementedError

    def records(self, data: Any) -> Any:
        """The part of the answer that describes the host."""
        return data

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        self._wait()
        try:
            data = self.request(ctx.ip)
        except HttpError as exc:
            if exc.kind == NOT_FOUND:
                result.summary = "немає даних"
                return
            raise
        host = self.records(data)
        if not host:
            result.summary = "немає даних"
            return
        place = find_place(host)
        result.raw = place
        country, region, city = place["country"], place["region"], place["city"]
        if country and not is_ukraine(country):
            self.outside_ukraine(result, country, region, city)
            return
        oblast = self.gazetteer.find_region(region) if region else None
        city_key, label = self.gazetteer.city_key_or_unknown(city or None)
        if city_key and not city_key.startswith("?") and not oblast:
            oblast = self.gazetteer.city_oblast(city_key)
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{region} / {city}".strip(" /"),
            city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)


class CensysSource(ScannerSource):
    """Censys Platform API: GET /v3/global/asset/host/{ip} with a Personal Access Token."""

    name = CENSYS
    URL = "https://api.platform.censys.io/v3/global/asset/host/{ip}"

    def request(self, ip: str) -> Any:
        return self.http.get(self.URL.format(ip=ip),
                             headers={"Authorization": f"Bearer {self.key}"}).json()

    def records(self, data: Any) -> Any:
        if isinstance(data, dict):
            result = data.get("result", data)
            if isinstance(result, dict):
                resource = result.get("resource", result)
                if isinstance(resource, dict):
                    return resource.get("location") or resource
        return data


class NetlasSource(ScannerSource):
    """Netlas: GET /api/host/{ip}/ with ``Authorization: Bearer <key>``."""

    name = NETLAS
    URL = "https://app.netlas.io/api/host/{ip}/?fields=geo"

    def request(self, ip: str) -> Any:
        return self.http.get(self.URL.format(ip=ip),
                             headers={"Authorization": f"Bearer {self.key}"}).json()

    def records(self, data: Any) -> Any:
        if isinstance(data, dict):
            return data.get("geo") or data
        return data


class CriminalIpSource(ScannerSource):
    """Criminal IP: GET /v1/asset/ip/report?ip= with the ``x-api-key`` header."""

    name = CRIMINALIP
    URL = "https://api.criminalip.io/v1/asset/ip/report?ip={ip}&full=false"

    def request(self, ip: str) -> Any:
        return self.http.get(self.URL.format(ip=ip), headers={"x-api-key": self.key}).json()

    def records(self, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        whois = data.get("whois")
        if isinstance(whois, dict):
            rows = whois.get("data")
            if isinstance(rows, list) and rows:
                return rows[0]
        return data


class ZoomEyeSource(ScannerSource):
    """ZoomEye v2: POST /v2/search with ``API-KEY`` and ``qbase64`` of ``ip="…"``."""

    name = ZOOMEYE
    URL = "https://api.zoomeye.ai/v2/search"

    def request(self, ip: str) -> Any:
        query = base64.b64encode(f'ip="{ip}"'.encode("utf-8")).decode("ascii")
        body = json.dumps({"qbase64": query, "page": 1, "pagesize": 1,
                           "fields": "ip,country.name,province.name,city.name"})
        return self.http.get(self.URL, headers={"API-KEY": self.key},
                             data=body.encode("utf-8")).json()

    def records(self, data: Any) -> Any:
        if isinstance(data, dict):
            rows = data.get("data")
            if isinstance(rows, list):
                return rows[0] if rows else None
        return data


SCANNER_CLASSES = {CENSYS: CensysSource, NETLAS: NetlasSource, CRIMINALIP: CriminalIpSource,
                   ZOOMEYE: ZoomEyeSource}
