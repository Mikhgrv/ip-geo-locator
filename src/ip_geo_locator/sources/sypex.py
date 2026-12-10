"""Optional offline source: Sypex Geo City database (``SxGeoCity.dat``, format 2.2).

The file is not shipped. Download "Sypex Geo City" (UTF-8) from
https://sypexgeo.net/en/download/ (BSD license, free), unzip ``SxGeoCity.dat`` and
set ``[sypex] file`` in config.ini. The file (about 20 MB) is read into memory
once per run.

File layout (https://sypexgeo.net/en/docs/sxgeo22): a 40-byte big-endian header,
the record pack formats, an index of the first IP octet, a main index, the IP
ranges (3 bytes of the start address without the first octet, then an id), the
region directory and the country+city directory. A range id smaller than the
country directory size points to a country only; otherwise it is the offset of a
city record. Records are little-endian and decoded by their pack format.
"""

from __future__ import annotations

import ipaddress
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional

from ip_geo_locator.models import SYPEX, SourceResult
from ip_geo_locator.sources.base import LookupContext, Source

HEADER = struct.Struct(">3sBIBBBHHIBHHIIHIH")
CHARSETS = {0: "utf-8", 1: "latin-1", 2: "cp1251"}
_FIXED = {"t": ("<b", 1), "T": ("<B", 1), "s": ("<h", 2), "S": ("<H", 2),
          "i": ("<i", 4), "I": ("<I", 4), "f": ("<f", 4), "d": ("<d", 8)}


class SypexError(Exception):
    """The file is not a Sypex Geo 2.x database."""


def unpack_record(pack: str, raw: bytes, encoding: str) -> Dict[str, Any]:
    """Decode one directory record by its pack format (``"M:region_seek/b:name_en"``)."""
    result: Dict[str, Any] = {}
    pos = 0
    for chunk in pack.split("/"):
        if ":" not in chunk:
            continue
        kind, name = chunk.split(":", 1)
        letter = kind[:1]
        if letter in _FIXED:
            fmt, size = _FIXED[letter]
            part = raw[pos:pos + size]
            result[name] = struct.unpack(fmt, part)[0] if len(part) == size else 0
        elif letter in ("m", "M"):
            size = 3
            part = raw[pos:pos + 3]
            value = int.from_bytes(part, "little", signed=False) if len(part) == 3 else 0
            if letter == "m" and value & 0x800000:
                value -= 1 << 24
            result[name] = value
        elif letter in ("n", "N"):
            size = 2 if letter == "n" else 4
            part = raw[pos:pos + size]
            places = int(kind[1:] or 0)
            value = int.from_bytes(part, "little", signed=True) if len(part) == size else 0
            result[name] = value / (10 ** places)
        elif letter == "c":
            size = int(kind[1:] or 0)
            result[name] = raw[pos:pos + size].decode(encoding, errors="replace").rstrip(" \0")
        elif letter == "b":
            end = raw.find(b"\0", pos)
            if end < 0:
                end = len(raw)
            result[name] = raw[pos:end].decode(encoding, errors="replace")
            size = end - pos + 1
        else:
            raise SypexError(f"unknown field type {kind!r}")
        pos += size
    return result


class SypexDatabase:
    """Lookups in a Sypex Geo 2.x file loaded into memory (IPv4 only)."""

    def __init__(self, path: Path) -> None:
        data = Path(path).read_bytes()
        if len(data) < HEADER.size or data[:3] != b"SxG":
            raise SypexError("not a Sypex Geo file")
        (_, self.version, self.timestamp, _, charset, b_idx_len, m_idx_len, self.range,
         self.db_items, self.id_len, self.max_region, self.max_city, region_size, city_size,
         self.max_country, self.country_size, pack_size) = HEADER.unpack_from(data)
        if not (b_idx_len and self.db_items and self.id_len):
            raise SypexError("empty or damaged Sypex Geo file")
        self.encoding = CHARSETS.get(charset, "utf-8")
        pos = HEADER.size
        packs = data[pos:pos + pack_size].decode("ascii", errors="replace").split("\0")
        self.packs: List[str] = (packs + ["", "", ""])[:3]
        pos += pack_size
        self.b_idx = struct.unpack(f">{b_idx_len}I", data[pos:pos + b_idx_len * 4])
        pos += b_idx_len * 4 + m_idx_len * 4  # the main index only speeds up the search
        self.block = 3 + self.id_len
        self.db = memoryview(data)[pos:pos + self.db_items * self.block]
        pos += self.db_items * self.block
        self.regions = data[pos:pos + region_size]
        pos += region_size
        self.cities = data[pos:pos + city_size]

    def _range_id(self, ip: str) -> int:
        packed = ipaddress.IPv4Address(ip).packed
        first = packed[0]
        if first == 0 or first >= len(self.b_idx):
            return 0
        lo, hi = self.b_idx[first - 1], self.b_idx[first]
        if hi <= lo:
            return 0
        key = packed[1:]
        block, db = self.block, self.db
        # last range of this first octet whose start is <= the address
        left, right = lo, hi
        while right - left > 1:
            mid = (left + right) // 2
            if bytes(db[mid * block:mid * block + 3]) <= key:
                left = mid
            else:
                right = mid
        if bytes(db[left * block:left * block + 3]) > key:
            return 0
        start = left * block + 3
        return int.from_bytes(bytes(db[start:start + self.id_len]), "big")

    def _record(self, source: bytes, pack: str, seek: int, size: int) -> Dict[str, Any]:
        if not pack or seek <= 0:
            return {}
        return unpack_record(pack, source[seek:seek + size], self.encoding)

    def lookup(self, ip: str) -> Optional[Dict[str, Any]]:
        """``{"country", "region", "region_iso", "city"}`` (English names) or None."""
        if ipaddress.ip_address(ip).version != 4:
            return None
        seek = self._range_id(ip)
        if seek <= 0:
            return None
        country_pack, region_pack, city_pack = self.packs
        if seek < self.country_size:
            country = self._record(self.cities, country_pack, seek, self.max_country)
            return {"country": country.get("iso", ""), "region": "", "region_iso": "",
                    "city": ""}
        city = self._record(self.cities, city_pack, seek, self.max_city)
        region = {}
        if city.get("region_seek"):
            region = self._record(self.regions, region_pack, city["region_seek"],
                                  self.max_region)
        country = {}
        if region.get("country_seek"):
            country = self._record(self.cities, country_pack, region["country_seek"],
                                   self.max_country)
        region_iso = str(region.get("iso") or "")
        country_iso = str(country.get("iso") or region_iso.split("-")[0])
        return {
            "country": country_iso,
            "region": region.get("name_en") or region.get("name_ru") or "",
            "region_iso": region_iso,
            "city": city.get("name_en") or city.get("name_ru") or "",
        }


class SypexSource(Source):
    """Region and city from the local Sypex Geo City file."""

    name = SYPEX

    def __init__(self, *args, database: Optional[SypexDatabase] = None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.database = database or SypexDatabase(self.settings.sypex_file)  # type: ignore

    def _lookup(self, ctx: LookupContext, result: SourceResult) -> None:
        facts = self.database.lookup(ctx.ip)
        if not facts:
            result.summary = "немає даних"
            return
        result.raw = dict(facts)
        country, region, city = facts["country"], facts["region"], facts["city"]
        if country and country != "UA":
            self.outside_ukraine(result, country, region, city)
            return
        iso = facts["region_iso"]
        oblast = self.gazetteer.find_region(region or None,
                                            iso if iso.upper().startswith("UA-") else None)
        city_key, label = self.gazetteer.city_key_or_unknown(city or None)
        if not oblast and city_key and not city_key.startswith("?"):
            oblast = self.gazetteer.city_oblast(city_key)
        if not oblast and not city_key:
            result.summary = "—"
            return
        result.observations.append(self.observation(
            oblast, city_key, details=f"{region} / {city}", city_label=label or None))
        result.summary = label or self.gazetteer.region_name(oblast)
