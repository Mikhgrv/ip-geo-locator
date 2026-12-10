"""Host name lookup over DNS-over-HTTPS (JSON API of dns.google / Cloudflare).

Used only when the system resolver cannot find a host, e.g. a Crimean ISP's
geofeed on a .ru domain that the local DNS refuses to resolve.
"""

from __future__ import annotations

import ipaddress
import urllib.parse
from typing import List, Optional

from ip_geo_locator.http import BAD_DATA, HttpError

#: DNS record type A (IPv4).
TYPE_A = 1


def resolve(http, doh_url: str, host: str) -> List[str]:
    """IPv4 addresses of ``host`` from the DoH JSON service at ``doh_url``.

    Raises :class:`HttpError` when the service cannot be reached; returns an empty
    list when the name has no A records.
    """
    query = urllib.parse.urlencode({"name": host, "type": "A"})
    sep = "&" if "?" in doh_url else "?"
    data = http.get_json(f"{doh_url}{sep}{query}")
    if not isinstance(data, dict):
        raise HttpError(BAD_DATA, "DoH: not a JSON object")
    found: List[str] = []
    for answer in data.get("Answer") or []:
        if not isinstance(answer, dict) or answer.get("type") != TYPE_A:
            continue
        value = str(answer.get("data") or "").strip()
        try:
            ipaddress.IPv4Address(value)
        except ValueError:
            continue
        found.append(value)
    return found


def host_of(url: str) -> Optional[str]:
    """Host name of an URL, or None for an address literal."""
    host = urllib.parse.urlsplit(url).hostname
    if not host:
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        return host
