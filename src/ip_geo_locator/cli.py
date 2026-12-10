"""Command line interface: ``python ip_geo_locator.py ips.txt [--config other.ini]``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import List, Optional

from ip_geo_locator import __version__
from ip_geo_locator.config import (
    LOCAL_CONFIG_NAME, ConfigError, default_config_path, describe_sources, load_settings,
)


def setup_console() -> None:
    """Switch the console to UTF-8 (needed on Windows for Cyrillic output)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass


def setup_logging(level: str) -> None:
    """Configure :mod:`logging` for diagnostics on stderr."""
    logging.basicConfig(level=getattr(logging, level, logging.INFO),
                        format="%(levelname)s %(name)s: %(message)s", force=True)


def build_parser() -> argparse.ArgumentParser:
    """Argument parser; everything except the input file lives in config.ini."""
    parser = argparse.ArgumentParser(
        prog="ip_geo_locator",
        description="Визначення провайдера, області й міста для IP-адрес з файлу.",
        epilog="Усі інші налаштування — у файлі config.ini поруч із програмою.")
    parser.add_argument("input_file", type=Path, nargs="?",
                        help="текстовий файл з IP-адресами")
    parser.add_argument("--ip", default=None,
                        help="перевірити одну адресу й показати, що сказало кожне джерело")
    parser.add_argument("--config", type=Path, default=None,
                        help=f"інший файл налаштувань (типово {default_config_path().name} "
                             "поруч із програмою)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Run the CLI; returns the process exit code."""
    setup_console()
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings(args.config)
    except ConfigError as exc:
        print(f"Помилка налаштувань: {exc}", file=sys.stderr)
        return 2
    setup_logging(settings.log_level)
    if args.ip:
        return check_one(args.ip, settings)
    if args.input_file is None:
        print("Вкажіть файл з IP-адресами або --ip АДРЕСА", file=sys.stderr)
        return 2
    if not args.input_file.is_file():
        print(f"Файл не знайдено: {args.input_file}", file=sys.stderr)
        return 2

    from ip_geo_locator import report, runner  # imported late to keep --help fast

    print(f"ip-geo-locator {__version__}")
    print(f"Налаштування: {settings.config_path}" + (
            f" + {LOCAL_CONFIG_NAME}"
            if settings.config_path.with_name(LOCAL_CONFIG_NAME).is_file() else ""))
    print("Джерела:")
    for line in describe_sources(settings):
        print(line)

    def progress(done: int, total: int, ip: str) -> None:
        if ip:
            print(f"[{done + 1}/{total}] {ip}", flush=True)

    try:
        outcome = runner.run(args.input_file, settings, progress=progress)
    except ConfigError as exc:
        print(f"\nПомилка налаштувань: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"\nПомилка файлу: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nПерервано.", file=sys.stderr)
        return 130
    for warning in outcome.warnings:
        print("Увага:", warning)
    gazetteer = runner.Gazetteer.load(settings.data_dir)
    print()
    print(report.console_table(outcome.results, settings.top_variants, gazetteer))
    print()
    for line in report.summary_lines(outcome.summary):
        print(line)
    print()
    print(f"Результати: {outcome.output_dir}")
    for path in outcome.files.values():
        print(f"  {path.name}")
    return 0


def check_one(ip: str, settings) -> int:
    """Look up one address and print every source's answer (for checking a source)."""
    import ipaddress
    from ip_geo_locator import runner
    from ip_geo_locator.input_reader import InputEntry
    from ip_geo_locator.models import SOURCE_LABELS
    try:
        network = ipaddress.ip_network(ip.strip(), strict=False)
    except ValueError:
        print(f"Некоректна адреса: {ip}", file=sys.stderr)
        return 2
    print(f"ip-geo-locator {__version__}: перевірка {ip}")
    for line in describe_sources(settings):
        print(line)
    processor = runner.make_processor(settings)
    result = processor.process(InputEntry(1, ip.strip(), network))
    print()
    for src in result.sources:
        label = SOURCE_LABELS.get(src.source, src.source)
        line = f"{label}: {src.summary or '—'}"
        if src.error:
            line += f" (помилка: {src.error})"
        print(line)
        for obs in src.observations:
            print(f"    голос: {obs.oblast_code or '—'} / {obs.city_label or obs.city_key or '—'}"
                  f" {obs.details}".rstrip())
    print()
    best_obl, best_city = result.oblast.best, result.city.best
    print("Область:", f"{best_obl.label} {best_obl.probability * 100:.0f}%" if best_obl
          else "невідомо")
    print("Місто:", f"{best_city.label} {best_city.probability * 100:.0f}%" if best_city
          else "невідомо")
    for note in dict.fromkeys(result.notes):
        print("Примітка:", note)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
