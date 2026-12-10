"""ip-api.com free JSON endpoint (HTTP only, non-commercial use, 45 requests/minute)."""

from __future__ import annotations

from ip_geo_locator.models import IP_API, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

URL = ("http://ip-api.com/json/{ip}?fields=status,message,country,countryCode,region,"
       "regionName,city,isp,org,as,asname,mobile,proxy,hosting,query&lang=en")


class IpApiSource(Source):
    """Region, city, ISP and the mobile / hosting flags."""

    name = IP_API

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        data = self.http.get_json(URL.format(ip=ctx.ip))
        result.raw = data
        if not isinstance(data, dict):
            result.error = "незрозуміла відповідь"
            result.notes.append(f"{self.label}: {result.error}")
            return
        if data.get("status") != "success":
            message = str(data.get("message") or "невідома помилка")
            result.summary = "немає даних"
            result.notes.append(f"{self.label}: {message}")
            return
        result.info["mobile"] = bool(data.get("mobile"))
        result.info["hosting"] = bool(data.get("hosting"))
        result.info["proxy"] = bool(data.get("proxy"))
        result.info["provider"] = data.get("isp") or data.get("org") or ""
        asn_text = str(data.get("as") or "").split(" ")[0].upper().replace("AS", "")
        result.info["asn"] = int(asn_text) if asn_text.isdigit() else None
        country = str(data.get("countryCode") or "")
        if country != "UA":
            self.outside_ukraine(result, country, data.get("regionName"), data.get("city"))
            return
        oblast = self.gazetteer.find_region(data.get("regionName"), data.get("region"))
        city_key, label = self.gazetteer.city_key_or_unknown(data.get("city"))
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{data.get('regionName', '')} / {data.get('city', '')}",
            city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
