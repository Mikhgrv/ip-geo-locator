"""Read and validate ``config.ini`` and ``keys.ini`` into a :class:`Settings` object."""

from __future__ import annotations

import configparser
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from ip_geo_locator.models import (
    FREEIPAPI, GEOFEED, IP2LOCATION, IP_API, MAXMIND, PTR, RIPESTAT, SHODAN, SHODAN_WEB,
    SYPEX, TRACEROUTE, WHOIS, CENSYS, NETLAS, CRIMINALIP, ZOOMEYE, SCANNERS,
)

SERVICE_NAMES = (RIPESTAT, WHOIS, GEOFEED, PTR, MAXMIND, SHODAN, SHODAN_WEB) + SCANNERS + (
    IP_API, FREEIPAPI, IP2LOCATION, SYPEX, TRACEROUTE)
RELIABILITY_SOURCES = (GEOFEED, WHOIS, PTR, MAXMIND, SHODAN) + SCANNERS + (
    IP_API, FREEIPAPI, IP2LOCATION, SYPEX, TRACEROUTE)
#: keys.ini section and key, and the environment variable, of each scanner's API key.
SCANNER_KEYS = {
    CENSYS: ("token", "CENSYS_API_TOKEN"),
    NETLAS: ("api_key", "NETLAS_API_KEY"),
    CRIMINALIP: ("api_key", "CRIMINALIP_API_KEY"),
    ZOOMEYE: ("api_key", "ZOOMEYE_API_KEY"),
}
#: Services that stay off unless config.ini switches them on.
OFF_BY_DEFAULT: Tuple[str, ...] = (SHODAN_WEB,)
OUTPUT_FORMATS = ("csv", "txt", "json", "short")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

DEFAULT_RELIABILITY: Dict[str, float] = {
    "geofeed_oblast": 0.95, "geofeed_city": 0.90,
    "whois_oblast": 0.85, "whois_city": 0.70,
    "ptr_oblast": 0.80, "ptr_city": 0.65,
    "maxmind_oblast": 0.70, "maxmind_city": 0.50,
    "shodan_oblast": 0.90, "shodan_city": 0.80,
    "ip_api_oblast": 0.65, "ip_api_city": 0.45,
    "freeipapi_oblast": 0.60, "freeipapi_city": 0.40,
    "ip2location_oblast": 0.55, "ip2location_city": 0.40,
    "sypex_oblast": 0.55, "sypex_city": 0.40,
    "censys_oblast": 0.80, "censys_city": 0.70,
    "netlas_oblast": 0.80, "netlas_city": 0.70,
    "criminalip_oblast": 0.75, "criminalip_city": 0.65,
    "zoomeye_oblast": 0.75, "zoomeye_city": 0.65,
    "neighbours_oblast": 0.85, "neighbours_city": 0.75,
    "traceroute_oblast": 0.75, "traceroute_city": 0.55,
}

TRUE_WORDS = {"так", "yes", "true", "1", "on", "y", "т", "да"}
FALSE_WORDS = {"ні", "no", "false", "0", "off", "n", "н", "нет", ""}


class ConfigError(Exception):
    """Raised when config.ini contains an invalid value (message is in Ukrainian)."""


@dataclass
class Settings:
    """All run-time settings of the program."""

    base_dir: Path
    config_path: Path
    data_dir: Path
    max_addresses: int = 5000
    services: Dict[str, bool] = field(default_factory=dict)
    timeout_seconds: float = 10.0
    territory_file: Optional[Path] = None
    ip2location_file: Optional[Path] = None
    sypex_file: Optional[Path] = None
    give_up_after: int = 5
    traceroute_vantage: str = "Київ"
    traceroute_max_hops: int = 20
    traceroute_timeout: float = 30.0
    traceroute_km_per_ms: float = 100.0
    traceroute_baseline_ms: float = 0.0
    mobile_asns: Set[int] = field(default_factory=set)
    reliability: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_RELIABILITY))
    correction_percent: float = 10.0
    top_variants: int = 3
    city_count: int = 460
    small_place_factor: float = 1.5
    output_dir: Path = Path("results")
    formats: List[str] = field(default_factory=lambda: list(OUTPUT_FORMATS))
    csv_delimiter: str = ";"
    log_level: str = "INFO"
    maxmind_account_id: str = ""
    maxmind_license_key: str = ""
    maxmind_key_origin: str = ""
    shodan_key: str = ""
    scanner_keys: Dict[str, str] = field(default_factory=dict)
    shodan_decisive: bool = True
    shodan_web_interval: float = 10.0
    shodan_web_timeout: float = 30.0
    shodan_web_max_wait: float = 20.0
    geofeed_doh: bool = True
    doh_url: str = "https://dns.google/resolve"

    def r(self, source: str, level: str) -> float:
        """Return the base reliability of ``source`` for ``level`` (oblast/city)."""
        return self.reliability[f"{source}_{level}"]

    def enabled(self, service: str) -> bool:
        """True when the service is switched on in [services]."""
        return self.services.get(service, False)


def app_dir() -> Path:
    """Return the folder that holds the program (script, .pyz or .exe).

    config.ini, keys.ini and data/ are searched there, not in the current
    working directory of the terminal.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve()
    for parent in here.parents:
        if parent.is_file():  # running from inside a .pyz archive
            return parent.parent
    # Source layout: <root>/src/ip_geo_locator/config.py
    return here.parents[2]


#: Personal overrides next to config.ini; ignored by git, so ``git pull`` never conflicts.
LOCAL_CONFIG_NAME = "config.local.ini"


LOCAL_TEMPLATE = """\
# Ваші власні налаштування. Цей файл не зберігається в git, тож `git pull` його не чіпає.
# Тут кожен розділ один раз. Значення — для адрес України; праворуч після # написано,
# що поставити для РФ і окупованих територій (Крим, Севастополь). Щоб перемкнути набір,
# просто змініть значення. Ключ, якого тут немає, береться з config.ini.

[services]
ripestat        = так
whois           = так
geofeed         = так    # РФ/Крим: ні (сервери geofeed з України недосяжні)
ptr             = так
maxmind         = так
shodan          = так
shodan_web      = так
censys          = так
netlas          = так
criminalip      = так
zoomeye         = так
ip_api          = так
freeipapi       = так    # РФ/Крим: ні (майже завжди таймаут)
ip2location     = так
sypex           = так
traceroute      = так    # РФ/Крим: ні (шлях іде через РФ, про область нічого не скаже)
timeout_seconds = 10
give_up_after   = 5      # РФ/Крим: 3

[shodan]
decisive             = так
web_interval_seconds = 20
web_timeout_seconds  = 30
web_max_wait_seconds = 20

[sypex]
# шлях до SxGeoCity.dat, якщо завантажили (https://sypexgeo.net/en/download/)
file =
"""


def ensure_local_config(config_path: Path) -> Path:
    """Return config.local.ini next to ``config_path``, creating it from a template."""
    local = Path(config_path).with_name(LOCAL_CONFIG_NAME)
    if not local.exists():
        local.write_text(LOCAL_TEMPLATE, encoding="utf-8")
    return local


def default_config_path() -> Path:
    """Path of config.ini next to the program."""
    return app_dir() / "config.ini"


def _bool(parser: configparser.ConfigParser, section: str, key: str, default: bool) -> bool:
    if not parser.has_option(section, key):
        return default
    raw = parser.get(section, key).strip().lower()
    if raw in TRUE_WORDS:
        return True
    if raw in FALSE_WORDS:
        return False
    raise ConfigError(f"[{section}] {key}: очікується «так» або «ні», отримано «{raw}»")


def _number(parser: configparser.ConfigParser, section: str, key: str, default: float,
            low: float, high: float, integer: bool = False) -> float:
    if not parser.has_option(section, key) or not parser.get(section, key).strip():
        return default
    raw = parser.get(section, key).strip().replace(",", ".")
    try:
        value = int(raw) if integer else float(raw)
    except ValueError:
        kind = "ціле число" if integer else "число"
        raise ConfigError(f"[{section}] {key}: очікується {kind}, отримано «{raw}»") from None
    if not low <= value <= high:
        raise ConfigError(
            f"[{section}] {key}: значення {raw} поза межами {low:g}–{high:g}")
    return value


def _list(raw: str) -> List[str]:
    return [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]


def parse_asn_list(raw: str, where: str) -> Set[int]:
    """Parse a comma separated list such as ``15895, AS21497``."""
    result: Set[int] = set()
    for item in _list(raw):
        digits = item.upper().replace("AS", "")
        if not digits.isdigit():
            raise ConfigError(f"{where}: «{item}» не схоже на номер ASN")
        result.add(int(digits))
    return result


def _read_keys(config_dir: Path) -> Tuple[str, str, str]:
    """Return (account_id, license_key, origin) for MaxMind."""
    account = os.environ.get("MAXMIND_ACCOUNT_ID", "").strip()
    key = os.environ.get("MAXMIND_LICENSE_KEY", "").strip()
    if account and key:
        return account, key, "змінні середовища"
    keys_path = config_dir / "keys.ini"
    if keys_path.is_file():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(keys_path, encoding="utf-8-sig")
        except configparser.Error as exc:
            raise ConfigError(f"Не вдалося прочитати {keys_path}: {exc}") from None
        if parser.has_section("maxmind"):
            account = parser.get("maxmind", "account_id", fallback="").strip()
            key = parser.get("maxmind", "license_key", fallback="").strip()
            if account and key:
                return account, key, "keys.ini"
    return "", "", ""


def _read_key(config_dir: Path, section: str, key: str, env: str) -> str:
    """An API key from the environment variable or keys.ini [section] key."""
    value = os.environ.get(env, "").strip()
    if value:
        return value
    keys_path = config_dir / "keys.ini"
    if keys_path.is_file():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(keys_path, encoding="utf-8-sig")
        except configparser.Error:
            return ""
        return parser.get(section, key, fallback="").strip()
    return ""


def _read_shodan_key(config_dir: Path) -> str:
    """Shodan API key from SHODAN_API_KEY or keys.ini [shodan] api_key."""
    key = os.environ.get("SHODAN_API_KEY", "").strip()
    if key:
        return key
    keys_path = config_dir / "keys.ini"
    if keys_path.is_file():
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(keys_path, encoding="utf-8-sig")
        except configparser.Error:
            return ""
        return parser.get("shodan", "api_key", fallback="").strip()
    return ""


def load_settings(config_path: Optional[Path] = None) -> Settings:
    """Load config.ini (and keys.ini next to it) and validate every value."""
    path = Path(config_path) if config_path else default_config_path()
    if not path.is_file():
        raise ConfigError(f"Файл налаштувань не знайдено: {path}")
    # strict=False: a section written twice in config.local.ini is merged, not an error;
    # "#" after a value (with a space before it) starts a comment
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#",),
                                       strict=False)
    local = path.with_name(LOCAL_CONFIG_NAME)
    for file in (path, local):
        if file is local and not file.is_file():
            continue
        try:
            parser.read(file, encoding="utf-8-sig")
        except configparser.Error as exc:
            raise ConfigError(f"Помилка у файлі {file}: {exc}") from None

    config_dir = path.resolve().parent
    data_dir = config_dir / "data"
    if not data_dir.is_dir():
        data_dir = app_dir() / "data"
    settings = Settings(base_dir=config_dir, config_path=path.resolve(), data_dir=data_dir)

    settings.max_addresses = int(_number(parser, "input", "max_addresses", 5000, 1, 10_000_000,
                                         integer=True))

    for name in SERVICE_NAMES:
        settings.services[name] = _bool(parser, "services", name, name not in OFF_BY_DEFAULT)
    settings.timeout_seconds = _number(parser, "services", "timeout_seconds", 10, 1, 300)

    territory_raw = parser.get("territory", "file", fallback="").strip()
    if territory_raw:
        territory = Path(territory_raw)
        if not territory.is_absolute():
            territory = config_dir / territory
        if not territory.is_file():
            raise ConfigError(f"[territory] file: файл не знайдено: {territory}")
        settings.territory_file = territory

    ip2l_raw = parser.get("ip2location", "file", fallback="").strip()
    if ip2l_raw:
        ip2l = Path(ip2l_raw).expanduser()
        if not ip2l.is_absolute():
            ip2l = config_dir / ip2l
        if not ip2l.is_file():
            raise ConfigError(f"[ip2location] file: файл не знайдено: {ip2l}")
        settings.ip2location_file = ip2l

    sypex_raw = parser.get("sypex", "file", fallback="").strip()
    if sypex_raw:
        sypex = Path(sypex_raw).expanduser()
        if not sypex.is_absolute():
            sypex = config_dir / sypex
        if not sypex.is_file():
            raise ConfigError(f"[sypex] file: файл не знайдено: {sypex}")
        settings.sypex_file = sypex
    settings.give_up_after = int(_number(parser, "services", "give_up_after", 5, 0, 1000,
                                          integer=True))

    settings.shodan_decisive = _bool(parser, "shodan", "decisive", True)
    settings.geofeed_doh = _bool(parser, "geofeed", "doh", True)
    if parser.has_option("geofeed", "doh_url"):
        url = parser.get("geofeed", "doh_url").strip()
        if url.lower().startswith("https://"):
            settings.doh_url = url
    settings.shodan_web_interval = _number(parser, "shodan", "web_interval_seconds", 10, 10,
                                           3600)
    settings.shodan_web_timeout = _number(parser, "shodan", "web_timeout_seconds", 30, 5, 300)
    settings.shodan_web_max_wait = _number(parser, "shodan", "web_max_wait_seconds", 20, 0, 3600)
    settings.traceroute_vantage = parser.get("traceroute", "vantage", fallback="Київ").strip() \
        or "Київ"
    settings.traceroute_max_hops = int(_number(parser, "traceroute", "max_hops", 20, 1, 64,
                                               integer=True))
    settings.traceroute_timeout = _number(parser, "traceroute", "timeout_seconds", 30, 1, 600)
    settings.traceroute_km_per_ms = _number(parser, "traceroute", "km_per_ms", 100, 10, 200)
    settings.traceroute_baseline_ms = _number(parser, "traceroute", "baseline_ms", 0, 0, 1000)

    settings.mobile_asns = parse_asn_list(
        parser.get("network_types", "mobile_asns", fallback=""), "[network_types] mobile_asns")

    for key, default in DEFAULT_RELIABILITY.items():
        settings.reliability[key] = _number(parser, "model", key, default, 0.0, 1.0)
    settings.correction_percent = _number(parser, "model", "correction_percent", 10, 0, 99)
    settings.top_variants = int(_number(parser, "model", "top_variants", 3, 1, 10, integer=True))
    settings.small_place_factor = _number(parser, "model", "small_place_factor", 1.5, 1, 5)
    settings.city_count = int(_number(parser, "model", "city_count", 460, 10, 100_000,
                                      integer=True))

    out_dir = Path(parser.get("output", "dir", fallback="results").strip() or "results")
    settings.output_dir = out_dir if out_dir.is_absolute() else config_dir / out_dir
    formats = [f.lower() for f in _list(parser.get("output", "formats", fallback="csv,txt,json,short"))]
    for fmt in formats:
        if fmt not in OUTPUT_FORMATS:
            raise ConfigError(f"[output] formats: невідомий формат «{fmt}» (можна: csv, txt, json, short)")
    settings.formats = formats or list(OUTPUT_FORMATS)
    delimiter = parser.get("output", "csv_delimiter", fallback=";").strip() or ";"
    if delimiter not in (";", ",", "\\t", "tab"):
        raise ConfigError(f"[output] csv_delimiter: допустимо «;» або «,», отримано «{delimiter}»")
    settings.csv_delimiter = "\t" if delimiter in ("\\t", "tab") else delimiter
    level = parser.get("output", "log_level", fallback="INFO").strip().upper() or "INFO"
    if level not in LOG_LEVELS:
        raise ConfigError(
            f"[output] log_level: допустимо {', '.join(LOG_LEVELS)}, отримано «{level}»")
    settings.log_level = level

    account, key, origin = _read_keys(config_dir)
    settings.maxmind_account_id = account
    settings.maxmind_license_key = key
    settings.maxmind_key_origin = origin
    settings.shodan_key = _read_shodan_key(config_dir)
    settings.scanner_keys = {name: _read_key(config_dir, name, key, env)
                             for name, (key, env) in SCANNER_KEYS.items()}
    return settings


def describe_sources(settings: Settings) -> List[str]:
    """Return one Ukrainian line per source saying whether it is used and why."""
    lines: List[str] = []
    labels = {
        RIPESTAT: "RIPEstat (провайдер, whois)",
        GEOFEED: "geofeed",
        PTR: "PTR (зворотний DNS)",
        MAXMIND: "MaxMind",
        SHODAN: "Shodan (місто, яке показує shodan.io)",
        SHODAN_WEB: "Shodan web (сторінка shodan.io/host, без ключа)",
        IP_API: "ip-api.com",
        FREEIPAPI: "FreeIPAPI",
        IP2LOCATION: "IP2Location LITE (локальний файл)",
        SYPEX: "Sypex Geo City (локальний файл)",
        CENSYS: "Censys (сканер)",
        NETLAS: "Netlas (сканер)",
        CRIMINALIP: "Criminal IP (сканер)",
        ZOOMEYE: "ZoomEye (сканер)",
        WHOIS: "whois (адреса й місто з реєстру)",
        TRACEROUTE: "traceroute (з цього комп'ютера)",
    }
    for name in SERVICE_NAMES:
        label = labels[name]
        if not settings.enabled(name):
            lines.append(f"  - {label}: вимкнено ([services] {name} = ні)")
        elif name == MAXMIND and not settings.maxmind_license_key:
            lines.append(f"  - {label}: вимкнено, немає ключа в keys.ini "
                         "(скопіюйте keys.example.ini у keys.ini і впишіть Account ID і "
                         "License Key, або задайте MAXMIND_ACCOUNT_ID і MAXMIND_LICENSE_KEY)")
        elif name == SHODAN_WEB and settings.enabled(SHODAN) and settings.shodan_key:
            lines.append(f"  - {label}: не потрібен, бо є ключ API")
        elif name == SHODAN_WEB:
            lines.append(f"  + {label}: увімкнено, не частіше ніж раз на "
                         f"{settings.shodan_web_interval:g} с")
        elif name == SHODAN and not settings.shodan_key:
            lines.append(f"  - {label}: немає ключа (keys.ini, розділ [shodan] api_key, "
                         "або змінна SHODAN_API_KEY)")
        elif name == IP2LOCATION and not settings.ip2location_file:
            lines.append(f"  - {label}: файл не задано ([ip2location] file)")
        elif name in SCANNERS and not settings.scanner_keys.get(name):
            key, _ = SCANNER_KEYS[name]
            lines.append(f"  - {label}: немає ключа (keys.ini, розділ [{name}] {key})")
        elif name == SYPEX and not settings.sypex_file:
            lines.append(f"  - {label}: файл не задано ([sypex] file)")
        elif name == WHOIS and not settings.enabled(RIPESTAT):
            lines.append(f"  - {label}: вимкнено, бо потрібен RIPEstat")
        elif name == GEOFEED and not settings.enabled(RIPESTAT):
            lines.append(f"  - {label}: вимкнено, бо потрібен RIPEstat")
        elif name == TRACEROUTE:
            from ip_geo_locator.sources.traceroute import find_command
            if find_command(settings.traceroute_max_hops) is None:
                lines.append(f"  - {label}: не знайдено програму traceroute/tracert "
                             "(Linux: sudo apt install traceroute)")
            else:
                lines.append(f"  + {label}: увімкнено, точка виміру: "
                             f"{settings.traceroute_vantage}")
        elif name == MAXMIND:
            lines.append(f"  + {label}: увімкнено (ключ: {settings.maxmind_key_origin})")
        else:
            lines.append(f"  + {label}: увімкнено")
    geonames = next((settings.data_dir / n for n in ("UA.zip", "UA.txt")
                     if (settings.data_dir / n).is_file()), None)
    if geonames:
        lines.append(f"  + населені пункти від 5000 мешканців: {geonames.name} (GeoNames)")
    else:
        lines.append("  - населені пункти від 5000 мешканців: немає data/UA.zip "
                     "(https://download.geonames.org/export/dump/UA.zip)")
    if settings.territory_file:
        lines.append(f"  + територія операторів: {settings.territory_file.name}")
    else:
        lines.append("  - територія операторів: файл не задано ([territory] file)")
    return lines
