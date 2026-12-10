"""City from the public Shodan host page (https://www.shodan.io/host/<ip>).

For users whose Shodan API plan has no host lookups. Off by default. It reads the
page like a person would: at most one request per ``web_interval_seconds``
(10 s or more), no login, no cookies, our own User-Agent. If the site answers
with a challenge, 403/429 or a page without the fields, the source turns itself
off for the rest of the run; it never retries around a block.

Automated access may conflict with Shodan's terms of service: enabling this
source is the user's choice (see README).
"""

from __future__ import annotations

import html
import re
import threading
import time
from typing import Dict, Optional

from ip_geo_locator.http import AUTH, NOT_FOUND, RATE_LIMIT, HttpError
from ip_geo_locator.models import SHODAN, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

URL = "https://www.shodan.io/host/{ip}"
MIN_INTERVAL = 10.0
OFF_NOTE = "Shodan web недоступний"
_CHALLENGE = ("cf-challenge", "captcha", "just a moment", "challenge-platform",
              "please log in", "access denied")
_TAG_RE = re.compile(r"<[^>]+>")


def _field(page: str, label: str) -> Optional[str]:
    """Text of the value next to ``label`` in the host page's facts table."""
    patterns = (
        # <tr><td>City</td><td><strong>Zaporizhzhia</strong></td></tr>
        rf">\s*{label}\s*</t[dh]>\s*<td[^>]*>(.*?)</td>",
        # <label>City</label> <div>Zaporizhzhia</div>, <dt>City</dt><dd>…</dd>
        rf">\s*{label}\s*</(?:label|dt|span|div|th)>\s*<[^>]+>(.*?)</",
    )
    for pattern in patterns:
        match = re.search(pattern, page, re.IGNORECASE | re.DOTALL)
        if match:
            text = html.unescape(_TAG_RE.sub(" ", match.group(1)))
            text = " ".join(text.split())
            if text:
                return text
    return None


def parse_host_page(page: str) -> Dict[str, Optional[str]]:
    """``{"city", "country", "organization"}`` from a Shodan host page."""
    return {"city": _field(page, "City"), "country": _field(page, "Country"),
            "organization": _field(page, "Organization")}


def is_challenge(page: str) -> bool:
    """True for an anti-bot or login page instead of the host page."""
    low = page[:20000].lower()
    return any(marker in low for marker in _CHALLENGE)


class ShodanWebSource(Source):
    """One page per address, spaced out; switches itself off when blocked."""

    name = SHODAN

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self._last = 0.0
        self._off = False
        self._cache: Dict[str, Dict[str, Optional[str]]] = {}

    @property
    def interval(self) -> float:
        return max(MIN_INTERVAL, float(self.settings.shodan_web_interval))

    def _wait(self) -> None:
        with self._lock:
            delay = self._last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()

    def _turn_off(self, result: SourceResult, why: str) -> None:
        self._off = True
        result.summary = "вимкнено"
        result.notes.append(f"{OFF_NOTE} ({why}); до кінця запуску не використовується")

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        if self._off:
            result.summary = "вимкнено"
            return
        facts = self._cache.get(ctx.ip)
        if facts is None:
            self._wait()
            try:
                page = self.http.get(URL.format(ip=ctx.ip),
                                     max_bytes=3 * 1024 * 1024).body.decode(
                                         "utf-8", errors="replace")
            except HttpError as exc:
                if exc.kind == NOT_FOUND:
                    result.summary = "немає даних"
                    self._cache[ctx.ip] = {}
                    return
                if exc.kind in (AUTH, RATE_LIMIT):
                    self._turn_off(result, exc.user_text)
                    return
                raise
            if is_challenge(page):
                self._turn_off(result, "сайт показав перевірку або вхід")
                return
            facts = parse_host_page(page)
            if not any(facts.values()):
                self._turn_off(result, "не знайдено полів City/Country на сторінці")
                return
            self._cache[ctx.ip] = facts
        result.raw = dict(facts)
        if not facts:
            result.summary = "немає даних"
            return
        country = (facts.get("country") or "").strip()
        if country and country.lower() not in ("ukraine", "україна", "ua"):
            self.outside_ukraine(result, country, None, facts.get("city"))
            return
        city_key, label = self.gazetteer.city_key_or_unknown(facts.get("city"))
        oblast = self.gazetteer.city_oblast(city_key) if city_key else None
        if not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"shodan.io: {facts.get('city')}",
            city_label=label or None))
        result.summary = label or "—"
