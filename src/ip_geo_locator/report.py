"""Output: CSV for Excel, aligned text table, full JSON and a short console table."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence

from ip_geo_locator import __version__
from ip_geo_locator.config import Settings
from ip_geo_locator.models import (
    RIPESTAT, SOURCE_LABELS, STATUS_INVALID, STATUS_PRIVATE, IpResult,
)
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.scoring import rounded_variants

if TYPE_CHECKING:  # pragma: no cover
    from ip_geo_locator.runner import RunOutcome

UNKNOWN = "невідомо"

COLUMNS = [
    "IP", "Префікс (BGP)", "ASN", "Провайдер", "Мережа (inetnum)", "Тип мережі",
    "Область", "Імовірність області, %", "Місто", "Імовірність міста, %",
    "Варіанти області", "Варіанти міста", "Джерела", "Примітки",
]
TXT_COLUMNS = [c for c in COLUMNS if c != "Джерела"]
CONSOLE_COLUMNS = ["IP", "Провайдер", "Область", "Імовірність області, %", "Місто",
                   "Імовірність міста, %", "Примітки"]
CONSOLE_HEADERS = {"Імовірність області, %": "%", "Імовірність міста, %": "%"}


def _variants_text(variants: Sequence) -> str:
    return "; ".join(f"{label} {pct}" for label, pct in variants)


#: Minimal shown percentage of a nearby settlement to mention it next to the main city.
NEARBY_MIN_PERCENT = 1


def nearby_alternative(result: IpResult, variants: Sequence,
                       gazetteer: Optional[Gazetteer]) -> str:
    """``"Українка 9%"`` when a less likely variant is a known place near the best city.

    "Near" means the same oblast, or the Kyiv agglomeration (Kyiv city and Kyiv oblast).
    This keeps a suburb named by a minority source visible instead of losing it.
    """
    best = result.city.best
    if gazetteer is None or best is None or not best.oblast_code:
        return ""
    area = {best.oblast_code}
    if area & {"UA-30", "UA-32"}:
        area = {"UA-30", "UA-32"}
    shown = dict(variants)
    for cand in result.city.candidates[1:]:
        pct = shown.get(cand.label)
        if pct is None or pct < NEARBY_MIN_PERCENT or cand.key.startswith("?"):
            continue
        if cand.oblast_code in area:
            return f"{cand.label} {pct}%"
    return ""


def row_for(result: IpResult, top: int, gazetteer: Optional[Gazetteer] = None) -> Dict[str, str]:
    """Flatten one result into the table columns."""
    row = {c: "" for c in COLUMNS}
    row["IP"] = result.ip
    row["Примітки"] = " / ".join(dict.fromkeys(result.notes))
    if result.status in (STATUS_PRIVATE, STATUS_INVALID):
        row["Тип мережі"] = "—"
        return row
    row.update({
        "Префікс (BGP)": result.prefix,
        "ASN": result.asn,
        "Провайдер": result.provider or UNKNOWN,
        "Мережа (inetnum)": result.inetnum,
        "Тип мережі": result.network_type,
    })
    obl_variants = rounded_variants(result.oblast, top)
    city_variants = rounded_variants(result.city, top)
    best_obl = result.oblast.best
    best_city = result.city.best
    if best_obl and obl_variants:
        row["Область"] = best_obl.label
        row["Імовірність області, %"] = str(obl_variants[0][1])
        row["Варіанти області"] = _variants_text(obl_variants)
    else:
        row["Область"] = UNKNOWN
    kyiv_area = {"UA-30", "UA-32"}
    mismatch = bool(best_city and best_obl and best_city.oblast_code
                    and best_city.oblast_code != best_obl.key
                    and not {best_city.oblast_code, best_obl.key} <= kyiv_area)
    # a city whose oblast nobody knows, or with no oblast at all, is only a hint
    loose = bool(best_city and city_variants and (
        not best_obl or not obl_variants or not best_city.oblast_code))
    if loose:
        row["Місто"] = f"{UNKNOWN}, можливо {best_city.label}"
        row["Варіанти міста"] = _variants_text(city_variants)
    elif mismatch and city_variants:
        # No source named a city in the most likely oblast: do not show a city from
        # another oblast as the answer, only as a hint.
        row["Місто"] = f"{UNKNOWN}, можливо {best_city.label} {city_variants[0][1]}%"
        row["Варіанти міста"] = _variants_text(city_variants)
    elif best_city and city_variants:
        label = best_city.label
        if gazetteer and best_city.oblast_code and (
                not best_obl or best_city.oblast_code != best_obl.key):
            label = f"{label} ({gazetteer.region_name(best_city.oblast_code)})"
        hint = nearby_alternative(result, city_variants, gazetteer)
        if hint:
            label = f"{label}, можливо {hint}"
        row["Місто"] = label
        row["Імовірність міста, %"] = str(city_variants[0][1])
        row["Варіанти міста"] = _variants_text(city_variants)
    else:
        row["Місто"] = UNKNOWN
    row["Джерела"] = "; ".join(
        f"{SOURCE_LABELS.get(s.source, s.source)}: {s.summary}"
        for s in result.sources if s.source != RIPESTAT)
    return row


def write_csv(path: Path, rows: List[Dict[str, str]], delimiter: str = ";") -> None:
    """CSV in utf-8-sig so that Excel shows Cyrillic correctly."""
    with Path(path).open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def format_table(rows: List[Dict[str, str]], columns: List[str],
                 headers: Optional[Dict[str, str]] = None, max_width: int = 0) -> str:
    """Render an aligned plain text table."""
    headers = headers or {}
    titles = [headers.get(c, c) for c in columns]

    def cell(value: str) -> str:
        value = value.replace("\n", " ")
        if max_width and len(value) > max_width:
            return value[:max_width - 1] + "…"
        return value

    body = [[cell(r.get(c, "")) for c in columns] for r in rows]
    widths = [max([len(t)] + [len(line[i]) for line in body]) for i, t in enumerate(titles)]
    sep = "  "
    lines = [sep.join(t.ljust(widths[i]) for i, t in enumerate(titles)).rstrip(),
             sep.join("-" * w for w in widths)]
    for line in body:
        lines.append(sep.join(v.ljust(widths[i]) for i, v in enumerate(line)).rstrip())
    return "\n".join(lines)


def summary_lines(summary: Dict[str, Any]) -> List[str]:
    """Human readable totals (Ukrainian)."""
    def pct(value: Optional[float]) -> str:
        return "—" if value is None else f"{value * 100:.0f}%"

    lines = [
        f"Рядків у таблиці: {summary.get('rows', 0)}",
        f"Оброблено адрес (з запитами): {summary.get('processed', 0)}",
        f"Приватні / зарезервовані: {summary.get('private', 0)}",
        f"Некоректні рядки: {summary.get('invalid', 0)}",
        f"Середня імовірність області: {pct(summary.get('avg_oblast'))}",
        f"Середня імовірність міста: {pct(summary.get('avg_city'))}",
        f"Область «невідомо»: {summary.get('unknown_oblast', 0)}",
        f"Місто «невідомо»: {summary.get('unknown_city', 0)}",
    ]
    errors = summary.get("errors") or {}
    if errors:
        lines.append("Запити з помилкою: " + ", ".join(f"{k}: {v}" for k, v in errors.items()))
    else:
        lines.append("Запити з помилкою: немає")
    return lines


def write_txt(path: Path, rows: List[Dict[str, str]], summary: Dict[str, Any],
              header: str) -> None:
    """Aligned text table (without the Sources column) plus totals."""
    text = "\n".join([header, "", format_table(rows, TXT_COLUMNS), "", "Підсумок:"]
                     + ["  " + line for line in summary_lines(summary)])
    Path(path).write_text(text + "\n", encoding="utf-8")


SHORT_COLUMNS = ["IP", "Провайдер", "Область", "Імовірність області, %", "Місто",
                 "Імовірність міста, %"]
SHORT_NAME = "result_short.txt"


def write_short(path: Path, rows: List[Dict[str, str]]) -> None:
    """Only IP, provider, oblast and city with their percentages, aligned."""
    text = format_table(rows, SHORT_COLUMNS, CONSOLE_HEADERS, max_width=40)
    Path(path).write_text(text + "\n", encoding="utf-8")


def result_to_json(result: IpResult, row: Dict[str, str]) -> Dict[str, Any]:
    """Full data of one address."""
    def level(est: Any) -> Dict[str, Any]:
        return {
            "observed": est.observed,
            "candidates": [{"key": c.key, "label": c.label, "oblast_code": c.oblast_code,
                            "probability": round(c.probability, 6)} for c in est.candidates],
            "other": round(est.other, 6),
            "k": est.debug.get("k"),
        }

    return {
        "line": result.line_no,
        "input": result.original,
        "ip": result.ip,
        "status": result.status,
        "table": row,
        "prefix": result.prefix,
        "asn": result.asn,
        "provider": result.provider,
        "inetnum": result.inetnum,
        "network_type": result.network_type,
        "oblast": level(result.oblast),
        "city": level(result.city),
        "observations": [o.to_dict() for o in result.observations],
        "effective_reliability": result.effective,
        "sources": [{
            "source": s.source, "summary": s.summary, "error": s.error, "notes": s.notes,
            "info": s.info, "raw": s.raw,
        } for s in result.sources],
        "notes": result.notes,
    }


def write_json(path: Path, outcome: "RunOutcome", rows: List[Dict[str, str]],
               settings: Settings) -> None:
    """Everything needed to check or re-analyse the run."""
    payload = {
        "program": "ip-geo-locator",
        "version": __version__,
        "started": outcome.started,
        "stopped_by_user": outcome.stopped,
        "warnings": outcome.warnings,
        "model": {
            "reliability": settings.reliability,
            "correction_percent": settings.correction_percent,
            "top_variants": settings.top_variants,
            "city_count": settings.city_count,
            "mobile_asns": sorted(settings.mobile_asns),
            "territory_file": str(settings.territory_file or ""),
        },
        "summary": outcome.summary,
        "results": [result_to_json(r, row) for r, row in zip(outcome.results, rows)],
    }
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                          encoding="utf-8")


def write_reports(outcome: "RunOutcome", settings: Settings, gazetteer: Gazetteer,
                  out_dir: Path) -> Dict[str, Path]:
    """Write every format from ``settings.formats`` into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = [row_for(r, settings.top_variants, gazetteer) for r in outcome.results]
    files: Dict[str, Path] = {}
    if "csv" in settings.formats:
        files["csv"] = out_dir / "result.csv"
        write_csv(files["csv"], rows, settings.csv_delimiter)
    if "txt" in settings.formats:
        files["txt"] = out_dir / "result.txt"
        header = f"ip-geo-locator {__version__}, запуск {outcome.started}"
        write_txt(files["txt"], rows, outcome.summary, header)
    if "short" in settings.formats:
        files["short"] = out_dir / SHORT_NAME
        write_short(files["short"], rows)
    if "json" in settings.formats:
        files["json"] = out_dir / "result.json"
        write_json(files["json"], outcome, rows, settings)
    return files


def console_table(results: List[IpResult], top: int, gazetteer: Optional[Gazetteer] = None
                  ) -> str:
    """Short table for the terminal."""
    rows = [row_for(r, top, gazetteer) for r in results]
    return format_table(rows, CONSOLE_COLUMNS, CONSOLE_HEADERS, max_width=32)
