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


class WhoisTextSource(Source):
    """Uses the inetnum attributes that RIPEstat already downloaded."""

    name = WHOIS

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        attrs = ctx.shared.get("whois") or {}
        texts = [" ".join(attrs.get(field, [])) for field in FIELDS]
        vote = text_vote(self.gazetteer, [t for t in texts if t])
        if vote is None:
            return
        city_key = vote["city"]
        label = self.gazetteer.city_name(city_key) if city_key else None
        result.observations.append(self.observation(
            vote["oblast"], city_key, details=f"знайдено «{vote['match']}»", city_label=label))
        result.summary = label or self.gazetteer.region_name(vote["oblast"])
