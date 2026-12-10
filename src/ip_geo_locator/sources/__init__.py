"""Data sources. Every source turns one IP address into a :class:`SourceResult`."""

from __future__ import annotations

import logging
from typing import List

from ip_geo_locator.config import Settings
from ip_geo_locator.http import HttpClient
from ip_geo_locator.models import (
    FREEIPAPI, GEOFEED, IP2LOCATION, IP_API, MAXMIND, PTR, RIPESTAT, SHODAN, SHODAN_WEB, SYPEX,
    TRACEROUTE, WHOIS,
)
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.sources.base import LookupContext, Source
from ip_geo_locator.sources.freeipapi import FreeIpApiSource
from ip_geo_locator.sources.geofeed import GeofeedSource
from ip_geo_locator.sources.ip2location import Ip2LocationSource
from ip_geo_locator.sources.ip_api import IpApiSource
from ip_geo_locator.sources.maxmind_web import MaxMindSource
from ip_geo_locator.sources.ptr import PtrSource
from ip_geo_locator.sources.ripestat import RipeStatSource
from ip_geo_locator.sources.shodan import ShodanSource
from ip_geo_locator.sources.shodan_web import ShodanWebSource
from ip_geo_locator.sources.scanners import SCANNER_CLASSES
from ip_geo_locator.sources.sypex import SypexError, SypexSource
from ip_geo_locator.sources.traceroute import TracerouteSource
from ip_geo_locator.sources.whois_text import WhoisTextSource

__all__ = ["LookupContext", "Source", "build_sources"]

LOG = logging.getLogger(__name__)


def build_sources(settings: Settings, http: HttpClient, gazetteer: Gazetteer) -> List[Source]:
    """Create the enabled sources in the order they must run.

    RIPEstat runs first because whois text and geofeed use its whois data.
    """
    sources: List[Source] = []
    if settings.enabled(RIPESTAT):
        sources.append(RipeStatSource(settings, http, gazetteer))
        if settings.enabled(WHOIS):
            sources.append(WhoisTextSource(settings, http, gazetteer))
        if settings.enabled(GEOFEED):
            sources.append(GeofeedSource(settings, http, gazetteer))
    if settings.enabled(PTR):
        sources.append(PtrSource(settings, http, gazetteer))
    if settings.enabled(MAXMIND) and settings.maxmind_license_key:
        sources.append(MaxMindSource(settings, http, gazetteer))
    if settings.enabled(SHODAN) and settings.shodan_key:
        sources.append(ShodanSource(settings, http, gazetteer))
    elif settings.enabled(SHODAN_WEB):
        sources.append(ShodanWebSource(settings, http, gazetteer))
    for name, cls in SCANNER_CLASSES.items():
        if settings.enabled(name) and settings.scanner_keys.get(name):
            sources.append(cls(settings, http, gazetteer))
    if settings.enabled(IP_API):
        sources.append(IpApiSource(settings, http, gazetteer))
    if settings.enabled(FREEIPAPI):
        sources.append(FreeIpApiSource(settings, http, gazetteer))
    if settings.enabled(IP2LOCATION) and settings.ip2location_file:
        sources.append(Ip2LocationSource(settings, http, gazetteer))
    if settings.enabled(SYPEX) and settings.sypex_file:
        try:
            sources.append(SypexSource(settings, http, gazetteer))
        except (SypexError, OSError) as exc:
            LOG.warning("Sypex Geo: файл %s не прочитано: %s", settings.sypex_file, exc)
    if settings.enabled(TRACEROUTE):
        sources.append(TracerouteSource(settings, http, gazetteer))
    return sources
