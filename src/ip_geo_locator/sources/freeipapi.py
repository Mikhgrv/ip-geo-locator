"""FreeIPAPI free endpoint (HTTPS, no key, 60 requests/minute)."""

from __future__ import annotations

from ip_geo_locator.models import FREEIPAPI, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

URL = "https://free.freeipapi.com/api/v1/json/{ip}"


class FreeIpApiSource(Source):
    """Region and city by name; region names are mapped via ua_regions.csv aliases."""

    name = FREEIPAPI

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        data = self.http.get_json(URL.format(ip=ctx.ip))
        result.raw = data
        if not isinstance(data, dict):
            result.error = "незрозуміла відповідь"
            result.notes.append(f"{self.label}: {result.error}")
            return
        if data.get("message") and not data.get("countryCode"):
            result.summary = "немає даних"
            result.notes.append(f"{self.label}: {data.get('message')}")
            return
        result.info["provider"] = data.get("asnOrganization") or ""
        asn = str(data.get("asn") or "")
        result.info["asn"] = int(asn) if asn.isdigit() else None
        country = str(data.get("countryCode") or "")
        if country != "UA":
            self.outside_ukraine(result, country, data.get("regionName"),
                                 data.get("cityName"))
            return
        region_code = str(data.get("regionCode") or "")
        oblast = self.gazetteer.find_region(
            data.get("regionName"), region_code if region_code.isdigit() else None)
        city_key, label = self.gazetteer.city_key_or_unknown(data.get("cityName"))
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key,
            details=f"{data.get('regionName', '')} / {data.get('cityName', '')}",
            city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
