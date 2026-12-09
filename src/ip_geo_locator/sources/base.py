"""Common interface of all data sources."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ip_geo_locator.config import Settings
from ip_geo_locator.http import HttpClient, HttpError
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

    def __init__(self, settings: Settings, http: HttpClient, gazetteer: Gazetteer) -> None:
        self.settings = settings
        self.http = http
        self.gazetteer = gazetteer

    @property
    def label(self) -> str:
        """Human readable name of the source."""
        return SOURCE_LABELS.get(self.name, self.name)

    def lookup(self, ctx: LookupContext) -> SourceResult:
        """Query the source for ``ctx.ip``; errors become notes, never exceptions."""
        result = SourceResult(source=self.name)
        try:
            self._lookup(ctx, result)
        except HttpError as exc:
            text = self.describe_error(exc)
            LOG.warning("%s: %s: %s (%s)", self.label, ctx.ip, text, exc)
            result.error = text
            result.error_kind = exc.kind
            result.summary = "помилка"
            result.notes.append(f"{self.label}: {text}")
        except Exception as exc:  # noqa: BLE001 - a broken source must not stop the run
            LOG.exception("%s: unexpected error for %s", self.label, ctx.ip)
            result.error = f"внутрішня помилка ({exc.__class__.__name__})"
            result.summary = "помилка"
            result.notes.append(f"{self.label}: {result.error}")
        return result

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        raise NotImplementedError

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

    def outside_ukraine(self, result: SourceResult, country: str) -> None:
        """Record that the service places the address outside Ukraine."""
        result.notes.append(f"за межами України за даними {self.label} ({country or '?'})")
        result.summary = f"країна {country or '?'}"
        result.info["country"] = country
