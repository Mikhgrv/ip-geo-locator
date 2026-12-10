"""Shared processing pipeline for the CLI and the GUI."""

from __future__ import annotations

import datetime as _dt
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

from ip_geo_locator import report
from ip_geo_locator.config import Settings
from ip_geo_locator.http import NETWORK, HttpClient
from ip_geo_locator.input_reader import InputEntry, read_input
from ip_geo_locator.models import (
    FREEIPAPI, GEO_SERVICES, IP_API, MAXMIND, NETWORK_FIXED, NETWORK_HOSTING, NETWORK_MOBILE,
    NETWORK_UNKNOWN, PTR, RIPESTAT, SHODAN, WHOIS, SOURCE_LABELS, STATUS_INVALID, STATUS_PRIVATE, IpResult,
    SourceResult,
)
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.scoring import (
    KYIV_CITY_CODE, KYIV_OBLAST_CODE, REGISTRY_SOURCES, ModelParams, score, shodan_split,
)
from ip_geo_locator.sources import LookupContext, Source, build_sources
from ip_geo_locator.sources.territory import Territory

LOG = logging.getLogger(__name__)

#: Geo databases often put a Ukrainian address in Kyiv when they do not know better.
KYIV_ONLY_GEO_NOTE = "Київ лише за геобазами: реєстр RIPE місто не вказує"

#: progress(done, total, current_ip)
ProgressCallback = Callable[[int, int, str], None]


@dataclass
class RunOutcome:
    """What a run produced."""

    results: List[IpResult] = field(default_factory=list)
    output_dir: Optional[Path] = None
    files: Dict[str, Path] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    stopped: bool = False
    started: str = ""
    summary: Dict[str, object] = field(default_factory=dict)


class Processor:
    """Looks up and scores single entries. Holds no global state."""

    def __init__(self, settings: Settings, gazetteer: Gazetteer, sources: List[Source],
                 territory: Territory) -> None:
        self.settings = settings
        self.gazetteer = gazetteer
        self.sources = sources
        self.territory = territory
        self.params = ModelParams(settings.correction_percent, settings.city_count,
                                  settings.small_place_factor, settings.shodan_decisive)

    def process(self, entry: InputEntry) -> IpResult:
        """Return the result row for one input entry."""
        result = IpResult(line_no=entry.line_no, original=entry.original, ip=entry.display)
        if entry.network is None:
            result.status = STATUS_INVALID
            result.notes.append(entry.error or f"рядок {entry.line_no}: некоректний запис")
            return result
        if entry.duplicates:
            word = "рядку" if len(entry.duplicates) == 1 else "рядках"
            result.notes.append(f"також у {word} " + ", ".join(map(str, entry.duplicates)))
        if not entry.is_public:
            result.status = STATUS_PRIVATE
            result.notes.insert(0, "приватна / зарезервована")
            return result
        if entry.is_cidr:
            result.notes.append(f"підмережа: аналізується адреса {entry.address}")

        ctx = LookupContext(ip=str(entry.address))
        for source in self.sources:
            source_result = source.lookup(ctx)
            result.sources.append(source_result)
            result.observations.extend(source_result.observations)
            result.notes.extend(source_result.notes)
        self._fill_network(result)
        self._place_villages(result)

        mobile = result.network_type == NETWORK_MOBILE
        asn_value = int(result.asn[2:]) if result.asn.startswith("AS") else None
        territory = self.territory.allowed(asn_value)
        allowed = combine_constraints(territory, result.sources)
        if territory and any(o.oblast_code and o.oblast_code not in territory
                             for o in result.observations):
            names = ", ".join(self.gazetteer.region_name(c) for c in sorted(territory))
            result.notes.append(f"за файлом територій {result.asn} працює лише в: {names}")
        result.oblast, result.city, result.effective = score(
            result.observations, self.gazetteer, self.params, mobile=mobile,
            allowed_oblasts=allowed)
        overruled = shodan_split(result.observations, self.gazetteer)[1] \
            if self.params.shodan_decisive else []
        if overruled:
            groups: Dict[str, List[str]] = {}
            for obs in overruled:
                name = self.gazetteer.region_name(
                    obs.oblast_code or self.gazetteer.city_oblast(obs.city_key))
                label = SOURCE_LABELS.get(obs.source, obs.source)
                if label not in groups.setdefault(name, []):
                    groups[name].append(label)
            others = "; ".join(f"{k} — {', '.join(v)}" for k, v in groups.items())
            result.notes.append(f"вирішує Shodan; інші джерела: {others}")
        else:
            disagreement = disagreement_note(result, self.gazetteer)
            if disagreement:
                result.notes.append(disagreement)
            shodan = next((o for o in result.observations if o.source == SHODAN), None)
            if shodan is not None and self.params.shodan_decisive and not disagreement:
                place = shodan.city_label or self.gazetteer.city_name(shodan.city_key) \
                    or self.gazetteer.region_name(shodan.oblast_code)
                result.notes.append(f"Shodan: {place}")
        if not result.observations:
            result.notes.append("жодне джерело не вказало область чи місто")
        best_obl, best_city = result.oblast.best, result.city.best
        if best_obl and best_obl.key == KYIV_CITY_CODE and not any(
                o.source in REGISTRY_SOURCES and (o.oblast_code or o.city_key)
                for o in result.observations):
            result.notes.append(KYIV_ONLY_GEO_NOTE)
        if best_obl and best_city and best_city.oblast_code \
                and best_city.oblast_code != best_obl.key:
            result.notes.append("суперечність між рівнями")
        return result

    def _place_villages(self, result: IpResult) -> None:
        """Give an oblast to places missing from our list, from the GeoNames file."""
        named = {o.oblast_code for o in result.observations if o.oblast_code}
        for obs in result.observations:
            if obs.oblast_code or not obs.city_key or not obs.city_key.startswith("?"):
                continue
            found = self.gazetteer.extra_place(obs.city_label or obs.city_key[1:], named)
            if found:
                obs.oblast_code, label = found
                obs.city_label = label
                obs.details = f"{obs.details} (GeoNames)".strip()

    def _fill_network(self, result: IpResult) -> None:
        by_name: Dict[str, SourceResult] = {s.source: s for s in result.sources}
        ripe = by_name.get(RIPESTAT)
        if ripe and ripe.responded:
            result.prefix = str(ripe.info.get("prefix") or "")
            result.inetnum = str(ripe.info.get("inetnum") or "")
        for name in (RIPESTAT, MAXMIND, IP_API, FREEIPAPI):
            src = by_name.get(name)
            if src is None or not src.responded:
                continue
            if not result.asn and src.info.get("asn"):
                result.asn = f"AS{src.info['asn']}"
            if not result.provider and src.info.get("provider"):
                result.provider = str(src.info["provider"])
        asn = int(result.asn[2:]) if result.asn.startswith("AS") else None
        ip_api = by_name.get(IP_API)
        mobile_flag = bool(ip_api and ip_api.info.get("mobile"))
        if (asn is not None and asn in self.settings.mobile_asns) or mobile_flag:
            result.network_type = NETWORK_MOBILE
            result.notes.insert(0, "мобільний оператор")
        elif ip_api and ip_api.info.get("hosting"):
            result.network_type = NETWORK_HOSTING
        elif ip_api and ip_api.responded and "mobile" in ip_api.info:
            result.network_type = NETWORK_FIXED
        else:
            result.network_type = NETWORK_UNKNOWN


#: Both of the two leading oblasts must have at least this probability for a note.
DISAGREEMENT_MIN = 0.05


def disagreement_note(result: IpResult, gazetteer: Gazetteer) -> Optional[str]:
    """"джерела розходяться: <oblast> — <sources>; <oblast> — <sources>" or None."""
    cands = result.oblast.candidates
    if len(cands) < 2:
        return None

    def group(code: Optional[str]) -> Optional[str]:
        return KYIV_CITY_CODE if code == KYIV_OBLAST_CODE else code

    def backers(code: str) -> List[str]:
        names: List[str] = []
        for obs in result.observations:
            label = SOURCE_LABELS.get(obs.source, obs.source)
            if group(obs.oblast_code) == group(code) and label not in names:
                names.append(label)
        return names

    best = cands[0]
    # The strongest other place that is either likely or named by the registry or
    # the path: a disagreement is shown even when the model gives it little weight.
    second = next((c for c in cands[1:] if group(c.key) != group(best.key) and (
        c.probability >= DISAGREEMENT_MIN or any(
            o.source not in GEO_SERVICES and group(o.oblast_code) == group(c.key)
            for o in result.observations))), None)
    if second is None or not backers(best.key) or not backers(second.key):
        return None
    parts = [f"{gazetteer.region_name(c.key)} {round(c.probability * 100)}% — "
             f"{', '.join(backers(c.key))}" for c in (best, second)]
    return "джерела розходяться: " + "; ".join(parts)


def combine_constraints(territory: Optional[Set[str]], sources: List[SourceResult]
                        ) -> Optional[Set[str]]:
    """Operator territory and the traceroute distance bound, intersected when both exist."""
    trace = next((set(s.info["allowed_oblasts"]) for s in sources
                  if s.info.get("allowed_oblasts")), None)
    if territory and trace:
        return (territory & trace) or trace
    return territory or trace


def make_processor(settings: Settings, http: Optional[HttpClient] = None,
                   sources: Optional[List[Source]] = None) -> Processor:
    """Create a :class:`Processor` with all its dependencies."""
    gazetteer = Gazetteer.load(settings.data_dir)
    client = http or HttpClient(timeout=settings.timeout_seconds)
    if sources is None:
        sources = build_sources(settings, client, gazetteer)
    territory = Territory.load(settings.territory_file)
    return Processor(settings, gazetteer, sources, territory)


def summarize(results: List[IpResult]) -> Dict[str, object]:
    """Statistics for the text report and the console."""
    looked_up = [r for r in results if r.status == "ok"]
    obl = [r.oblast.best.probability for r in looked_up if r.oblast.best]
    city = [r.city.best.probability for r in looked_up if r.city.best]
    errors: Dict[str, int] = {}
    for res in looked_up:
        for src in res.sources:
            if src.error:
                label = SOURCE_LABELS.get(src.source, src.source)
                errors[label] = errors.get(label, 0) + 1
    return {
        "rows": len(results),
        "processed": len(looked_up),
        "private": sum(1 for r in results if r.status == STATUS_PRIVATE),
        "invalid": sum(1 for r in results if r.status == STATUS_INVALID),
        "avg_oblast": sum(obl) / len(obl) if obl else None,
        "avg_city": sum(city) / len(city) if city else None,
        "unknown_oblast": sum(1 for r in looked_up if not r.oblast.best),
        "unknown_city": sum(1 for r in looked_up if not r.city.best),
        "errors": errors,
    }


def offline_suspected(results: List[IpResult]) -> bool:
    """True when every looked-up address got only network errors and no data at all."""
    looked_up = [r for r in results if r.status == "ok" and r.sources]
    if not looked_up:
        return False
    for res in looked_up:
        online = [s for s in res.sources if s.source not in (PTR, WHOIS)]
        if res.observations or not any(s.error_kind == NETWORK for s in online):
            return False
        if any(s.info for s in online if s.error is None):
            return False
    return True


def run(input_path: Path, settings: Settings, http: Optional[HttpClient] = None,
        progress: Optional[ProgressCallback] = None,
        stop_event: Optional[threading.Event] = None,
        sources: Optional[List[Source]] = None,
        on_result: Optional[Callable[[IpResult], None]] = None) -> RunOutcome:
    """Process ``input_path`` and write the reports configured in ``settings``."""
    started = _dt.datetime.now()
    outcome = RunOutcome(started=started.isoformat(timespec="seconds"))
    entries, warnings = read_input(Path(input_path), settings.max_addresses)
    outcome.warnings.extend(warnings)
    processor = make_processor(settings, http, sources)
    total = len(entries)
    for index, entry in enumerate(entries, start=1):
        if stop_event is not None and stop_event.is_set():
            outcome.stopped = True
            outcome.warnings.append(f"Зупинено користувачем після {index - 1} з {total} записів")
            break
        if progress:
            progress(index - 1, total, entry.display)
        result = processor.process(entry)
        outcome.results.append(result)
        if on_result:
            on_result(result)
    if progress and not outcome.stopped:
        progress(total, total, "")
    outcome.summary = summarize(outcome.results)
    if offline_suspected(outcome.results):
        outcome.warnings.append("Жодне онлайн-джерело не відповіло: схоже, немає інтернету "
                                "або сервіси заблоковані")

    out_dir = settings.output_dir / started.strftime("%Y-%m-%d_%H-%M-%S")
    outcome.output_dir = out_dir
    outcome.files = report.write_reports(outcome, settings, processor.gazetteer, out_dir)
    return outcome
