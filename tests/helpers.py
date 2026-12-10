"""Shared helpers for the tests: paths, a fake HTTP client and settings."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT / "src"))
logging.disable(logging.CRITICAL)

from ip_geo_locator.config import Settings  # noqa: E402
from ip_geo_locator.http import HttpError, HttpResponse  # noqa: E402
from ip_geo_locator.places import Gazetteer  # noqa: E402

Reply = Union[bytes, Dict[str, Any], HttpError, Exception]


def fixture_bytes(name: str) -> bytes:
    """Raw bytes of a fixture file."""
    return (FIXTURES / name).read_bytes()


def fixture_json(name: str) -> Any:
    """Decoded JSON fixture."""
    return json.loads(fixture_bytes(name).decode("utf-8"))


class FakeHttp:
    """Answers requests from a list of ``(url substring, reply)`` rules."""

    def __init__(self, rules: Optional[List[tuple]] = None) -> None:
        self.rules = list(rules or [])
        self.calls: List[str] = []
        self.auth: List[Any] = []
        self.pinned: List[Any] = []
        self.headers: List[Any] = []
        self.bodies: List[Any] = []

    def get(self, url: str, auth: Optional[tuple] = None,
            max_bytes: Optional[int] = None,
            pinned: Optional[Dict[str, str]] = None,
            timeout: Optional[float] = None,
            headers: Optional[Dict[str, str]] = None,
            data: Optional[bytes] = None) -> HttpResponse:
        """Return the first matching reply or raise it if it is an exception."""
        self.calls.append(url)
        self.headers.append(headers)
        self.bodies.append(data)
        self.pinned.append(pinned)
        self.auth.append(auth)
        for pattern, reply in self.rules:
            if pattern in url:
                if isinstance(reply, Exception):
                    raise reply
                if isinstance(reply, (dict, list)):
                    reply = json.dumps(reply).encode("utf-8")
                return HttpResponse(200, reply, {})
        raise HttpError("network", f"no fake rule for {url}")

    def get_json(self, url: str, auth: Optional[tuple] = None) -> Any:
        """GET and decode JSON."""
        return self.get(url, auth=auth).json()


def ripestat_rules() -> List[tuple]:
    """Fake RIPEstat answers (order matters: AS whois before IP whois)."""
    return [
        ("network-info", fixture_json("ripestat_network_info.json")),
        ("as-overview", fixture_json("ripestat_as_overview.json")),
        ("whois/data.json?resource=AS", fixture_json("ripestat_whois_as.json")),
        ("whois/data.json", fixture_json("ripestat_whois_ip.json")),
        ("rest.db.ripe.net/ripe/organisation", fixture_json("ripe_db_organisation.json")),
        ("geofeed.example.net", fixture_bytes("geofeed.csv")),
    ]


def make_settings(**overrides: Any) -> Settings:
    """Settings with every service enabled and a MaxMind key."""
    settings = Settings(base_dir=ROOT, config_path=ROOT / "config.ini",
                        data_dir=ROOT / "data")
    settings.services = {k: True for k in
                         ("ripestat", "whois", "geofeed", "ptr", "maxmind", "ip_api",
                          "freeipapi")}
    settings.mobile_asns = {64501}
    settings.maxmind_account_id = "123"
    settings.maxmind_license_key = "secret"
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings


_GAZ: Dict[str, Gazetteer] = {}


def gazetteer() -> Gazetteer:
    """Load the real dictionaries once per test process."""
    if "g" not in _GAZ:
        _GAZ["g"] = Gazetteer.load(ROOT / "data")
    return _GAZ["g"]


# no real pauses between retries in tests
from ip_geo_locator.sources import ripestat as _ripestat  # noqa: E402
_ripestat.RETRY_PAUSE = 0.0

