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
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from ip_geo_locator.http import AUTH, NOT_FOUND, RATE_LIMIT, HttpError
from ip_geo_locator.models import SHODAN, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

LOG = logging.getLogger(__name__)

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


_NO_DATA = ("no information available", "404: not found", "page could not be found")


def no_data_page(page: str) -> bool:
    """True for Shodan's own "nothing known about this address" page."""
    low = _TAG_RE.sub(" ", page[:50000]).lower()
    return any(marker in low for marker in _NO_DATA)


def challenge_marker(page: str) -> Optional[str]:
    """The anti-bot or login marker found at the top of the page, if any.

    Only meaningful when the page has no host facts: a real host page shows the
    devices' own banners, which often say "Access denied" or "Please log in".
    """
    low = page[:20000].lower()
    return next((marker for marker in _CHALLENGE if marker in low), None)


def is_challenge(page: str) -> bool:
    """True for an anti-bot or login page instead of the host page."""
    return not any(parse_host_page(page).values()) and challenge_marker(page) is not None


#: Page problems (no fields, anti-bot page) in a row before the source gives up.
MAX_PAGE_PROBLEMS = 3
#: Pauses after HTTP 429 before each retry, seconds (Retry-After wins when longer).
RATE_LIMIT_PAUSES = (60.0, 120.0, 300.0)
#: Addresses in a row that still got 429 after all pauses before the source stops.
MAX_RATE_LIMITED = 10
#: Upper limit of the interval after it was raised because of 429.
MAX_INTERVAL = 60.0
#: Results kept between runs (results/shodan_web_cache.json), days.
CACHE_DAYS = 30
CACHE_NAME = "shodan_web_cache.json"


class ShodanWebSource(Source):
    """One page per address, spaced out; switches itself off when blocked."""

    name = SHODAN
    can_give_up = False  # its own rules: skip an address, stop only when blocked

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._lock = threading.Lock()
        self._last = 0.0
        self._off = False
        self._problems = 0
        self._rate_limited = 0
        self._interval = max(MIN_INTERVAL, float(self.settings.shodan_web_interval))
        self._cache: Dict[str, Dict[str, Optional[str]]] = {}
        self._saved: Optional[Dict[str, Any]] = None

    @property
    def interval(self) -> float:
        return self._interval

    # ------------------------------------------------------------ cache between runs
    def _cache_path(self) -> Optional[Path]:
        folder = getattr(self.settings, "output_dir", None)
        return Path(folder) / CACHE_NAME if folder else None

    def _stored(self) -> Dict[str, Any]:
        if self._saved is None:
            self._saved = {}
            path = self._cache_path()
            if path and path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    limit = time.time() - CACHE_DAYS * 86400
                    self._saved = {ip: item for ip, item in data.items()
                                   if isinstance(item, dict) and item.get("t", 0) >= limit}
                except (OSError, ValueError):
                    self._saved = {}
        return self._saved

    def _remember(self, ip: str, facts: Dict[str, Optional[str]]) -> None:
        self._cache[ip] = facts
        stored = self._stored()
        stored[ip] = {"t": int(time.time()), "facts": facts}
        path = self._cache_path()
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            LOG.debug("Shodan web cache not saved: %s", exc)

    def known_cities(self) -> Dict[str, str]:
        """``{ip: city}`` Shodan showed in Ukraine, from this and earlier runs."""
        found: Dict[str, str] = {}
        items = [(ip, item.get("facts") or {}) for ip, item in self._stored().items()]
        items += list(self._cache.items())
        for ip, facts in items:
            country = str(facts.get("country") or "").strip().lower()
            city = str(facts.get("city") or "").strip()
            if city and country in ("ukraine", "україна", "ua"):
                found[ip] = city
        return found

    def _recall(self, ip: str) -> Optional[Dict[str, Optional[str]]]:
        if ip in self._cache:
            return self._cache[ip]
        item = self._stored().get(ip)
        if item is not None:
            self._cache[ip] = dict(item.get("facts") or {})
            return self._cache[ip]
        return None

    def _wait(self, extra: float = 0.0) -> None:
        with self._lock:
            delay = self._last + self.interval + extra - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()

    def _turn_off(self, result: SourceResult, ip: str, why: str) -> None:
        self._off = True
        result.summary = "вимкнено"
        note = f"{OFF_NOTE} ({why}); до кінця запуску не використовується"
        LOG.warning("Shodan web: %s: %s", ip, note)
        result.notes.append(note)

    def _problem(self, result: SourceResult, ip: str, why: str) -> None:
        """A page we could not read: note it; give up only after several in a row."""
        self._problems += 1
        if self._problems >= MAX_PAGE_PROBLEMS:
            self._turn_off(result, ip, f"{why}, {self._problems} рази поспіль")
            return
        LOG.warning("Shodan web: %s: %s", ip, why)
        result.summary = "не прочитано"
        result.notes.append(f"Shodan web: {why}")

    def _save_page(self, ip: str, page: str) -> Optional[str]:
        """Keep a page we could not read, so its layout can be checked."""
        try:
            folder = Path(self.settings.output_dir) / "shodan_pages"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / (ip.replace(":", "_") + ".html")
            path.write_text(page, encoding="utf-8")
            return str(path)
        except (OSError, TypeError):
            return None

    def _slow_down(self) -> None:
        """After a 429 keep a longer interval for the rest of the run."""
        new = min(MAX_INTERVAL, self._interval * 2)
        if new > self._interval:
            LOG.warning("Shodan web: інтервал між запитами тепер %g с", new)
            self._interval = new

    def _get(self, ip: str) -> str:
        """The host page; on HTTP 429 wait longer and longer, then give up on this address."""
        url = URL.format(ip=ip)
        max_wait = float(self.settings.shodan_web_max_wait)
        timeout = min(float(self.settings.shodan_web_timeout), max_wait) if max_wait \
            else self.settings.shodan_web_timeout
        for attempt in range(len(RATE_LIMIT_PAUSES) + 1):
            try:
                body = self.http.get(url, max_bytes=3 * 1024 * 1024, timeout=timeout).body
                self._rate_limited = 0
                return body.decode("utf-8", errors="replace")
            except HttpError as exc:
                if exc.kind != RATE_LIMIT:
                    raise
                self._slow_down()
                if attempt == len(RATE_LIMIT_PAUSES):
                    raise
                pause = RATE_LIMIT_PAUSES[attempt]
                if max_wait and pause > max_wait:
                    raise  # the user would rather skip the address than wait
                LOG.warning("Shodan web: %s: HTTP 429, пауза %g с і ще спроба", ip, pause)
                self._wait(pause)
        raise AssertionError("unreachable")  # pragma: no cover

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        if self._off:
            result.summary = "вимкнено"
            return
        facts = self._recall(ctx.ip)
        if facts is None:
            self._wait()
            try:
                page = self._get(ctx.ip)
                facts = parse_host_page(page)
                if not any(facts.values()) and not no_data_page(page) \
                        and challenge_marker(page) is None:
                    # neighbours read fine: probably a cut or throttled page, try once more
                    LOG.info("Shodan web: %s: сторінка без полів, ще одна спроба", ctx.ip)
                    self._wait(self.interval)
                    page = self._get(ctx.ip)
                    facts = parse_host_page(page)
            except HttpError as exc:
                if exc.kind == NOT_FOUND:
                    result.summary = "немає даних"
                    self._remember(ctx.ip, {})
                    return
                if exc.kind == RATE_LIMIT:
                    self._rate_limited += 1
                    if self._rate_limited >= MAX_RATE_LIMITED:
                        self._turn_off(result, ctx.ip, f"HTTP 429 для {self._rate_limited} "
                                       "адрес поспіль")
                        return
                    why = "HTTP 429 (Shodan просить зачекати); адресу пропущено"
                    LOG.warning("Shodan web: %s: %s", ctx.ip, why)
                    result.summary = "пропущено"
                    result.notes.append(f"Shodan web: {why}")
                    return
                if exc.kind == AUTH:
                    self._turn_off(result, ctx.ip, exc.user_text)
                    return
                raise
            if not any(facts.values()):
                if no_data_page(page):
                    result.summary = "немає даних"
                    result.notes.append("Shodan не має даних про цю адресу")
                    self._remember(ctx.ip, {})
                    return
                marker = challenge_marker(page)
                why = (f"сайт показав перевірку або вхід («{marker}»)" if marker
                       else "не знайдено полів City/Country на сторінці")
                saved = self._save_page(ctx.ip, page)
                if saved:
                    why += f"; сторінку збережено: {saved}"
                self._problem(result, ctx.ip, why)
                return
            self._problems = 0
            self._remember(ctx.ip, facts)
        result.raw = dict(facts)
        if not facts:
            result.summary = "немає даних"
            return
        LOG.info("Shodan web: %s: %s, %s", ctx.ip, facts.get("city") or "—",
                 facts.get("country") or "—")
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
