"""RIPEstat Data API: BGP prefix, ASN, AS holder and the most specific inetnum."""

from __future__ import annotations

import ipaddress
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import logging
import time

from ip_geo_locator.http import BAD_DATA, NETWORK, TIMEOUT, HttpError
from ip_geo_locator.models import RIPESTAT, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

BASE_URL = "https://stat.ripe.net/data/{call}/data.json"
ORG_URL = "https://rest.db.ripe.net/ripe/organisation/{handle}.json"
SEARCH_URL = "https://rest.db.ripe.net/search.json"
SOURCE_APP = "ip-geo-locator"
SUBALLOCATION = "субвиділення"
#: Pause before the single retry of a call that timed out (seconds).
RETRY_PAUSE = 1.0

LOG = logging.getLogger(__name__)


def ripestat_url(call: str, resource: str) -> str:
    """Build a RIPEstat Data API URL."""
    query = urllib.parse.urlencode({"resource": resource, "sourceapp": SOURCE_APP})
    return BASE_URL.format(call=call) + "?" + query


def _data(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise HttpError(BAD_DATA, "RIPEstat: no 'data' object")
    return payload["data"]


def record_to_attrs(record: List[Dict[str, Any]]) -> Dict[str, List[str]]:
    """Turn a RIPEstat whois record (list of key/value) into ``{key: [values]}``."""
    attrs: Dict[str, List[str]] = {}
    for entry in record:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key", "")).strip().lower()
        value = str(entry.get("value", "")).strip()
        if key:
            attrs.setdefault(key, []).append(value)
    return attrs


def _range_size(attrs: Dict[str, List[str]]) -> Optional[int]:
    """Number of addresses covered by an inetnum / inet6num object."""
    if "inetnum" in attrs:
        value = attrs["inetnum"][0]
        if " - " in value:
            start, end = (part.strip() for part in value.split(" - ", 1))
            try:
                return int(ipaddress.ip_address(end)) - int(ipaddress.ip_address(start)) + 1
            except ValueError:
                return None
        try:
            return ipaddress.ip_network(value, strict=False).num_addresses
        except ValueError:
            return None
    if "inet6num" in attrs:
        try:
            return ipaddress.ip_network(attrs["inet6num"][0], strict=False).num_addresses
        except ValueError:
            return None
    # ARIN style records
    if "cidr" in attrs:
        try:
            return ipaddress.ip_network(attrs["cidr"][0].split(",")[0].strip(),
                                        strict=False).num_addresses
        except ValueError:
            return None
    return None


def most_specific_inetnum(records: List[List[Dict[str, Any]]]) -> Optional[Dict[str, List[str]]]:
    """Pick the smallest inetnum/inet6num object from a RIPEstat whois answer."""
    best: Optional[Tuple[int, Dict[str, List[str]]]] = None
    for record in records or []:
        if not isinstance(record, list):
            continue
        attrs = record_to_attrs(record)
        size = _range_size(attrs)
        if size is None:
            continue
        if best is None or size < best[0]:
            best = (size, attrs)
    return best[1] if best else None


def most_specific_route(irr_records: List[List[Dict[str, Any]]], ip: str
                        ) -> Optional[Dict[str, List[str]]]:
    """The route/route6 object with the longest prefix that contains ``ip``."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    best: Optional[Tuple[int, Dict[str, List[str]]]] = None
    for record in irr_records or []:
        if not isinstance(record, list):
            continue
        attrs = record_to_attrs(record)
        value = (attrs.get("route") or attrs.get("route6") or [""])[0]
        try:
            net = ipaddress.ip_network(value, strict=False)
        except ValueError:
            continue
        if net.version != addr.version or addr not in net:
            continue
        if best is None or net.prefixlen > best[0]:
            best = (net.prefixlen, attrs)
    return best[1] if best else None


def rest_attrs(payload: Any) -> Dict[str, List[str]]:
    """Attributes of the first object in a RIPE DB REST API JSON answer."""
    attrs: Dict[str, List[str]] = {}
    try:
        obj = payload["objects"]["object"][0]
        items = obj["attributes"]["attribute"]
    except (KeyError, IndexError, TypeError):
        return attrs
    for item in items:
        if isinstance(item, dict) and item.get("name"):
            attrs.setdefault(str(item["name"]).lower(), []).append(str(item.get("value", "")))
    return attrs


def search_url(ip: str) -> str:
    """RIPE DB REST search for an address: the inetnum plus the objects it references."""
    query = urllib.parse.urlencode({"query-string": ip, "source": "RIPE"})
    return SEARCH_URL + "?" + query


def search_objects(payload: Any) -> Dict[str, List[Dict[str, List[str]]]]:
    """``{object type: [attributes, ...]}`` from a RIPE DB REST search answer."""
    found: Dict[str, List[Dict[str, List[str]]]] = {}
    try:
        objects = payload["objects"]["object"]
    except (KeyError, TypeError):
        return found
    for obj in objects if isinstance(objects, list) else []:
        if not isinstance(obj, dict):
            continue
        attrs = rest_attrs({"objects": {"object": [obj]}})
        kind = str(obj.get("type") or "").lower() or next(iter(attrs), "")
        if kind:
            found.setdefault(kind, []).append(attrs)
    return found


def holder_name(holder: str) -> str:
    """``"EXNET-AS - ExampleNet LLC"`` -> ``"ExampleNet LLC"``."""
    holder = (holder or "").strip()
    if " - " in holder:
        return holder.split(" - ", 1)[1].strip()
    return holder


class RipeStatSource(Source):
    """Queries network-info, as-overview and whois (for the IP and for the ASN)."""

    name = RIPESTAT
    can_give_up = False

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        raw: Dict[str, Any] = {}
        result.raw = raw
        failed: List[HttpError] = []

        def call(name: str, resource: str) -> Dict[str, Any]:
            """One RIPEstat call with one retry; a failure only empties its part."""
            for attempt in (1, 2):
                try:
                    return _data(self.http.get_json(ripestat_url(name, resource)))
                except HttpError as exc:
                    if attempt == 1 and exc.kind in (TIMEOUT, NETWORK):
                        time.sleep(RETRY_PAUSE)
                        continue
                    LOG.warning("RIPEstat %s (%s): %s", name, resource, exc.user_text)
                    failed.append(exc)
                    result.info.setdefault("failed_calls", []).append(
                        f"{name}: {exc.user_text}")
                    return {}
            return {}

        net_info = call("network-info", ctx.ip)
        raw["network-info"] = net_info
        prefix = str(net_info.get("prefix") or "")
        asns = [str(a) for a in net_info.get("asns") or [] if str(a).isdigit()]
        asn = int(asns[0]) if asns else None
        result.info["prefix"] = prefix
        result.info["asn"] = asn
        ctx.shared["prefix"] = prefix
        ctx.shared["asn"] = asn

        holder = ""
        if asn is not None:
            overview = call("as-overview", f"AS{asn}")
            raw["as-overview"] = overview
            holder = str(overview.get("holder") or "")
        result.info["provider"] = holder_name(holder)
        result.info["holder"] = holder

        whois = call("whois", ctx.ip)
        raw["whois"] = whois
        if len(failed) == 3 or (failed and asn is None and len(failed) == 2):
            raise failed[-1]  # nothing came back at all (offline, rate limit, ...)
        if failed:
            names = ", ".join(c.split(":")[0] for c in result.info["failed_calls"])
            result.notes.append(f"RIPEstat: {failed[-1].user_text} ({names}), решта даних є")
        inetnum = most_specific_inetnum(whois.get("records") or [])
        db = self._ripe_db(ctx.ip, raw, result)
        inetnum = self._merge_inetnum(inetnum, db, result)
        ctx.shared["whois"] = inetnum or {}
        route = most_specific_route(whois.get("irr_records") or [], ctx.ip)
        if not route:
            route = (db.get("route") or db.get("route6") or [None])[0]
        ctx.shared["route"] = route or {}
        as_org = self._as_org(asn, raw, ctx)
        org_handle = ((inetnum or {}).get("org") or [""])[0] or as_org
        org = self._org_from_search(org_handle, db)
        if org:
            result.info["org_from"] = "search"
        else:
            org = self._org(org_handle, raw, result)
        ctx.shared["org"] = org
        result.info["org_handle"] = org_handle
        result.info["org_address"] = "; ".join(org.get("address", []))
        if not inetnum:
            result.summary = holder_name(holder) or "—"
            return

        netname = (inetnum.get("netname") or [""])[0]
        status = (inetnum.get("status") or [""])[0].upper()
        org = (inetnum.get("org") or [""])[0].upper()
        is_sub = status == "ASSIGNED PA" or bool(org and as_org and org != as_org)
        network = netname
        if is_sub:
            descr = (inetnum.get("descr") or [""])[0]
            if descr and descr.lower() != netname.lower():
                network = f"{netname} ({descr})"
            network = f"{network}, {SUBALLOCATION}"
        result.info["inetnum"] = network
        result.info["inetnum_status"] = status
        result.info["suballocation"] = is_sub
        result.summary = netname or "—"

    def _as_org(self, asn: Optional[int], raw: Dict[str, Any], ctx: LookupContext) -> str:
        """Organisation handle of the aut-num object (empty when unavailable).

        The aut-num attributes are also shared for the whois-text source.
        """
        ctx.shared["autnum"] = {}
        if asn is None:
            return ""
        try:
            whois = _data(self.http.get_json(ripestat_url("whois", f"AS{asn}")))
        except HttpError:
            return ""
        raw["whois-as"] = whois
        for record in whois.get("records") or []:
            attrs = record_to_attrs(record) if isinstance(record, list) else {}
            if "aut-num" in attrs:
                ctx.shared["autnum"] = attrs
                if attrs.get("org"):
                    return attrs["org"][0].upper()
        return ""

    def _ripe_db(self, ip: str, raw: Dict[str, Any], result: SourceResult
                 ) -> Dict[str, List[Dict[str, List[str]]]]:
        """Search the RIPE DB directly: inetnum, its organisation and route in one call.

        RIPEstat's whois answer does not always carry every attribute (e.g. ``geofeed``)
        and never the organisation's address, so this is the second source for both.
        Failures are kept in ``info["ripe_db"]`` and never stop the lookup.
        """
        try:
            payload = self.http.get_json(search_url(ip))
        except HttpError as exc:
            result.info["ripe_db"] = f"помилка: {exc.user_text}"
            return {}
        found = search_objects(payload)
        raw["ripe-db-search"] = found
        result.info["ripe_db"] = ", ".join(sorted(found)) or "порожньо"
        return found

    @staticmethod
    def _merge_inetnum(inetnum: Optional[Dict[str, List[str]]],
                       db: Dict[str, List[Dict[str, List[str]]]], result: SourceResult
                       ) -> Optional[Dict[str, List[str]]]:
        """Fill what RIPEstat left out of the inetnum from the RIPE DB search answer."""
        candidates = [{**attrs} for attrs in db.get("inetnum", []) + db.get("inet6num", [])]
        best: Optional[Tuple[int, Dict[str, List[str]]]] = None
        for attrs in candidates:
            size = _range_size(attrs)
            if size is not None and (best is None or size < best[0]):
                best = (size, attrs)
        if best is None:
            return inetnum
        db_inetnum = best[1]
        if not inetnum:
            result.info["inetnum_from"] = "ripe_db"
            return db_inetnum
        if _range_size(db_inetnum) != _range_size(inetnum):
            if (_range_size(db_inetnum) or 0) < (_range_size(inetnum) or 1 << 130):
                result.info["inetnum_from"] = "ripe_db"
                return db_inetnum
            return inetnum
        merged = {key: list(values) for key, values in inetnum.items()}
        for key, values in db_inetnum.items():
            if key not in merged:
                merged[key] = list(values)
        return merged

    @staticmethod
    def _org_from_search(handle: str, db: Dict[str, List[Dict[str, List[str]]]]
                         ) -> Dict[str, List[str]]:
        handle = handle.strip().upper()
        orgs = db.get("organisation", [])
        for attrs in orgs:
            if (attrs.get("organisation") or [""])[0].strip().upper() == handle:
                return attrs
        return orgs[0] if orgs and not handle else {}

    def _org(self, handle: str, raw: Dict[str, Any],
             result: Optional[SourceResult] = None) -> Dict[str, List[str]]:
        """Attributes of the organisation object (its address) from the RIPE DB."""
        handle = handle.strip().upper()
        if not handle.startswith("ORG-"):
            return {}
        try:
            payload = self.http.get_json(ORG_URL.format(handle=urllib.parse.quote(handle)))
        except HttpError as exc:
            if result is not None:
                result.info["org_error"] = exc.user_text
            return {}
        attrs = rest_attrs(payload)
        raw["organisation"] = attrs
        if result is not None:
            result.info["org_from"] = "lookup"
        return attrs
