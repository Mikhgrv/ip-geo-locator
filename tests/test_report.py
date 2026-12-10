"""Tests for the reports."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import gazetteer, make_settings
from ip_geo_locator.models import IpResult, Observation
from ip_geo_locator.report import COLUMNS, row_for, write_csv, write_reports
from ip_geo_locator.runner import RunOutcome, summarize
from ip_geo_locator.scoring import ModelParams, score


def sample_result() -> IpResult:
    result = IpResult(1, "91.0.0.17", "91.0.0.17", asn="AS64500", provider="ExampleNet LLC")
    result.observations = [Observation("whois", "UA-74", "chernihiv", 0.85, 0.7),
                           Observation("ip_api", "UA-32", "brovary", 0.65, 0.45)]
    result.oblast, result.city, result.effective = score(
        result.observations, gazetteer(), ModelParams())
    return result


class ReportTest(unittest.TestCase):
    def test_row(self) -> None:
        row = row_for(sample_result(), 3, gazetteer())
        self.assertEqual(row["Область"], "Чернігівська")
        self.assertEqual(row["Місто"], "Чернігів")
        self.assertTrue(row["Варіанти області"].endswith(tuple("0123456789")))
        self.assertIn("інше", row["Варіанти міста"])

    def test_nearby_suburb_is_shown(self) -> None:
        result = IpResult(1, "x", "62.244.25.249")
        result.observations = [
            Observation("whois", "UA-32", "ukrainka", 0.51, 0.42),
            Observation("maxmind", "UA-30", "kyiv", 0.7, 0.5),
            Observation("ip_api", "UA-30", "kyiv", 0.65, 0.45),
            Observation("freeipapi", "UA-30", "kyiv", 0.6, 0.4)]
        result.oblast, result.city, _ = score(result.observations, gazetteer(), ModelParams())
        row = row_for(result, 3, gazetteer())
        # registry says Ukrainka, the databases say Kyiv: one is shown, the other as hint
        self.assertIn("Українка", row["Місто"])
        self.assertIn("можливо", row["Місто"])
        self.assertIn("Українка", row["Варіанти міста"])

    def test_csv_bom_and_delimiter(self) -> None:
        for delimiter in (";", ","):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "result.csv"
                write_csv(path, [row_for(sample_result(), 3, gazetteer())], delimiter)
                raw = path.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
                text = raw.decode("utf-8-sig")
                self.assertTrue(text.startswith("IP" + delimiter + "Префікс (BGP)"))
                rows = list(csv.DictReader(text.splitlines(), delimiter=delimiter))
                self.assertEqual(rows[0]["Область"], "Чернігівська")
                self.assertEqual(list(rows[0].keys()), COLUMNS)

    def test_all_formats(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outcome = RunOutcome(results=[sample_result()], started="2026-12-09T10:00:00")
            outcome.summary = summarize(outcome.results)
            files = write_reports(outcome, make_settings(), gazetteer(), Path(tmp) / "out")
            self.assertEqual(set(files), {"csv", "txt", "json", "short"})
            short = files["short"].read_text(encoding="utf-8").splitlines()
            self.assertEqual(short[0].split(), ["IP", "Провайдер", "Область", "%", "Місто", "%"])
            self.assertIn("Чернігівська", short[2])
            self.assertEqual(files["short"].name, "result_short.txt")
            txt = files["txt"].read_text(encoding="utf-8")
            self.assertIn("Підсумок:", txt)
            self.assertNotIn("Джерела", txt.splitlines()[2])
            data = json.loads(files["json"].read_text(encoding="utf-8"))
            self.assertEqual(data["results"][0]["oblast"]["candidates"][0]["key"], "UA-74")
            self.assertIn("reliability", data["model"])


if __name__ == "__main__":
    unittest.main()


class CityOutsideBestOblastTest(unittest.TestCase):
    def test_city_from_other_oblast_is_only_a_hint(self) -> None:
        result = IpResult(1, "x", "80.254.1.154")
        result.observations = [
            Observation("whois", "UA-23", None, 0.85, 0.7),
            Observation("freeipapi", "UA-23", None, 0.6, 0.4),
            Observation("geofeed", "UA-30", "kyiv", 0.95, 0.9),
            Observation("maxmind", "UA-30", "kyiv", 0.7, 0.5)]
        result.oblast, result.city, _ = score(result.observations, gazetteer(), ModelParams())
        self.assertEqual(result.oblast.best.key, "UA-23")
        row = row_for(result, 3, gazetteer())
        self.assertTrue(row["Місто"].startswith("невідомо, можливо Київ"))
        self.assertEqual(row["Імовірність міста, %"], "")


    def test_city_without_oblast_is_only_a_hint(self) -> None:
        # outside Ukraine by geofeed, one database still names a village
        result = IpResult(1, "x", "178.93.217.225")
        result.observations = [Observation("freeipapi", None, "?horodok", 0.6, 0.4,
                                           city_label="Horodok")]
        result.oblast, result.city, _ = score(result.observations, gazetteer(), ModelParams())
        row = row_for(result, 3, gazetteer())
        self.assertEqual(row["Область"], "невідомо")
        self.assertEqual(row["Місто"], "невідомо, можливо Horodok")
        self.assertEqual(row["Імовірність міста, %"], "")

    def test_unknown_village_is_not_the_answer_for_another_oblast(self) -> None:
        result = IpResult(1, "x", "178.92.45.207")
        result.observations = [
            Observation("maxmind", "UA-30", "kyiv", 0.7, 0.5),
            Observation("freeipapi", None, "?bezliudivka", 0.6, 0.4,
                        city_label="Bezliudivka"),
            Observation("ip_api", None, "?bezliudivka", 0.65, 0.45,
                        city_label="Bezliudivka")]
        result.oblast, result.city, _ = score(result.observations, gazetteer(), ModelParams())
        row = row_for(result, 3, gazetteer())
        self.assertEqual(row["Місто"], "невідомо, можливо Bezliudivka")
        self.assertEqual(row["Імовірність міста, %"], "")

    def test_zmiiv_is_in_kharkiv_oblast(self) -> None:
        self.assertEqual(gazetteer().city_oblast(gazetteer().find_city("Zmiiv")), "UA-63")
