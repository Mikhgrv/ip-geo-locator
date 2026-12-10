"""Data classes shared by sources, the scoring model and the reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Source names. They are also the prefixes of the reliability keys in [model].
GEOFEED = "geofeed"
WHOIS = "whois"
PTR = "ptr"
MAXMIND = "maxmind"
IP_API = "ip_api"
FREEIPAPI = "freeipapi"
RIPESTAT = "ripestat"
IP2LOCATION = "ip2location"
TRACEROUTE = "traceroute"
SHODAN = "shodan"
SYPEX = "sypex"
#: Internet scanners that show a place for a host (API key in keys.ini).
CENSYS = "censys"
NETLAS = "netlas"
CRIMINALIP = "criminalip"
ZOOMEYE = "zoomeye"
SCANNERS = (CENSYS, NETLAS, CRIMINALIP, ZOOMEYE)
#: The place most scanner-confirmed neighbours in the same /24 share.
NEIGHBOURS = "neighbours"
#: Who decides when [shodan] decisive = так: the first of these that names a place.
DECIDERS = (SHODAN,) + SCANNERS + (NEIGHBOURS,)
#: Service switch for reading the public shodan.io host page (votes as SHODAN).
SHODAN_WEB = "shodan_web"
#: The registry address of the network that owns a router on the path (declared, weak).
TRACEROUTE_NET = "traceroute_net"

#: Commercial geolocation services that partly share their input data.
GEO_SERVICES = (MAXMIND, IP_API, FREEIPAPI, IP2LOCATION, SYPEX)

#: Human readable labels used in the "Sources" column.
SOURCE_LABELS = {
    GEOFEED: "geofeed",
    WHOIS: "whois",
    PTR: "PTR",
    MAXMIND: "MaxMind",
    IP_API: "ip-api",
    FREEIPAPI: "FreeIPAPI",
    RIPESTAT: "RIPEstat",
    IP2LOCATION: "IP2Location",
    SYPEX: "Sypex Geo",
    CENSYS: "Censys",
    NETLAS: "Netlas",
    CRIMINALIP: "Criminal IP",
    ZOOMEYE: "ZoomEye",
    NEIGHBOURS: "сусіди /24",
    TRACEROUTE: "traceroute",
    SHODAN: "Shodan",
    TRACEROUTE_NET: "власник вузла",
}

NETWORK_FIXED = "фіксована"
NETWORK_MOBILE = "мобільна"
NETWORK_HOSTING = "хостинг"
NETWORK_UNKNOWN = "невідомо"

STATUS_OK = "ok"
STATUS_PRIVATE = "private"
STATUS_INVALID = "invalid"
STATUS_SKIPPED = "skipped"


@dataclass
class Observation:
    """One opinion of one source about the oblast and/or the city of an address.

    ``reliability_*`` are the base values from ``[model]`` in config.ini; all
    corrections are applied later by :mod:`ip_geo_locator.scoring`.
    """

    source: str
    oblast_code: Optional[str]
    city_key: Optional[str]
    reliability_oblast: float
    reliability_city: float
    details: str = ""
    city_label: Optional[str] = None
    accuracy_radius_km: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        """Return a JSON friendly representation."""
        return dict(self.__dict__)


@dataclass
class SourceResult:
    """Everything one source learned about one address."""

    source: str
    observations: List[Observation] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    error: Optional[str] = None
    error_kind: Optional[str] = None
    summary: str = "—"
    info: Dict[str, Any] = field(default_factory=dict)
    raw: Any = None

    @property
    def responded(self) -> bool:
        """True when the source answered without an error."""
        return self.error is None


@dataclass
class Candidate:
    """A possible value (oblast or city) with its probability."""

    key: str
    label: str
    probability: float
    oblast_code: Optional[str] = None


@dataclass
class LevelEstimate:
    """Probability distribution over one level (oblast or city)."""

    candidates: List[Candidate] = field(default_factory=list)
    other: float = 0.0
    observed: bool = False
    debug: Dict[str, Any] = field(default_factory=dict)

    @property
    def best(self) -> Optional[Candidate]:
        """The most probable named candidate, if there is any observation."""
        if not self.observed or not self.candidates:
            return None
        return self.candidates[0]


@dataclass
class IpResult:
    """The final result for one line of the input file."""

    line_no: int
    original: str
    ip: str
    status: str = STATUS_OK
    prefix: str = ""
    asn: str = ""
    provider: str = ""
    inetnum: str = ""
    network_type: str = NETWORK_UNKNOWN
    oblast: LevelEstimate = field(default_factory=LevelEstimate)
    city: LevelEstimate = field(default_factory=LevelEstimate)
    notes: List[str] = field(default_factory=list)
    sources: List[SourceResult] = field(default_factory=list)
    observations: List[Observation] = field(default_factory=list)
    effective: List[Dict[str, Any]] = field(default_factory=list)
