"""Tests for the gazetteer and name normalisation."""

from __future__ import annotations

import csv
import unittest

from tests.helpers import ROOT, gazetteer
from ip_geo_locator.places import normalize, transliterate


class NormalizeTest(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize("Chernihivs'ka Oblast'"), "chernihivska oblast")
        self.assertEqual(normalize("  Новгород-Сіверський "), "новгород сіверський")
        self.assertEqual(normalize("Kyïv"), "kyiv")

    def test_transliterate(self) -> None:
        self.assertEqual(transliterate("Чернігів"), "chernihiv")
        self.assertEqual(transliterate("Згурівка"), "zghurivka")
        self.assertEqual(transliterate("Ічня"), "ichnia")
        self.assertEqual(transliterate("Яготин"), "yahotyn")


class DictionaryTest(unittest.TestCase):
    def test_27_regions(self) -> None:
        self.assertEqual(len(gazetteer().regions), 27)

    def test_every_region_alias_resolves(self) -> None:
        g = gazetteer()
        with (ROOT / "data" / "ua_regions.csv").open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                for alias in row["aliases"].split("|"):
                    if normalize(alias) in ("kyiv", "київ") and row["iso_code"] == "UA-32":
                        continue
                    with self.subTest(alias=alias):
                        self.assertEqual(g.find_region(alias), row["iso_code"])

    def test_every_place_alias_resolves(self) -> None:
        g = gazetteer()
        with (ROOT / "data" / "ua_places.csv").open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter=";"):
                self.assertIn(row["oblast_code"], g.regions, row["key"])
                for alias in row["aliases"].split("|"):
                    with self.subTest(alias=alias):
                        self.assertEqual(g.find_city(alias), row["key"])

    def test_service_region_names(self) -> None:
        g = gazetteer()
        self.assertEqual(g.find_region("Kyiv City"), "UA-30")
        self.assertEqual(g.find_region("Kyiv Oblast"), "UA-32")
        self.assertEqual(g.find_region("Chernihiv"), "UA-74")
        self.assertEqual(g.find_region("Chernihivs'ka Oblast'"), "UA-74")
        self.assertEqual(g.find_region(None, "74"), "UA-74")
        self.assertEqual(g.find_region("whatever", "UA-63"), "UA-63")
        self.assertIsNone(g.find_region("Mazovia"))

    def test_district_in_brackets(self) -> None:
        g = gazetteer()
        self.assertEqual(g.find_city("Kyiv (Darnyts'kyi District)"), "kyiv")
        self.assertEqual(g.city_key_or_unknown("Horbachi (Lviv)"), ("?horbachi", "Horbachi"))

    def test_old_spellings(self) -> None:
        g = gazetteer()
        for name, key in [("Kiev", "kyiv"), ("Chernigov", "chernihiv"),
                          ("Kharkov", "kharkiv"), ("Odessa", "odesa"), ("Dnepr", "dnipro"),
                          ("Nezhin", "nizhyn"), ("Belaya Tserkov", "bila-tserkva")]:
            self.assertEqual(g.find_city(name), key)


class TextSearchTest(unittest.TestCase):
    def test_finds_city_in_descr(self) -> None:
        found = gazetteer().find_in_text("SmallNet LLC, Nizhyn, Chernihiv region")
        self.assertEqual(found[0].kind, "city")
        self.assertEqual(found[0].key, "nizhyn")

    def test_ptr_tokens(self) -> None:
        found = gazetteer().find_in_text("host 17 bila tserkva example net")
        self.assertEqual([m.key for m in found], ["bila-tserkva"])

    def test_concatenated_name(self) -> None:
        found = gazetteer().find_in_text("UA BILATSERKVA NET")
        self.assertEqual([m.key for m in found], ["bila-tserkva"])

    def test_no_short_token_false_positives(self) -> None:
        g = gazetteer()
        # "mena" (4 letters) is a real town; shorter fragments must not match
        self.assertEqual(g.find_in_text("ua men ser kyi chn net"), [])
        self.assertEqual(g.find_in_text("broadband customers static pool"), [])

    def test_glued_names(self) -> None:
        g = gazetteer()
        self.assertEqual([m.key for m in g.find_in_text("h1.boyarkanet.com.ua")], ["boiarka"])
        self.assertEqual([m.key for m in g.find_in_text("UA-UKRAINKA2-NET")], ["ukrainka"])
        self.assertEqual(g.find_in_text("kievnet"), [])  # too short to unglue

    def test_street_and_person_names_skipped(self) -> None:
        g = gazetteer()
        self.assertEqual([m.key for m in g.find_in_text("01001 Kyiv, Lesi Ukrainky blvd 26")],
                         ["kyiv"])
        self.assertEqual([m.key for m in g.find_in_text("Kyivska str 5, Brovary")],
                         ["brovary"])
        found = g.find_in_text("08720, Kyivska obl., m. Ukrainka, vul. Pershotravneva 1")
        self.assertEqual([m.key for m in found], ["UA-32", "ukrainka"])

    def test_region_mention(self) -> None:
        found = gazetteer().find_in_text("Kharkivska oblast")
        self.assertEqual((found[0].kind, found[0].key), ("oblast", "UA-63"))


if __name__ == "__main__":
    unittest.main()
