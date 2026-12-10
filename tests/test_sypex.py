"""Sypex Geo reader, per-source switches and giving up on a failing service."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.helpers import FakeHttp, gazetteer, make_settings
from tests.sypex_builder import build
from ip_geo_locator.http import AUTH, HTTP, NETWORK, TIMEOUT, HttpError
from ip_geo_locator.sources import LookupContext, build_sources
from ip_geo_locator.sources.freeipapi import FreeIpApiSource
from ip_geo_locator.sources.geofeed import GeofeedSource
from ip_geo_locator.sources.sypex import SypexDatabase, SypexError, SypexSource, unpack_record

PLACES = {
    "simf": ("UA", "Autonomous Republic of Crimea", "UA-43", "Simferopol"),
    "zp": ("UA", "Zaporizhzhia Oblast", "UA-23", "Zaporizhzhia"),
    "village": ("UA", "Zaporizhzhia Oblast", "UA-23", "Kushuhum"),
    "sev_ru": ("RU", "Sevastopol", "RU-SEV", "Sevastopol"),
    "msk": ("RU", "Moscow", "RU-MOW", "Moscow"),
}
RANGES = [
    ("1.0.0.0", ""),
    ("193.0.0.0", ""),
    ("193.238.110.0", "simf"),
    ("193.238.111.0", ""),
    ("193.238.200.0", "zp"),
    ("193.238.201.0", "village"),
    ("193.239.0.0", "sev_ru"),
    ("193.239.1.0", "msk"),
    ("193.239.2.0", "UA"),
    ("193.239.3.0", ""),
    ("194.0.0.0", ""),
]


def database() -> SypexDatabase:
    data = build(RANGES, PLACES, {"UA": "Ukraine", "RU": "Russia"})
    with tempfile.NamedTemporaryFile(suffix=".dat", delete=False) as fh:
        fh.write(data)
    path = Path(fh.name)
    try:
        return SypexDatabase(path)
    finally:
        path.unlink()


class SypexReaderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.db = database()

    def test_range_edges(self) -> None:
        for ip in ("193.238.110.0", "193.238.110.145", "193.238.110.255"):
            self.assertEqual(self.db.lookup(ip)["city"], "Simferopol", ip)
        self.assertEqual(self.db.lookup("193.238.110.145")["region_iso"], "UA-43")
        self.assertEqual(self.db.lookup("193.238.110.145")["country"], "UA")
        self.assertIsNone(self.db.lookup("193.238.111.1"))
        self.assertIsNone(self.db.lookup("193.1.1.1"))
        self.assertIsNone(self.db.lookup("10.0.0.1"))

    def test_country_only(self) -> None:
        self.assertEqual(self.db.lookup("193.239.2.9"),
                         {"country": "UA", "region": "", "region_iso": "", "city": ""})

    def test_not_a_sypex_file(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".dat", delete=False) as fh:
            fh.write(b"not a database" * 10)
        try:
            with self.assertRaises(SypexError):
                SypexDatabase(Path(fh.name))
        finally:
            Path(fh.name).unlink()

    def test_unpack_signed_and_fixed_point(self) -> None:
        raw = (b"\xff\xff\xff" + (4512345).to_bytes(4, "little", signed=True) + b"ab   "
               + "Київ".encode("utf-8") + b"\0")
        rec = unpack_record("m:a/N5:lat/c5:code/b:name", raw, "utf-8")
        self.assertEqual(rec, {"a": -1, "lat": 45.12345, "code": "ab", "name": "Київ"})


class SypexSourceTest(unittest.TestCase):
    def lookup(self, ip):
        source = SypexSource(make_settings(), FakeHttp(), gazetteer(), database=database())
        return source.lookup(LookupContext(ip))

    def test_oblast_and_city(self) -> None:
        obs = self.lookup("193.238.200.7").observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-23", "zaporizhzhia"))

    def test_unknown_village_keeps_oblast(self) -> None:
        obs = self.lookup("193.238.201.7").observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-23", "?kushuhum"))

    def test_russian_sevastopol_is_ukraine(self) -> None:
        result = self.lookup("193.239.0.5")
        self.assertEqual(result.observations[0].oblast_code, "UA-40")
        self.assertFalse(any("за межами" in n for n in result.notes))

    def test_moscow_is_outside(self) -> None:
        result = self.lookup("193.239.1.5")
        self.assertEqual(result.observations, [])
        self.assertIn("за межами України", result.notes[0])

    def test_built_only_with_file_and_switch(self) -> None:
        settings = make_settings()
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertNotIn("sypex", names)
        with tempfile.NamedTemporaryFile(suffix=".dat", delete=False) as fh:
            fh.write(build(RANGES, PLACES, {"UA": "Ukraine", "RU": "Russia"}))
        try:
            settings.sypex_file = Path(fh.name)
            settings.services["sypex"] = True
            names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
            self.assertIn("sypex", names)
            settings.services["sypex"] = False
            names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
            self.assertNotIn("sypex", names)
        finally:
            Path(fh.name).unlink()


class SwitchTest(unittest.TestCase):
    def test_whois_and_freeipapi_can_be_switched_off(self) -> None:
        settings = make_settings()
        settings.services["whois"] = False
        settings.services["freeipapi"] = False
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertNotIn("whois", names)
        self.assertNotIn("freeipapi", names)
        self.assertIn("ripestat", names)


class GiveUpTest(unittest.TestCase):
    def test_service_stops_after_failures_in_a_row(self) -> None:
        http = FakeHttp([("freeipapi", HttpError(TIMEOUT, "timed out"))])
        source = FreeIpApiSource(make_settings(give_up_after=3), http, gazetteer())
        results = [source.lookup(LookupContext(f"198.51.100.{i}")) for i in range(6)]
        self.assertEqual(len(http.calls), 3)
        self.assertTrue(any("до кінця запуску" in n for n in results[2].notes))
        self.assertEqual(results[5].summary, "пропущено")

    def test_server_errors_count_and_success_resets(self) -> None:
        source = FreeIpApiSource(make_settings(give_up_after=2), FakeHttp(), gazetteer())
        source.http = FakeHttp([("freeipapi", HttpError(HTTP, "HTTP 520", status=520))])
        source.lookup(LookupContext("198.51.100.1"))
        source.http = FakeHttp([("freeipapi", {"countryCode": "UA", "cityName": "Kyiv"})])
        source.lookup(LookupContext("198.51.100.2"))
        source.http = FakeHttp([("freeipapi", HttpError(HTTP, "HTTP 520", status=520))])
        source.lookup(LookupContext("198.51.100.3"))
        self.assertFalse(source._given_up)

    def test_auth_errors_do_not_count(self) -> None:
        http = FakeHttp([("freeipapi", HttpError(AUTH, "HTTP 403", status=403))])
        source = FreeIpApiSource(make_settings(give_up_after=2), http, gazetteer())
        for i in range(4):
            source.lookup(LookupContext(f"198.51.100.{i}"))
        self.assertEqual(len(http.calls), 4)

    def test_zero_means_never(self) -> None:
        http = FakeHttp([("freeipapi", HttpError(NETWORK, "unreachable"))])
        source = FreeIpApiSource(make_settings(give_up_after=0), http, gazetteer())
        for i in range(8):
            source.lookup(LookupContext(f"198.51.100.{i}"))
        self.assertEqual(len(http.calls), 8)


class GeofeedHostTest(unittest.TestCase):
    def test_unreachable_host_is_tried_once(self) -> None:
        http = FakeHttp([("geo.example.ru", HttpError(NETWORK, "[Errno 101] Network is "
                                                               "unreachable"))])
        source = GeofeedSource(make_settings(), http, gazetteer())
        for i, path in enumerate(("a.csv", "b.csv", "c.csv")):
            attrs = {"geofeed": [f"https://geo.example.ru/{path}"]}
            result = source.lookup(LookupContext(f"198.51.100.{i}", shared={"whois": attrs}))
            self.assertIsNotNone(result.error)
        self.assertEqual(len(http.calls), 1)


if __name__ == "__main__":
    unittest.main()
