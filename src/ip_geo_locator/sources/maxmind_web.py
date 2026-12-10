"""MaxMind GeoLite City web service (free account, HTTP Basic Auth, 1000 queries/day)."""

from __future__ import annotations

from ip_geo_locator.http import AUTH, NOT_FOUND, HttpError
from ip_geo_locator.models import MAXMIND, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

URL = "https://geolite.info/geoip/v2.1/city/{ip}"

ERROR_TEXT = {
    "AUTHORIZATION_INVALID": "неправильний Account ID або License Key",
    "LICENSE_KEY_REQUIRED": "немає License Key",
    "ACCOUNT_ID_REQUIRED": "немає Account ID",
    "INSUFFICIENT_FUNDS": "вичерпано денний ліміт запитів",
    "PERMISSION_REQUIRED": "немає доступу до GeoLite web service",
    "IP_ADDRESS_NOT_FOUND": "адреси немає в базі",
    "IP_ADDRESS_RESERVED": "зарезервована адреса",
}


class MaxMindSource(Source):
    """City, subdivision ISO code, accuracy radius and ASN."""

    name = MAXMIND

    def describe_error(self, exc: HttpError) -> str:
        body = exc.json_body() or {}
        code = str(body.get("code") or "")
        if code in ERROR_TEXT:
            return ERROR_TEXT[code]
        if exc.kind == AUTH:
            return "неправильний ключ або вичерпано ліміт"
        if exc.kind == NOT_FOUND:
            return "адреси немає в базі"
        return exc.user_text

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        auth = (self.settings.maxmind_account_id, self.settings.maxmind_license_key)
        data = self.http.get_json(URL.format(ip=ctx.ip), auth=auth)
        result.raw = data
        if not isinstance(data, dict):
            result.error = "незрозуміла відповідь"
            result.notes.append(f"{self.label}: {result.error}")
            return
        traits = data.get("traits") or {}
        result.info["asn"] = traits.get("autonomous_system_number")
        result.info["provider"] = traits.get("autonomous_system_organization") or ""
        country = str((data.get("country") or {}).get("iso_code") or "")
        if country != "UA":
            sub = (data.get("subdivisions") or [{}])[0]
            self.outside_ukraine(
                result, country, (sub.get("names") or {}).get("en"),
                ((data.get("city") or {}).get("names") or {}).get("en"))
            return
        subdivisions = data.get("subdivisions") or []
        sub = subdivisions[0] if subdivisions else {}
        oblast = self.gazetteer.find_region(
            (sub.get("names") or {}).get("en"), sub.get("iso_code"))
        city_name = ((data.get("city") or {}).get("names") or {}).get("en")
        city_key, label = self.gazetteer.city_key_or_unknown(city_name)
        radius = (data.get("location") or {}).get("accuracy_radius")
        radius = int(radius) if isinstance(radius, (int, float)) else None
        result.info["accuracy_radius_km"] = radius
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{sub.get('iso_code', '')} / {city_name or ''}",
            city_label=label or None, accuracy_radius_km=radius))
        summary = label or self.gazetteer.region_name(oblast)
        if radius is not None and city_key:
            summary += f" (r={radius} км)"
        result.summary = summary
