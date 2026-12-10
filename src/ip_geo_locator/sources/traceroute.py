"""Optional traceroute from this computer: hop names and round-trip time.

Two kinds of evidence come out of a trace:

* **distance bound** — light in fibre covers about 100 km per millisecond of
  round-trip time, so ``(target RTT - own access latency) * km_per_ms`` is an
  upper bound on the distance from the vantage point. Oblasts that lie farther
  away are penalised like an operator territory constraint;
* **the path** — the routers on the target's side (after an exchange point such as
  ``ix.net.ua``, or a few ms before the target) show where the network really is:
  their names (``*.zp.ua``) or, failing that, the RIPE address of the network that
  owns them. This is *observed* evidence, unlike the *declared* geofeed/whois.

Off by default: it needs the system ``traceroute`` / ``tracert`` and takes seconds
per address.
"""

from __future__ import annotations

import ipaddress
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

from ip_geo_locator.http import HttpError
from ip_geo_locator.models import TRACEROUTE, TRACEROUTE_NET, Observation, SourceResult
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.sources.base import LookupContext, Source
from ip_geo_locator.sources.ripestat import _range_size, search_objects, search_url
from ip_geo_locator.sources.whois_text import text_vote

#: How many routers on the target's side are looked up in the RIPE DB.
MAX_OWNER_LOOKUPS = 2
#: The owner's registry address is only its office (often Kyiv for a regional
#: network), so it is a weak *declared* vote, not observed evidence.
OWNER_FACTOR = 0.4

#: Oblast centres (lat, lon). Used only for the distance bound.
OBLAST_CENTRES: Dict[str, Tuple[float, float]] = {
    "UA-05": (49.233, 28.468), "UA-07": (50.747, 25.325), "UA-09": (48.574, 39.307),
    "UA-12": (48.464, 35.046), "UA-14": (48.015, 37.803), "UA-18": (50.254, 28.658),
    "UA-21": (48.621, 22.288), "UA-23": (47.838, 35.139), "UA-26": (48.922, 24.711),
    "UA-30": (50.450, 30.523), "UA-32": (50.450, 30.523), "UA-35": (48.508, 32.262),
    "UA-40": (44.616, 33.525), "UA-43": (44.952, 34.102), "UA-46": (49.839, 24.030),
    "UA-48": (46.975, 31.995), "UA-51": (46.482, 30.723), "UA-53": (49.589, 34.551),
    "UA-56": (50.619, 26.251), "UA-59": (50.907, 34.798), "UA-61": (49.553, 25.595),
    "UA-63": (49.994, 36.230), "UA-65": (46.635, 32.617), "UA-68": (49.422, 26.987),
    "UA-71": (49.444, 32.060), "UA-74": (51.498, 31.289), "UA-77": (48.292, 25.936),
}
#: How far an oblast reaches from its centre (km); Kyiv oblast surrounds the capital.
OBLAST_REACH_KM: Dict[str, float] = {"UA-30": 20.0, "UA-32": 150.0, "UA-40": 25.0}
DEFAULT_REACH_KM = 110.0
#: Extra distance allowed for jitter in the measurements (km).
SLACK_KM = 100.0
#: A hop counts as "next to the target" when its RTT is at most this much lower.
NEAR_TARGET_MS = 2.0

#: Regional second level domains (``<label>.ua``) and exchange points -> city key.
DOMAIN_CITIES: Dict[str, str] = {
    "kiev": "kyiv", "kyiv": "kyiv", "zp": "zaporizhzhia", "dp": "dnipro", "dnepr": "dnipro",
    "kh": "kharkiv", "kharkov": "kharkiv", "od": "odesa", "odessa": "odesa",
    "lviv": "lviv", "lg": "luhansk", "dn": "donetsk", "cn": "chernihiv", "ck": "cherkasy",
    "cv": "chernivtsi", "if": "ivano-frankivsk", "ks": "kherson", "kr": "kropyvnytskyi",
    "mk": "mykolaiv", "pl": "poltava", "rv": "rivne", "sm": "sumy", "sumy": "sumy",
    "te": "ternopil", "uz": "uzhhorod", "uzhgorod": "uzhhorod", "vn": "vinnytsia",
    "volyn": "lutsk", "zt": "zhytomyr", "km": "khmelnytskyi", "crimea": "simferopol",
    "sebastopol": "sevastopol",
}
#: Internet exchange points in Kyiv that show up in router names. They mark the
#: hand-over to the target's network, not the target's place.
KYIV_IX_MARKERS = ("ix.net.ua", "dtel-ix", "ua-ix", "giganet")

_HOP_RE = re.compile(r"^\s*(\d+)\??:?\s+(.*)$")
_RTT_RE = re.compile(r"<?(\d+(?:\.\d+)?)\s*(?:ms|мс)\b", re.IGNORECASE)
_IPV4_RE = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_IPV6_RE = re.compile(r"\b([0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7})\b")
_NAME_RE = re.compile(r"\b([A-Za-z0-9_][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*\.[A-Za-z]{2,})\b")

Runner = Callable[[List[str], float], str]


@dataclass
class Hop:
    """One line of traceroute output (several probes merged)."""

    number: int
    host: str = ""
    ip: str = ""
    rtts: List[float] = field(default_factory=list)

    @property
    def best(self) -> Optional[float]:
        return min(self.rtts) if self.rtts else None


def parse_trace(text: str) -> List[Hop]:
    """Parse Linux traceroute, tracepath and Windows tracert output (any language)."""
    hops: Dict[int, Hop] = {}
    for line in text.splitlines():
        match = _HOP_RE.match(line)
        if not match:
            continue
        number, rest = int(match.group(1)), match.group(2)
        rtts = [float(v) for v in _RTT_RE.findall(rest)]
        without_rtt = _RTT_RE.sub(" ", rest)
        ip_match = _IPV4_RE.search(without_rtt) or _IPV6_RE.search(without_rtt)
        ip = ip_match.group(1) if ip_match else ""
        name_match = _NAME_RE.search(without_rtt.replace(ip, " ") if ip else without_rtt)
        host = name_match.group(1) if name_match else ""
        if host.lower() in ("localhost",) or "[localhost]" in rest.lower():
            continue
        hop = hops.setdefault(number, Hop(number))
        if ip and not hop.ip:
            hop.ip = ip
        if host and not hop.host:
            hop.host = host
        hop.rtts.extend(rtts)
    return [hops[n] for n in sorted(hops)]


def distance_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Great circle distance."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(min(1.0, h)))


def oblasts_within(vantage: Tuple[float, float], max_km: float) -> Set[str]:
    """Oblasts that come within ``max_km`` of the vantage point."""
    return {code for code, centre in OBLAST_CENTRES.items()
            if distance_km(vantage, centre) - OBLAST_REACH_KM.get(code, DEFAULT_REACH_KM)
            <= max_km}


def is_exchange(host: str) -> bool:
    """True for a router at an internet exchange point (traffic is handed over there)."""
    name = host.lower()
    return any(marker in name for marker in KYIV_IX_MARKERS)


def hop_place(gazetteer: Gazetteer, host: str) -> Optional[str]:
    """City key named by a router host name, if any.

    Exchange points are not places of the target: an ``ix.net.ua`` router only shows
    where the traffic was handed to the target's network, so it names nothing.
    """
    name = host.lower().rstrip(".")
    if is_exchange(name):
        return None
    labels = name.split(".")
    if len(labels) >= 2 and labels[-1] == "ua" and labels[-2] in DOMAIN_CITIES:
        return DOMAIN_CITIES[labels[-2]]
    vote = text_vote(gazetteer, [name.replace("-", " ").replace(".", " ")])
    return vote["city"] if vote and vote["city"] else None


def _public(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def find_command(max_hops: int) -> Optional[List[str]]:
    """The traceroute command of this system (without the address), or None."""
    if os.name == "nt":
        return ["tracert", "-h", str(max_hops), "-w", "500"] if shutil.which("tracert") \
            else None
    if shutil.which("traceroute"):
        return ["traceroute", "-q", "3", "-w", "1", "-m", str(max_hops)]
    if shutil.which("tracepath"):
        return ["tracepath", "-m", str(max_hops)]
    return None


def system_runner(command: List[str], timeout: float) -> str:
    """Run the command; on timeout return what it printed so far."""
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, timeout=timeout, **kwargs)
        out = proc.stdout
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or b""
    return out.decode("utf-8", errors="replace") if isinstance(out, bytes) else str(out or "")


class TracerouteSource(Source):
    """Runs one trace per address; gives a distance constraint and a modest vote."""

    name = TRACEROUTE
    can_give_up = False

    def __init__(self, *args, runner: Optional[Runner] = None,
                 command: Optional[List[str]] = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.runner: Runner = runner or system_runner
        self.command = command if command is not None \
            else find_command(self.settings.traceroute_max_hops)
        self.vantage = self._vantage()
        self._owners: Dict[str, Optional[Dict[str, Optional[str]]]] = {}

    def owner_place(self, ip: str) -> Optional[Dict[str, Optional[str]]]:
        """Place named by the RIPE inetnum / organisation of the network owning ``ip``."""
        if ip in self._owners:
            return self._owners[ip]
        vote = None
        try:
            found = search_objects(self.http.get_json(search_url(ip)))
        except HttpError:
            found = {}
        inetnums = sorted(found.get("inetnum", []) + found.get("inet6num", []),
                          key=lambda a: _range_size(a) or 1 << 130)
        if inetnums:
            inetnum = inetnums[0]
            handle = (inetnum.get("org") or [""])[0].upper()
            orgs = [o for o in found.get("organisation", [])
                    if (o.get("organisation") or [""])[0].upper() == handle]
            tiers = [[inetnum, ("netname", "descr", "address", "city")],
                     [orgs[0] if orgs else {}, ("address", "org-name")]]
            for attrs, fields in tiers:
                texts = [" ".join(attrs.get(f, [])) for f in fields]
                vote = text_vote(self.gazetteer, [t for t in texts if t])
                if vote:
                    vote = dict(vote, netname=(inetnum.get("netname") or [""])[0])
                    break
        self._owners[ip] = vote
        return vote

    def _vantage(self) -> Optional[Tuple[float, float]]:
        raw = (self.settings.traceroute_vantage or "").strip()
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) == 2:
            try:
                return float(parts[0]), float(parts[1])
            except ValueError:
                pass
        city = self.gazetteer.find_city(raw)
        code = self.gazetteer.city_oblast(city) if city else self.gazetteer.find_region(None, raw)
        if city == "kyiv":
            code = "UA-30"
        return OBLAST_CENTRES.get(code or "")

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        if not self.command:
            result.summary = "немає програми traceroute"
            return
        text = self.runner(self.command + [ctx.ip], self.settings.traceroute_timeout)
        hops = parse_trace(text)
        result.raw = {"output": text}
        if not hops:
            result.summary = "немає відповіді"
            return
        target = next((h for h in hops if h.ip == ctx.ip and h.best is not None), None)
        others = [h for h in hops if h is not target and h.best is not None]
        baseline = min((h.best for h in others), default=0.0)  # type: ignore[type-var]
        if self.settings.traceroute_baseline_ms > 0:
            baseline = self.settings.traceroute_baseline_ms
        parts: List[str] = []

        if target is not None and target.best is not None:
            excess = max(0.0, target.best - baseline)
            max_km = excess * self.settings.traceroute_km_per_ms + SLACK_KM
            result.info.update({"target_ms": target.best, "baseline_ms": baseline,
                                "excess_ms": round(excess, 2), "max_km": round(max_km)})
            if self.vantage is not None:
                allowed = oblasts_within(self.vantage, max_km)
                if len(allowed) < len(OBLAST_CENTRES):
                    result.info["allowed_oblasts"] = sorted(allowed)
                parts.append(f"≤{round(max_km)} км")
            near = [h for h in others if h.number < target.number
                    and target.best - (h.best or 0) <= NEAR_TARGET_MS]
        else:
            result.info["target_ms"] = None
            parts.append("ціль не відповіла")
            near = others[-2:]

        # Routers up to the exchange point belong to our own side of the path.
        exchange = max((h.number for h in hops if h.host and is_exchange(h.host)), default=0)
        if exchange:
            result.info["exchange_hop"] = exchange
            parts.append("обмін у Києві")
        if exchange:
            # everything after the exchange point is on the target's side
            end = target.number if target is not None else max(h.number for h in hops) + 1
            near = [h for h in others if exchange < h.number < end]
        lookups = 0
        for hop in sorted(near, key=lambda h: -h.number):
            city = hop_place(self.gazetteer, hop.host) if hop.host else None
            oblast = self.gazetteer.city_oblast(city) if city else None
            details = f"вузол {hop.number}: {hop.host}"
            if city or oblast:
                label = self.gazetteer.city_name(city) if city else None
                result.observations.append(self.observation(
                    oblast, city, details=details, city_label=label))
                result.info["hop"] = details
                parts.append(f"шлях: {label or self.gazetteer.region_name(oblast)}")
                break
            if hop.ip and _public(hop.ip) and lookups < MAX_OWNER_LOOKUPS:
                lookups += 1
                owner = self.owner_place(hop.ip)
                if owner and (owner["city"] or owner["oblast"]):
                    label = self.gazetteer.city_name(owner["city"]) if owner["city"] else None
                    details = f"вузол {hop.number}: {hop.ip}, мережа {owner['netname']}"
                    result.observations.append(Observation(
                        source=TRACEROUTE_NET, oblast_code=owner["oblast"],
                        city_key=owner["city"],
                        reliability_oblast=self.settings.r(TRACEROUTE, "oblast") * OWNER_FACTOR,
                        reliability_city=self.settings.r(TRACEROUTE, "city") * OWNER_FACTOR,
                        details=details, city_label=label))
                    result.info["hop_owner"] = details
                    parts.append("власник вузла: "
                                 f"{label or self.gazetteer.region_name(owner['oblast'])}")
                    break
        result.summary = ", ".join(parts) or "—"
