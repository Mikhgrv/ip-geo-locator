"""Name normalisation and lookup of Ukrainian oblasts and settlements.

The gazetteer is loaded from ``data/ua_regions.csv`` and ``data/ua_places.csv``.
"""

from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

#: Minimal length of a single-token alias that may be matched in free text.
MIN_TOKEN_LEN = 4

_APOSTROPHES = "'’ʼ`´ʹ‘\""
_SUFFIX_WORDS = {
    "oblast", "obl", "oblasti", "region", "province", "area",
    "область", "обл", "регіон", "oblast'", "ska oblast",
}
_TOKEN_RE = re.compile(r"[^0-9a-zа-яіїєґё]+")
_PAREN_RE = re.compile(r"\([^)]*\)")
_SEGMENT_RE = re.compile(r"[,;|\n]+")

#: Words around a name that mean it is a street, not a settlement ("Kyivska str").
_STREET_WORDS = {
    "str", "street", "st", "vul", "vulytsia", "vulitsa", "ulitsa", "ul", "ave", "avenue",
    "prosp", "prospekt", "prospect", "blvd", "boulevard", "bulvar", "lane", "provulok",
    "pr", "road", "rd", "shose", "shosse", "plosha", "square", "sq",
    "вул", "вулиця", "улица", "пров", "провулок", "просп", "проспект", "бульв", "бульвар",
    "шосе", "пл", "площа",
}
#: Words before a name that mean it is part of a person's name ("Lesi Ukrainky").
_NAME_WORDS = {"lesi", "lesya", "lesia", "лесі", "леси", "леся"}
#: Endings that ISPs glue to a place name in host names and netnames ("boyarkanet").
_GLUED_SUFFIXES = (
    "telecom", "online", "media", "cable", "link", "plus", "nett", "net", "tel", "com",
    "isp", "lan", "tv", "ua",
)
#: Minimal length of a place name that may be found glued to such an ending.
MIN_GLUED_LEN = 5

_UK_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e", "є": "ie",
    "ж": "zh", "з": "z", "и": "y", "і": "i", "ї": "i", "й": "i", "к": "k", "л": "l",
    "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ь": "",
    "ю": "iu", "я": "ia",
}
_UK_INITIAL = {"є": "ye", "ї": "yi", "й": "y", "ю": "yu", "я": "ya"}


def _strip_latin_marks(text: str) -> str:
    """Remove diacritics from Latin letters only (Cyrillic й/ї must survive)."""
    out = []
    for ch in text:
        if ord(ch) < 0x370:
            decomposed = unicodedata.normalize("NFD", ch)
            out.append("".join(c for c in decomposed if not unicodedata.combining(c)))
        else:
            out.append(ch)
    return "".join(out)


def normalize(text: str) -> str:
    """Normalise a place name: lower case, no apostrophes or punctuation, single spaces."""
    text = unicodedata.normalize("NFC", text or "").lower()
    for ch in _APOSTROPHES:
        text = text.replace(ch, "")
    text = text.replace("ё", "е")
    text = _strip_latin_marks(text)
    return " ".join(t for t in _TOKEN_RE.split(text) if t)


def transliterate(text: str) -> str:
    """Transliterate Ukrainian Cyrillic to Latin (official 2010 system), lower case."""
    out: List[str] = []
    prev_alpha = False
    low = text.lower()
    i = 0
    while i < len(low):
        ch = low[i]
        if ch == "з" and low[i + 1:i + 2] == "г":
            out.append("zgh")
            i += 2
            prev_alpha = True
            continue
        if ch in _UK_TRANSLIT:
            out.append(_UK_INITIAL[ch] if not prev_alpha and ch in _UK_INITIAL
                       else _UK_TRANSLIT[ch])
            prev_alpha = True
        elif ch in _APOSTROPHES:
            pass
        else:
            out.append(ch)
            prev_alpha = ch.isalpha()
        i += 1
    return "".join(out)


def strip_region_words(norm: str) -> str:
    """Remove words like ``oblast`` / ``область`` from a normalised region name."""
    words = [w for w in norm.split() if w not in _SUFFIX_WORDS]
    return " ".join(words)


@dataclass
class Region:
    """One of the 27 first-level units of Ukraine (ISO 3166-2:UA)."""

    code: str
    name_uk: str
    aliases: List[str] = field(default_factory=list)


@dataclass
class Place:
    """A settlement from ``ua_places.csv``."""

    key: str
    name_uk: str
    oblast_code: str
    aliases: List[str] = field(default_factory=list)


@dataclass
class TextMatch:
    """A place or region found in free text (whois, PTR)."""

    kind: str  # "city" or "oblast"
    key: str  # place key or oblast code
    alias: str


class Gazetteer:
    """Dictionary of oblasts and settlements with alias lookup."""

    def __init__(self, regions: Iterable[Region], places: Iterable[Place]) -> None:
        self.regions: Dict[str, Region] = {r.code: r for r in regions}
        self.places: Dict[str, Place] = {p.key: p for p in places}
        self._region_alias: Dict[str, str] = {}
        self._city_alias: Dict[str, str] = {}
        for region in self.regions.values():
            for alias in [region.name_uk, region.code] + region.aliases:
                norm = normalize(alias)
                if norm:
                    self._region_alias.setdefault(norm, region.code)
        for place in self.places.values():
            names = [place.name_uk, transliterate(place.name_uk), place.key] + place.aliases
            for alias in names:
                norm = normalize(alias)
                if not norm:
                    continue
                self._city_alias.setdefault(norm, place.key)
                self._city_alias.setdefault(norm.replace(" ", ""), place.key)
        self._max_words = max(
            [len(a.split()) for a in list(self._city_alias) + list(self._region_alias)] + [1])

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, data_dir: Path) -> "Gazetteer":
        """Load both CSV files from ``data_dir``."""
        regions = []
        with (Path(data_dir) / "ua_regions.csv").open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                regions.append(Region(row["iso_code"].strip(), row["name_uk"].strip(),
                                      _split_aliases(row.get("aliases", ""))))
        places = []
        with (Path(data_dir) / "ua_places.csv").open(encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                places.append(Place(row["key"].strip(), row["name_uk"].strip(),
                                    row["oblast_code"].strip(),
                                    _split_aliases(row.get("aliases", ""))))
        return cls(regions, places)

    # ------------------------------------------------------------------ lookups
    def region_name(self, code: Optional[str]) -> str:
        """Ukrainian name of an oblast code (or the code itself when unknown)."""
        if not code:
            return ""
        region = self.regions.get(code)
        return region.name_uk if region else code

    def city_name(self, key: Optional[str]) -> str:
        """Ukrainian name of a place key; unknown keys are returned as they are."""
        if not key:
            return ""
        place = self.places.get(key)
        return place.name_uk if place else key

    def city_oblast(self, key: Optional[str]) -> Optional[str]:
        """Oblast code of a known place key."""
        place = self.places.get(key or "")
        return place.oblast_code if place else None

    def find_region(self, name: Optional[str], iso_code: Optional[str] = None) -> Optional[str]:
        """Map a region name and/or a bare ISO code (``"74"`` or ``"UA-74"``) to a code."""
        if iso_code:
            code = iso_code.strip().upper()
            if not code.startswith("UA-"):
                code = "UA-" + code
            if code in self.regions:
                return code
        if not name:
            return None
        norm = normalize(name)
        if norm in self._region_alias:
            return self._region_alias[norm]
        stripped = strip_region_words(norm)
        if stripped in self._region_alias:
            return self._region_alias[stripped]
        translit = normalize(transliterate(stripped))
        return self._region_alias.get(translit)

    def find_city(self, name: Optional[str]) -> Optional[str]:
        """Map a settlement name to a place key, or None when it is not in the list."""
        if not name:
            return None
        norm = normalize(_PAREN_RE.sub(" ", name)) or normalize(name)
        for candidate in (norm, norm.replace(" ", ""), normalize(transliterate(norm))):
            if candidate in self._city_alias:
                return self._city_alias[candidate]
        return None

    def city_key_or_unknown(self, name: Optional[str]) -> Tuple[Optional[str], str]:
        """Return ``(key, label)``; unknown names get a ``?name`` key so they are kept."""
        if not name:
            return None, ""
        key = self.find_city(name)
        if key:
            return key, self.city_name(key)
        base = _PAREN_RE.sub(" ", name).strip() or name.strip()
        norm = normalize(base)
        return ("?" + norm, base) if norm else (None, "")

    def find_in_text(self, text: str) -> List[TextMatch]:
        """Find whole-token mentions of settlements and oblasts in free text.

        Single-token aliases shorter than :data:`MIN_TOKEN_LEN` are ignored to
        avoid false positives on short tokens. A name next to a street word
        ("Kyivska str") or after a first name ("Lesi Ukrainky") is skipped. A
        name glued to digits or a typical ISP ending ("boyarkanet",
        "ukrainka2") is also found.
        """
        matches: List[TextMatch] = []
        seen: set = set()
        for segment in _SEGMENT_RE.split(text or ""):
            self._scan(normalize(segment).split(), matches, seen)
        return matches

    def _scan(self, tokens: List[str], matches: List[TextMatch], seen: set) -> None:
        """Scan one comma-separated part of a text (street context stays inside it)."""
        i = 0
        while i < len(tokens):
            step = 1
            if tokens[i].isdigit():
                i += 1
                continue
            for size in range(min(self._max_words, len(tokens) - i), 0, -1):
                phrase = " ".join(tokens[i:i + size])
                if any(t.isdigit() for t in tokens[i:i + size]) \
                        or len(phrase.replace(" ", "")) < MIN_TOKEN_LEN:
                    continue
                hit = self._match_phrase(phrase)
                if hit is None and size == 1:
                    hit = self._match_glued(phrase)
                if hit is None:
                    continue
                step = size
                before = tokens[i - 1] if i > 0 else ""
                after = tokens[i + size] if i + size < len(tokens) else ""
                if before in _STREET_WORDS or after in _STREET_WORDS \
                        or before in _NAME_WORDS:
                    break
                if (hit.kind, hit.key) not in seen:
                    seen.add((hit.kind, hit.key))
                    matches.append(hit)
                break
            i += step

    def _match_glued(self, token: str) -> Optional[TextMatch]:
        """Match ``boyarkanet`` / ``ukrainka2`` style tokens (city names only)."""
        stem = token.rstrip("0123456789")
        candidates = [stem]
        for suffix in _GLUED_SUFFIXES:
            if stem.endswith(suffix):
                candidates.append(stem[:-len(suffix)].rstrip("0123456789"))
        for base in candidates:
            if base != token and len(base) >= MIN_GLUED_LEN and base in self._city_alias:
                return TextMatch("city", self._city_alias[base], token)
        return None

    def _match_phrase(self, phrase: str) -> Optional[TextMatch]:
        if phrase in self._city_alias:
            return TextMatch("city", self._city_alias[phrase], phrase)
        if phrase in self._region_alias:
            return TextMatch("oblast", self._region_alias[phrase], phrase)
        stripped = strip_region_words(phrase)
        if stripped != phrase and stripped in self._region_alias:
            return TextMatch("oblast", self._region_alias[stripped], phrase)
        return None


def _split_aliases(raw: Optional[str]) -> List[str]:
    return [a.strip() for a in (raw or "").split("|") if a.strip()]
