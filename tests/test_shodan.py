"""Shodan source and the "Shodan decides" mode (no network)."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.helpers import FakeHttp, gazetteer, make_settings
from tests.test_scoring import AgglomerationTest, obs
from ip_geo_locator.http import AUTH, NOT_FOUND, HttpError
from ip_geo_locator.scoring import ModelParams, score
from ip_geo_locator.sources import LookupContext, build_sources
from ip_geo_locator.sources import shodan as shodan_mod
from ip_geo_locator.sources.shodan import ShodanSource

IP = "91.0.0.17"
ZP = {"city": "Zaporizhzhia", "region_code": "23", "country_code": "UA",
      "latitude": 47.8, "longitude": 35.1, "org": "Gigabit-Online LLC"}


def source(reply):
    http = FakeHttp([("api.shodan.io", reply)])
    return ShodanSource(make_settings(shodan_key="k3y"), http, gazetteer()), http


class ShodanSourceTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(shodan_mod, "MIN_INTERVAL", 0.0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_city_and_region(self) -> None:
        src, http = source(ZP)
        result = src.lookup(LookupContext(IP))
        self.assertIsNone(result.error)
        self.assertEqual(result.observations[0].oblast_code, "UA-23")
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")
        self.assertIn("key=k3y", http.calls[0])
        self.assertNotIn("k3y", str(result.raw))

    def test_not_found_is_quiet(self) -> None:
        src, _ = source(HttpError(NOT_FOUND, "HTTP 404"))
        result = src.lookup(LookupContext(IP))
        self.assertIsNone(result.error)
        self.assertEqual(result.summary, "немає даних")

    def test_bad_key_is_explained(self) -> None:
        src, _ = source(HttpError(AUTH, "HTTP 401"))
        result = src.lookup(LookupContext(IP))
        self.assertIn("ключ", result.error)

    def test_outside_ukraine(self) -> None:
        src, _ = source(dict(ZP, country_code="PL"))
        result = src.lookup(LookupContext(IP))
        self.assertEqual(result.observations, [])
        self.assertIn("PL", result.notes[0])

    def test_only_built_with_a_key(self) -> None:
        names = [s.name for s in build_sources(make_settings(), FakeHttp(), gazetteer())]
        self.assertNotIn("shodan", names)
        settings = make_settings(shodan_key="k")
        settings.services["shodan"] = True
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertIn("shodan", names)


class ShodanDecidesTest(unittest.TestCase):
    # Gigabit: everything says Kyiv, only Shodan says Zaporizhzhia
    VOTES = [obs("shodan", "UA-23", "zaporizhzhia", 0.9, 0.8),
             obs("whois", "UA-30", "kyiv", 0.51, 0.42),
             obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO

    def test_shodan_decides(self) -> None:
        oblast, city, _ = score(self.VOTES, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertEqual(oblast.best.key, "UA-23")
        self.assertEqual(city.best.key, "zaporizhzhia")

    def test_shodan_votes_when_not_decisive(self) -> None:
        oblast, _, _ = score(self.VOTES, gazetteer(), ModelParams(shodan_decisive=False))
        self.assertEqual(oblast.best.key, "UA-30")


if __name__ == "__main__":
    unittest.main()
