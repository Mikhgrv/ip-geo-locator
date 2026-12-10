"""Find settlement and oblast names in the whois netname / descr / address fields."""

from __future__ import annotations

from typing import Dict, List, Optional

from ip_geo_locator.models import WHOIS, SourceResult
from ip_geo_locator.places import Gazetteer, TextMatch
from ip_geo_locator.sources.base import LookupContext, Source

FIELDS = ("netname", "descr", "address", "city")


def text_vote(gazetteer: Gazetteer, texts: List[str]) -> Optional[Dict[str, Optional[str]]]:
    """Return ``{"oblast", "city", "match"}`` from the first texts that mention a place."""
    city: Optional[TextMatch] = None
    oblast: Optional[TextMatch] = None
    for text in texts:
        for match in gazetteer.find_in_text(text):
            if match.kind == "city" and city is None:
                city = match
            elif match.kind == "oblast" and oblast is None:
                oblast = match
        if city is not None:
            break
    if city is None and oblast is None:
        return None
    city_key = city.key if city else None
    oblast_code = oblast.key if oblast else gazetteer.city_oblast(city_key)
    return {"oblast": oblast_code, "city": city_key,
            "match": (city or oblast).alias}  # type: ignore[union-attr]


#: Where to look, in order, and how much to trust a find there compared with inetnum.
#: Route and organisation texts often describe the ISP's office or the whole network,
#: so they are trusted less. Only the first tier that names a place is used.
TIERS = (
    ("whois", FIELDS, 1.0),
    ("route", ("descr", "remarks"), 0.8),
    ("org", ("address", "org-name", "descr"), 0.6),
    ("autnum", ("descr", "remarks", "as-name"), 0.5),
)
TIER_LABELS = {"whois": "inetnum", "route": "route", "org": "організація",
               "autnum": "aut-num"}


class WhoisTextSource(Source):
    """Uses the whois data that RIPEstat already downloaded (inetnum, route, org, aut-num)."""

    name = WHOIS

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        checked = [TIER_LABELS[key] for key, _f, _x in TIERS if ctx.shared.get(key)]
        result.info["checked"] = ", ".join(checked) or "немає даних"
        result.summary = "місто не вказано"
        for key, fields, factor in TIERS:
            attrs = ctx.shared.get(key) or {}
            texts = [" ".join(attrs.get(field, [])) for field in fields]
            vote = text_vote(self.gazetteer, [t for t in texts if t])
            if vote is None:
                continue
            city_key = vote["city"]
            label = self.gazetteer.city_name(city_key) if city_key else None
            obs = self.observation(
                vote["oblast"], city_key,
                details=f"{TIER_LABELS[key]}: знайдено «{vote['match']}»", city_label=label)
            obs.reliability_oblast *= factor
            obs.reliability_city *= factor
            result.observations.append(obs)
            result.info["tier"] = key
            summary = label or self.gazetteer.region_name(vote["oblast"])
            result.summary = summary if key == "whois" else f"{summary} ({TIER_LABELS[key]})"
            return
