"""Common interface of all data sources."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from ip_geo_locator.config import Settings
from ip_geo_locator.http import HTTP, NETWORK, RATE_LIMIT, TIMEOUT, HttpClient, HttpError
from ip_geo_locator.models import SOURCE_LABELS, Observation, SourceResult
from ip_geo_locator.places import Gazetteer

LOG = logging.getLogger(__name__)


@dataclass
class LookupContext:
    """Input of one lookup plus data shared between sources for the same address.

    ``shared`` holds e.g. the whois attributes found by RIPEstat, so that the
    whois-text and geofeed sources do not query RIPEstat again.
    """

    ip: str
    shared: Dict[str, Any] = field(default_factory=dict)


class Source:
    """Base class. Subclasses set :attr:`name` and implement :meth:`_lookup`.

    :meth:`lookup` never raises: any failure is turned into a note so the other
    sources keep working.
    """

    name = "base"
    #: Stop asking this service for the rest of the run after ``give_up_after``
    #: network failures in a row (timeouts, no connection, HTTP 5xx).
    can_give_up = True

    def __init__(self, settings: Settings, http: HttpClient, gazetteer: Gazetteer) -> None:
        self.settings = settings
        self.http = http
        self.gazetteer = gazetteer
        self._failures_in_row = 0
        self._given_up = False

    @property
    def label(self) -> str:
        """Human readable name of the source."""
        return SOURCE_LABELS.get(self.name, self.name)

    def lookup(self, ctx: LookupContext) -> SourceResult:
        """Query the source for ``ctx.ip``; errors become notes, never exceptions."""
        result = SourceResult(source=self.name)
        if self._given_up:
            result.summary = "пропущено"
            return result
        try:
            self._lookup(ctx, result)
            self._failures_in_row = 0
        except HttpError as exc:
            text = self.describe_error(exc)
            LOG.warning("%s: %s: %s (%s)", self.label, ctx.ip, text, exc)
            result.error = text
            result.error_kind = exc.kind
            result.summary = "помилка"
            result.notes.append(f"{self.label}: {text}")
            self._count_failure(exc, result)
        except Exception as exc:  # noqa: BLE001 - a broken source must not stop the run
            LOG.exception("%s: unexpected error for %s", self.label, ctx.ip)
            result.error = f"внутрішня помилка ({exc.__class__.__name__})"
            result.summary = "помилка"
            result.notes.append(f"{self.label}: {result.error}")
        return result

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        raise NotImplementedError

    def _count_failure(self, exc: HttpError, result: SourceResult) -> None:
        limit = self.settings.give_up_after
        if not self.can_give_up or limit <= 0:
            return
        if exc.kind not in (TIMEOUT, NETWORK, RATE_LIMIT) \
                and not (exc.kind == HTTP and (exc.status or 0) >= 500):
            self._failures_in_row = 0
            return
        self._failures_in_row += 1
        if self._failures_in_row >= limit:
            self._given_up = True
            note = (f"{self.label}: {limit} помилок поспіль, до кінця запуску не "
                    "використовується")
            LOG.warning(note)
            result.notes.append(note)

    def describe_error(self, exc: HttpError) -> str:
        """Ukrainian description of an HTTP error; sources may refine it."""
        return exc.user_text

    def observation(self, oblast_code: Optional[str], city_key: Optional[str],
                    details: str = "", city_label: Optional[str] = None,
                    accuracy_radius_km: Optional[int] = None) -> Observation:
        """Build an observation with the base reliabilities from config.ini."""
        return Observation(
            source=self.name,
            oblast_code=oblast_code,
            city_key=city_key,
            reliability_oblast=self.settings.r(self.name, "oblast"),
            reliability_city=self.settings.r(self.name, "city"),
            details=details,
            city_label=city_label,
            accuracy_radius_km=accuracy_radius_km,
        )

    def outside_ukraine(self, result: SourceResult, country: str,
                        region: Optional[str] = None, city: Optional[str] = None) -> None:
        """Record that the service places the address outside Ukraine.

        Crimea and Sevastopol are Ukraine: when a service says "RU" (or any other
        country) but its region or city is a Crimean one, the place is counted as
        АР Крим / м. Севастополь with no "outside Ukraine" note. Only region
        *names* are used here: a foreign numeric region code means something else.
        """
        place = crimean_place(self.gazetteer, region, city)
        if place is not None:
            oblast, city_key, label = place
            result.observations.append(self.observation(
                oblast, city_key, details=f"{country} / {region or ''} / {city or ''}",
                city_label=label or None))
            result.summary = f"{label or self.gazetteer.region_name(oblast)} ({country})"
            result.info["country"] = "UA"
            result.info["crimea_from"] = country
            return
        result.notes.append(f"за межами України за даними {self.label} ({country or '?'})")
        result.summary = f"країна {country or '?'}"
        result.info["country"] = country


CRIMEA_CODES = ("UA-43", "UA-40")


def crimean_place(gazetteer, region: Optional[str], city: Optional[str]
                  ) -> Optional[Tuple[str, Optional[str], str]]:
    """``(oblast, city_key, label)`` when ``region`` or ``city`` is in Crimea/Sevastopol."""
    code = gazetteer.find_region(region) if region and region.strip() not in ("-",) else None
    if code not in CRIMEA_CODES:
        code = None
    key = gazetteer.find_city(city) if city and city.strip() not in ("-",) else None
    if key and gazetteer.city_oblast(key) in CRIMEA_CODES:
        return gazetteer.city_oblast(key), key, gazetteer.city_name(key)
    if code:
        if key or not city or city.strip() == "-":
            return code, None, ""  # a known place outside Crimea is a mix-up: keep the region
        unknown, label = gazetteer.city_key_or_unknown(city)
        return code, unknown, label
    return None

