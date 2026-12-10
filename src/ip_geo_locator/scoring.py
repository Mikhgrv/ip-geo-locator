"""Probability model: naive Bayes with a symmetric error per source (see docs/METHOD.md)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ip_geo_locator.models import (
    GEO_SERVICES, GEOFEED as GEOFEED_SRC, PTR, WHOIS as WHOIS_SRC, Candidate, LevelEstimate,
    Observation,
)
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.sources.territory import OUTSIDE_FACTOR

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
REGISTRY_SOURCES = (GEOFEED_SRC, WHOIS_SRC, PTR)


@dataclass
class ModelParams:
    """Model settings taken from the [model] section."""

    correction_percent: float = 10.0
    city_count: int = 460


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


def effective_votes(observations: List[Observation], params: ModelParams,
                    mobile: bool) -> Tuple[List[Vote], List[Vote], List[Dict[str, Any]]]:
    """Apply every correction to the base reliabilities.

    Returns ``(oblast_votes, city_votes, debug_rows)``.
    """
    correction = 1.0 - params.correction_percent / 100.0
    geo_sources = {o.source for o in observations if o.source in GEO_SERVICES}
    m = len(geo_sources)
    geo_exponent = 1.0 / math.sqrt(m) if m > 1 else 1.0

    # The provider's own geofeed decides: when it names a place, whois/PTR texts
    # (often just the office address) do not overrule it.
    geofeed = [o for o in observations if o.source == GEOFEED_SRC and o.oblast_code]
    regional_obs = geofeed or [o for o in observations if o.source in REGISTRY_SOURCES]
    regional = any(o.oblast_code and o.oblast_code not in (KYIV_CITY_CODE, KYIV_OBLAST_CODE)
                   for o in regional_obs)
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
                r_city = 0.0
        if mobile and obs.source in MOBILE_AFFECTED:
            r_obl *= MOBILE_OBLAST_FACTOR
            r_city *= MOBILE_CITY_FACTOR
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


def score(observations: List[Observation], gazetteer: Gazetteer, params: ModelParams,
          mobile: bool = False, allowed_oblasts: Optional[Set[str]] = None
          ) -> Tuple[LevelEstimate, LevelEstimate, List[Dict[str, Any]]]:
    """Compute the oblast and city distributions for one address."""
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
    oblast = LevelEstimate(observed=bool(oblast_votes), other=other, debug=dbg)
    oblast.candidates = sorted(
        (Candidate(c, gazetteer.region_name(c), p, c) for c, p in probs.items()),
        key=lambda cand: -cand.probability)

    # City level
    city_penalty: Optional[Dict[str, float]] = None
    if allowed_oblasts:
        city_penalty = {}
        for vote in city_votes:
            code = gazetteer.city_oblast(vote.value)
            if code and code not in allowed_oblasts:
                city_penalty[vote.value] = OUTSIDE_FACTOR
    probs, other, dbg = combine(city_votes, params.city_count, city_penalty,
                                affinity=city_affinity)
    labels = {o.city_key: o.city_label for o in observations if o.city_key and o.city_label}
    city = LevelEstimate(observed=bool(city_votes), other=other, debug=dbg)
    city.candidates = sorted(
        (Candidate(c, gazetteer.city_name(c) if not c.startswith("?") else labels.get(c, c[1:]),
                   p, gazetteer.city_oblast(c))
         for c, p in probs.items()),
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
