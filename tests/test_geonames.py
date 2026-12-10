"""Settlements from the GeoNames dump of Ukraine (data/UA.zip), optional."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.helpers import ROOT
from ip_geo_locator.models import Observation
from ip_geo_locator.places import Gazetteer
from ip_geo_locator.runner import Processor
from ip_geo_locator.models import IpResult


def row(name, alt, admin1, population, feature="P"):
    cells = ["1", name, name, alt, "49.0", "30.0", feature, "PPL", "UA", "", admin1,
             "", "", "", str(population), "", "100", "Europe/Kyiv", "2024-01-01"]
    return "\t".join(cells)


LINES = [
    row("Uman", "Умань,Uman'", "01", 80000),
    row("Cherkasy", "Черкаси", "01", 270000),
    row("Smila", "Сміла", "01", 66000),
    row("Khrystynivka", "Христинівка", "01", 10000),
    row("Ukrainka", "Українка", "13", 15000),
    row("Ukrainka", "Українка", "26", 6000),
    row("Tiny", "Крихітне", "01", 300),
    row("Hill", "Пагорб", "01", 9000, feature="T"),
]


def gazetteer_with(lines):
    gaz = Gazetteer.load(ROOT / "data")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "UA.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("UA.txt", "\n".join(lines) + "\n")
        gaz.load_geonames(path)
    return gaz


class GeonamesTest(unittest.TestCase):
    def test_places_and_filters(self) -> None:
        gaz = gazetteer_with(LINES)
        self.assertEqual(gaz.extra_place("Khrystynivka"), ("UA-71", "Христинівка"))
        self.assertEqual(gaz.extra_place("Христинівка")[0], "UA-71")
        self.assertIsNone(gaz.extra_place("Tiny"))  # fewer than 5000 people
        self.assertIsNone(gaz.extra_place("Hill"))  # not a settlement

    def test_same_name_prefers_what_others_say(self) -> None:
        gaz = gazetteer_with(LINES)
        self.assertEqual(gaz.extra_place("Ukrainka")[0], "UA-32")  # the bigger one
        self.assertEqual(gaz.extra_place("Ukrainka", {"UA-23"})[0], "UA-23")

    def test_wrong_admin_code_is_corrected_by_our_list(self) -> None:
        # if the table were wrong for "01", Uman/Cherkasy/Smila would show it
        lines = [l.replace("\t01\t", "\t99\t") for l in LINES[:4]]
        gaz = gazetteer_with(lines)
        self.assertEqual(gaz.extra_place("Khrystynivka")[0], "UA-71")

    def test_runner_places_an_unknown_village(self) -> None:
        gaz = gazetteer_with(LINES)
        result = IpResult(1, "x", "198.51.100.1")
        result.observations = [Observation("shodan", None, "?khrystynivka", 0.9, 0.8,
                                           city_label="Khrystynivka")]
        Processor._place_villages(type("P", (), {"gazetteer": gaz})(), result)
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_label), ("UA-71", "Христинівка"))


if __name__ == "__main__":
    unittest.main()
