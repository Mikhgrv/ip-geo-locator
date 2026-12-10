"""Probability model: naive Bayes with a symmetric error per source (see docs/METHOD.md)."""

from __future__ import annotations

import dataclasses

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ip_geo_locator.models import (
    DECIDERS, GEO_SERVICES, GEOFEED as GEOFEED_SRC, PTR, SHODAN, TRACEROUTE, TRACEROUTE_NET,
    WHOIS as WHOIS_SRC, Candidate,
    LevelEstimate, Observation,
)
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.sources.territory import MAX_SPREAD, OUTSIDE_FACTOR

OBLAST_COUNT = 27

#: Sources whose reliability is reduced for mobile networks.
MOBILE_AFFECTED = set(GEO_SERVICES) | {PTR}
MOBILE_CITY_FACTOR = 0.3
MOBILE_OBLAST_FACTOR = 0.6

_EPS = 1e-9

#: Kyiv city and Kyiv oblast form one agglomeration: geolocation databases usually
#: call any address there "Kyiv". A geolocation service's vote for Kyiv therefore
#: also counts a little for the suburbs (settlements of Kyiv oblast), and a vote for
#: Kyiv city a little for Kyiv oblast. See docs/METHOD.md.
KYIV_CITY_KEY = "kyiv"
KYIV_CITY_CODE = "UA-30"
KYIV_OBLAST_CODE = "UA-32"
SUBURB_CITY_FACTOR = 0.03
SUBURB_OBLAST_FACTOR = 0.2
#: Geolocation databases often put regional Ukrainian networks into Kyiv (the ISP's
#: registration, an upstream in Kyiv, or simply the capital as a fallback). When a
#: registry source (whois, geofeed, PTR) names an oblast outside the Kyiv agglomeration,
#: the databases' votes for the oblast "Kyiv city" are multiplied by this factor and
#: their votes for the city Kyiv are ignored.
KYIV_FALLBACK_FACTOR = 0.15
REGISTRY_SOURCES = (GEOFEED_SRC, WHOIS_SRC, PTR, TRACEROUTE_NET)
#: What the operator *declares* (registry data) and what the network *shows*
#: (the traceroute path).
DECLARED_SOURCES = REGISTRY_SOURCES
OBSERVED_SOURCES = (TRACEROUTE,)
#: Sources that can tell that a database "Kyiv" is only a fallback. Shodan's own
#: (commercial) geolocation is independent of the free databases and the registry.
REGIONAL_SOURCES = DECLARED_SOURCES + OBSERVED_SOURCES + (SHODAN,)
#: Geofeed trust when it says Kyiv but whois or the observed path name another oblast:
#: a geofeed with "Kyiv" for every prefix is often just the operator's default.
GEOFEED_CONFLICT_FACTOR = 0.6
#: No single source is decisive: without an observed path that agrees, the best
#: candidate is capped here and the rest goes to "other".
CAP_DECLARED_ONLY = 0.95
CAP_WITH_OBSERVED = 0.99


#: Oblast centres and the biggest cities. Databases fall back to these when they do
#: not know better, so a smaller settlement named by a source is more telling.
LARGE_CITIES = frozenset({
    "kyiv", "vinnytsia", "lutsk", "luhansk", "dnipro", "donetsk", "zhytomyr", "uzhhorod",
    "zaporizhzhia", "ivano-frankivsk", "kropyvnytskyi", "sevastopol", "simferopol", "lviv",
    "mykolaiv", "odesa", "poltava", "rivne", "sumy", "ternopil", "kharkiv", "kherson",
    "khmelnytskyi", "cherkasy", "chernihiv", "chernivtsi", "kryvyi-rih", "mariupol",
})
#: Upper limit of a city reliability after the small-place boost.
SMALL_PLACE_MAX_R = 0.9


@dataclass
class ModelParams:
    """Model settings taken from the [model] section."""

    correction_percent: float = 10.0
    city_count: int = 460
    small_place_factor: float = 1.5
    shodan_decisive: bool = False


@dataclass
class Vote:
    """One effective vote on one level."""

    source: str
    value: str
    r: float
    exponent: float = 1.0


def radius_factor(radius_km: Optional[int]) -> Optional[float]:
    """Multiplier for a city vote given MaxMind's accuracy radius; None drops the vote."""
    if radius_km is None or radius_km <= 25:
        return 1.0
    if radius_km <= 100:
        return 0.85
    if radius_km <= 500:
        return 0.6
    return None


def geofeed_conflict(observations: List[Observation]) -> Optional[Tuple[str, str]]:
    """``(geofeed oblast, other oblast)`` when the geofeed says Kyiv and whois or the
    traceroute path name another oblast."""
    kyiv = (KYIV_CITY_CODE, KYIV_OBLAST_CODE)
    feed = next((o.oblast_code for o in observations
                 if o.source == GEOFEED_SRC and o.oblast_code in kyiv), None)
    other = next((o.oblast_code for o in observations
                  if o.source in (WHOIS_SRC, TRACEROUTE, SHODAN) and o.oblast_code
                  and o.oblast_code not in kyiv), None)
    return (feed, other) if feed and other else None


def effective_votes(observations: List[Observation], params: ModelParams,
                    mobile: bool) -> Tuple[List[Vote], List[Vote], List[Dict[str, Any]]]:
    """Apply every correction to the base reliabilities.

    Returns ``(oblast_votes, city_votes, debug_rows)``.
    """
    correction = 1.0 - params.correction_percent / 100.0
    geo_sources = {o.source for o in observations if o.source in GEO_SERVICES}
    m = len(geo_sources)
    geo_exponent = 1.0 / math.sqrt(m) if m > 1 else 1.0

    # No source decides alone: any declared or observed place outside the Kyiv
    # agglomeration makes the databases' "Kyiv" look like their usual fallback.
    regional = any(o.source in REGIONAL_SOURCES and o.oblast_code
                   and o.oblast_code not in (KYIV_CITY_CODE, KYIV_OBLAST_CODE)
                   for o in observations)
    # A geofeed that says Kyiv while the registry address is elsewhere may be the
    # operator's lazy default: trust it less, and let the report show the conflict.
    conflict = geofeed_conflict(observations)
    oblast_votes: List[Vote] = []
    city_votes: List[Vote] = []
    debug: List[Dict[str, Any]] = []
    for obs in observations:
        r_obl = obs.reliability_oblast * correction
        r_city = obs.reliability_city * correction
        kyiv_fallback = regional and obs.source in GEO_SERVICES and (
            obs.oblast_code == KYIV_CITY_CODE or obs.city_key == KYIV_CITY_KEY)
        if kyiv_fallback:
            if obs.oblast_code == KYIV_CITY_CODE:
                r_obl *= KYIV_FALLBACK_FACTOR
            if obs.city_key == KYIV_CITY_KEY:
                r_city *= KYIV_FALLBACK_FACTOR
        if conflict and obs.source == GEOFEED_SRC:
            r_obl *= GEOFEED_CONFLICT_FACTOR
            r_city *= GEOFEED_CONFLICT_FACTOR
        if mobile and obs.source in MOBILE_AFFECTED:
            r_obl *= MOBILE_OBLAST_FACTOR
            r_city *= MOBILE_CITY_FACTOR
        small = bool(obs.city_key) and obs.city_key not in LARGE_CITIES
        if small and r_city > 0 and params.small_place_factor != 1.0:
            r_city = min(SMALL_PLACE_MAX_R, r_city * params.small_place_factor)
        factor = radius_factor(obs.accuracy_radius_km)
        city_key = obs.city_key
        if factor is None:
            city_key = None
        else:
            r_city *= factor
        exponent = geo_exponent if obs.source in GEO_SERVICES else 1.0
        if obs.oblast_code and r_obl > 0:
            oblast_votes.append(Vote(obs.source, obs.oblast_code, r_obl, exponent))
        if city_key and r_city > 0:
            city_votes.append(Vote(obs.source, city_key, r_city, exponent))
        debug.append({
            "source": obs.source,
            "oblast": obs.oblast_code,
            "city": city_key,
            "r_oblast": round(r_obl, 6),
            "r_city": round(r_city, 6) if city_key else None,
            "exponent": round(exponent, 6),
            "city_dropped_by_radius": factor is None and obs.city_key is not None,
            "kyiv_fallback": kyiv_fallback,
            "small_place": small,
            "geofeed_conflict": conflict and obs.source == GEOFEED_SRC,
        })
    return oblast_votes, city_votes, debug


def combine(votes: List[Vote], k: int, penalty: Optional[Dict[str, float]] = None,
            other_penalty: float = 1.0,
            affinity: Optional[Callable[[Vote, str], float]] = None
            ) -> Tuple[Dict[str, float], float, Dict[str, Any]]:
    """Combine votes over ``k`` possible values.

    ``penalty`` multiplies the likelihood of named candidates (territory);
    ``other_penalty`` is the average multiplier of the values nobody named.
    ``affinity(vote, candidate)`` may return a share ``a`` > 0 when a vote for one
    value is also weak evidence for a nearby candidate: the factor is then
    ``max(miss, a·r)`` instead of ``miss``.
    Returns ``(probabilities, other_probability, debug)``; they sum to 1.
    """
    named = []
    for vote in votes:
        if vote.value not in named:
            named.append(vote.value)
    n = len(named)
    k = max(k, n + 1)

    def miss(vote: Vote) -> float:
        r = min(max(vote.r, _EPS), 1.0 - _EPS)
        return ((1.0 - r) / (k - 1)) ** vote.exponent

    def hit(vote: Vote) -> float:
        r = min(max(vote.r, _EPS), 1.0 - _EPS)
        return r ** vote.exponent

    def near(vote: Vote, cand: str) -> float:
        share = affinity(vote, cand) if affinity else 0.0
        if share <= 0:
            return miss(vote)
        r = min(max(vote.r, _EPS), 1.0 - _EPS)
        return max(miss(vote), (share * r) ** vote.exponent)

    likelihood: Dict[str, float] = {}
    for cand in named:
        value = 1.0
        for vote in votes:
            value *= hit(vote) if vote.value == cand else near(vote, cand)
        if penalty and cand in penalty:
            value *= penalty[cand]
        likelihood[cand] = value
    per_other = 1.0
    for vote in votes:
        per_other *= miss(vote)
    other = (k - n) * per_other * other_penalty
    total = sum(likelihood.values()) + other
    if total <= 0:
        return {}, 1.0, {"k": k}
    probs = {c: v / total for c, v in likelihood.items()}
    return probs, other / total, {"k": k, "n": n, "raw_other": other, "raw": likelihood}


def cap_best(probs: Dict[str, float], other: float, votes: List[Vote]
             ) -> Tuple[Dict[str, float], float]:
    """Keep the best candidate below the cap; the excess goes to "other"."""
    if not probs:
        return probs, other
    best = max(probs, key=probs.get)  # type: ignore[arg-type]
    observed = any(v.source in OBSERVED_SOURCES and v.value == best for v in votes)
    cap = CAP_WITH_OBSERVED if observed else CAP_DECLARED_ONLY
    if probs[best] <= cap:
        return probs, other
    excess = probs[best] - cap
    probs = dict(probs)
    probs[best] = cap
    return probs, other + excess


def cities_within_oblasts(votes: List[Vote], oblast: LevelEstimate, gazetteer: Gazetteer,
                          known_oblast: Dict[str, str], city_count: int
                          ) -> Tuple[Dict[str, float], float]:
    """City distribution nested in the oblast level.

    ``P(city) = P(its oblast) · P(city | oblast)``. ``P(city | oblast)`` is computed
    only from the city votes inside that oblast (about ``city_count / 27`` places to
    choose from), so a Kyiv vote cannot push Zaporizhzhia below Kyiv when the oblast
    level prefers Zaporizhzhia oblast. Kyiv city is the whole of its "oblast".
    Cities of unknown oblast share the oblast level's "other".
    """
    obl = {c.key: c.probability for c in oblast.candidates}
    groups: Dict[Optional[str], List[Vote]] = {}
    for vote in votes:
        code = gazetteer.city_oblast(vote.value) or known_oblast.get(vote.value)
        groups.setdefault(code if code in obl else None, []).append(vote)
    per_oblast = max(2, round(city_count / OBLAST_COUNT))
    result: Dict[str, float] = {}
    for code, group in groups.items():
        mass = obl[code] if code is not None else oblast.other
        if mass <= 0:
            continue
        if code == KYIV_CITY_CODE and {v.value for v in group} == {KYIV_CITY_KEY}:
            result[KYIV_CITY_KEY] = mass
            continue
        inside, _, _ = combine(group, per_oblast if code is not None else city_count)
        for key, prob in inside.items():
            result[key] = result.get(key, 0.0) + mass * prob
    return result, max(0.0, 1.0 - sum(result.values()))


def decider(observations: List[Observation]) -> Optional[Observation]:
    """The observation that decides: Shodan, else a scanner, else the /24 neighbours."""
    for name in DECIDERS:
        found = next((o for o in observations if o.source == name
                      and (o.oblast_code or o.city_key)), None)
        if found is not None:
            return found
    return None


def shodan_split(observations: List[Observation], gazetteer: Gazetteer
                 ) -> Tuple[List[Observation], List[Observation]]:
    """``(kept, overruled)`` when a decider (Shodan first) names a place.

    Kept are the decider and every source that agrees with its oblast; the others
    are overruled. When the decider says just "Kyiv", sources naming a place in
    Kyiv oblast are kept too (the scanners often put the suburbs in Kyiv). When it
    names a place in Kyiv oblast (Ukrainka, Obukhiv), the "Kyiv" of the other
    sources is overruled, otherwise it would outvote the decider.
    """
    chosen = decider(observations)
    if chosen is None:
        return observations, []
    if not chosen.oblast_code and chosen.city_key:
        # a village missing from our list: another source may know its oblast
        known = next((o.oblast_code for o in observations
                      if o is not chosen and o.city_key == chosen.city_key
                      and o.oblast_code), None)
        if known:
            updated = dataclasses.replace(chosen, oblast_code=known)
            observations = [updated if o is chosen else o for o in observations]
            chosen = updated
    if not chosen.oblast_code:
        # a place we cannot put in an oblast: the others do not decide either, so the
        # oblast stays unknown and the place is shown as a hint
        kept = [o for o in observations if o is chosen or o.city_key == chosen.city_key]
        return kept, [o for o in observations if all(o is not k for k in kept)]
    if chosen.oblast_code == KYIV_CITY_CODE:
        area = {KYIV_CITY_CODE, KYIV_OBLAST_CODE}
    else:
        area = {chosen.oblast_code}
    kept, overruled = [], []
    for obs in observations:
        code = obs.oblast_code or gazetteer.city_oblast(obs.city_key)
        (kept if obs is chosen or code is None or code in area else overruled).append(obs)
    return kept, overruled


def score(observations: List[Observation], gazetteer: Gazetteer, params: ModelParams,
          mobile: bool = False, allowed_oblasts: Optional[Set[str]] = None
          ) -> Tuple[LevelEstimate, LevelEstimate, List[Dict[str, Any]]]:
    """Compute the oblast and city distributions for one address."""
    if params.shodan_decisive:
        observations = shodan_split(observations, gazetteer)[0]
    oblast_votes, city_votes, debug = effective_votes(observations, params, mobile)

    # Oblast level
    penalty: Optional[Dict[str, float]] = None
    other_penalty = 1.0
    if allowed_oblasts:
        named = {v.value for v in oblast_votes}
        penalty = {c: OUTSIDE_FACTOR for c in named if c not in allowed_oblasts}
        unvoted = OBLAST_COUNT - len(named)
        if unvoted > 0:
            inside = len(set(allowed_oblasts) - named)
            other_penalty = (inside + OUTSIDE_FACTOR * (unvoted - inside)) / unvoted
    def oblast_affinity(vote: Vote, cand: str) -> float:
        if vote.source in GEO_SERVICES and vote.value == KYIV_CITY_CODE \
                and cand == KYIV_OBLAST_CODE:
            return SUBURB_OBLAST_FACTOR
        return 0.0

    def city_affinity(vote: Vote, cand: str) -> float:
        if vote.source in GEO_SERVICES and vote.value == KYIV_CITY_KEY \
                and gazetteer.city_oblast(cand) == KYIV_OBLAST_CODE:
            return SUBURB_CITY_FACTOR
        return 0.0

    probs, other, dbg = combine(oblast_votes, OBLAST_COUNT, penalty, other_penalty,
                                oblast_affinity)
    if allowed_oblasts and other > 0:
        # outside the territory has no mass left, so "other" is the allowed oblasts
        # nobody named; with few of them, show them by name
        unnamed = sorted(set(allowed_oblasts) - set(probs))
        if 0 < len(unnamed) <= MAX_SPREAD:
            probs = dict(probs)
            for code in unnamed:
                probs[code] = other / len(unnamed)
            other = 0.0
    probs, other = cap_best(probs, other, oblast_votes)
    oblast = LevelEstimate(observed=bool(oblast_votes) or bool(probs), other=other, debug=dbg)
    oblast.candidates = sorted(
        (Candidate(c, gazetteer.region_name(c), p, c) for c, p in probs.items() if p > 0),
        key=lambda cand: -cand.probability)

    # City level
    # villages missing from the dictionary keep the oblast their source gave
    unknown_oblast = {o.city_key: o.oblast_code for o in observations
                      if o.city_key and o.oblast_code and o.city_key.startswith("?")}
    city_penalty: Optional[Dict[str, float]] = None
    if allowed_oblasts:
        city_penalty = {}
        for vote in city_votes:
            code = gazetteer.city_oblast(vote.value)
            if code and code not in allowed_oblasts:
                city_penalty[vote.value] = OUTSIDE_FACTOR
    probs, other, dbg = combine(city_votes, params.city_count, city_penalty,
                                affinity=city_affinity)
    if oblast.observed:
        probs, other = cities_within_oblasts(city_votes, oblast, gazetteer, unknown_oblast,
                                             params.city_count)
    probs, other = cap_best(probs, other, city_votes)
    labels = {o.city_key: o.city_label for o in observations if o.city_key and o.city_label}
    city = LevelEstimate(observed=bool(city_votes), other=other, debug=dbg)
    city.candidates = sorted(
        (Candidate(c, gazetteer.city_name(c) if not c.startswith("?") else labels.get(c, c[1:]),
                   p, gazetteer.city_oblast(c) or unknown_oblast.get(c))
         for c, p in probs.items() if p > 0),
        key=lambda cand: -cand.probability)
    return oblast, city, debug


def rounded_variants(level: LevelEstimate, top: int) -> List[Tuple[str, int]]:
    """Top ``top`` variants plus "інше" as whole percents that sum to exactly 100."""
    if not level.observed:
        return []
    shown = level.candidates[:top]
    rest = level.other + sum(c.probability for c in level.candidates[top:])
    items = [(c.label, c.probability * 100.0) for c in shown] + [("інше", rest * 100.0)]
    floors = [int(math.floor(v)) for _, v in items]
    remainder = 100 - sum(floors)
    order = sorted(range(len(items)), key=lambda i: -(items[i][1] - floors[i]))
    for i in order[:remainder]:
        floors[i] += 1
    return [(items[i][0], floors[i]) for i in range(len(items))]
