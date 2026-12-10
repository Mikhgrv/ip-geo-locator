"""Builds a tiny Sypex Geo 2.2 file for the tests (same layout as SxGeoCity.dat)."""

from __future__ import annotations

import ipaddress
import struct
from typing import Dict, List, Tuple

COUNTRY_PACK = "T:id/c2:iso/N5:lat/N5:lon/b:name_ru/b:name_en"
REGION_PACK = "S:country_seek/M:id/b:name_ru/b:name_en/c7:iso"
CITY_PACK = "M:region_seek/T:country_id/M:id/N5:lat/N5:lon/b:name_ru/b:name_en"


def _text(value: str) -> bytes:
    return value.encode("utf-8") + b"\0"


def build(ranges: List[Tuple[str, str]], places: Dict[str, Tuple[str, str, str, str]],
          countries: Dict[str, str]) -> bytes:
    """``ranges``: (start ip, place key or country iso or ""), sorted by address.

    ``places``: key -> (country iso, region name, region iso, city name).
    ``countries``: iso -> English name.
    """
    country_dir = bytearray(b"\0")  # offset 0 means "none"
    country_seek: Dict[str, int] = {}
    for number, (iso, name) in enumerate(sorted(countries.items()), start=1):
        country_seek[iso] = len(country_dir)
        country_dir += struct.pack("<B", number) + iso.encode("ascii") + struct.pack("<ii", 0, 0)
        country_dir += _text(name) + _text(name)
    regions = bytearray(b"\0")
    region_seek: Dict[str, int] = {}
    city_dir = bytearray()
    city_seek: Dict[str, int] = {}
    for key, (iso, region, region_iso, city) in places.items():
        if region_iso not in region_seek:
            region_seek[region_iso] = len(regions)
            regions += struct.pack("<H", country_seek[iso]) + (1).to_bytes(3, "little")
            regions += _text(region) + _text(region) + region_iso.ljust(7).encode("ascii")
        city_seek[key] = len(country_dir) + len(city_dir)
        city_dir += region_seek[region_iso].to_bytes(3, "little") + struct.pack("<B", 1)
        city_dir += (1).to_bytes(3, "little") + struct.pack("<ii", 5000000, 3000000)
        city_dir += _text(city) + _text(city)
    db = bytearray()
    firsts = []
    for start, target in ranges:
        packed = ipaddress.IPv4Address(start).packed
        firsts.append(packed[0])
        ident = city_seek.get(target) or country_seek.get(target, 0)
        db += packed[1:] + ident.to_bytes(3, "big")
    b_idx = [sum(1 for f in firsts if f <= i) for i in range(224)]
    packs = "\0".join((COUNTRY_PACK, REGION_PACK, CITY_PACK)).encode("ascii")
    m_idx = [0]
    header = struct.pack(">3sBIBBBHHIBHHIIHIH", b"SxG", 22, 1700000000, 2, 0, len(b_idx),
                         len(m_idx), 2000, len(ranges), 3, 80, 80, len(regions),
                         len(country_dir) + len(city_dir), 80, len(country_dir), len(packs))
    return (header + packs + struct.pack(f">{len(b_idx)}I", *b_idx)
            + struct.pack(f">{len(m_idx)}I", *m_idx) + bytes(db) + bytes(regions)
            + bytes(country_dir) + bytes(city_dir))
