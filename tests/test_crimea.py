"""Crimea under a foreign country code, and geofeed download over DNS-over-HTTPS."""

from __future__ import annotations

import unittest

from tests.helpers import FakeHttp, gazetteer, make_settings
from ip_geo_locator.http import NETWORK, HttpError, HttpResponse, is_dns_failure
from ip_geo_locator.sources import LookupContext
from ip_geo_locator.sources.base import crimean_place
from ip_geo_locator.sources.geofeed import GeofeedSource
from ip_geo_locator.sources.ip_api import IpApiSource

IP = "198.51.100.17"
FEED_URL = "https://geo.example.ru/geofeed.csv"
FEED = b"198.51.100.0/24,RU,RU-SEV,Sevastopol,\n198.51.101.0/24,RU,RU-MOW,Moscow,\n"
DNS_ERROR = HttpError(NETWORK, "[Errno -3] Temporary failure in name resolution")


def ip_api(country, region, city):
    return {"status": "success", "countryCode": country, "regionName": region,
            "region": "CR", "city": city, "isp": "Miranda", "as": "AS201776 Miranda"}


class CrimeaTest(unittest.TestCase):
    def lookup(self, answer):
        http = FakeHttp([("ip-api.com", answer)])
        return IpApiSource(make_settings(), http, gazetteer()).lookup(LookupContext(IP))

    def test_russian_spelling_city(self) -> None:
        result = self.lookup(ip_api("RU", "Crimea", "Симферополь"))
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-43", "simferopol"))
        self.assertFalse(any("за межами" in n for n in result.notes))

    def test_region_only_with_unknown_village(self) -> None:
        result = self.lookup(ip_api("RU", "Republic of Crimea", "Pionerskoye"))
        obs = result.observations[0]
        self.assertEqual(obs.oblast_code, "UA-43")
        self.assertEqual(obs.city_key, "?pionerskoye")

    def test_sevastopol_and_small_towns(self) -> None:
        g = gazetteer()
        for name, code in (("Sevastopol", "UA-40"), ("Evpatoriya", "UA-43"),
                           ("Bakhchisaray", "UA-43"), ("Armyansk", "UA-43"),
                           ("Керчь", "UA-43"), ("Saki", "UA-43"), ("Alushta", "UA-43"),
                           ("Krasnoperekopsk", "UA-43"), ("Sudak", "UA-43")):
            self.assertEqual(crimean_place(g, None, name)[0], code, name)

    def test_russia_stays_outside(self) -> None:
        result = self.lookup(ip_api("RU", "Moscow", "Moscow"))
        self.assertEqual(result.observations, [])
        self.assertIn("за межами України", result.notes[0])

    def test_foreign_region_code_is_not_used(self) -> None:
        # Russian region "43" is Kirov oblast, not UA-43
        self.assertIsNone(crimean_place(gazetteer(), "43", "Kirov"))


class DnsFailHttp(FakeHttp):
    """System DNS cannot find the geofeed host; a pinned address works."""

    def get(self, url, auth=None, max_bytes=None, pinned=None, timeout=None, **kwargs):
        if "dns.google" in url:
            return super().get(url, auth, max_bytes, pinned, timeout, **kwargs)
        self.calls.append(url)
        self.pinned.append(pinned)
        if pinned:
            return HttpResponse(200, FEED, {})
        raise DNS_ERROR


class GeofeedDohTest(unittest.TestCase):
    ATTRS = {"geofeed": [FEED_URL]}

    def test_dns_failure_is_recognised(self) -> None:
        self.assertTrue(is_dns_failure(DNS_ERROR))
        self.assertFalse(is_dns_failure(HttpError(NETWORK, "Connection refused")))

    def test_geofeed_through_doh(self) -> None:
        http = DnsFailHttp([("dns.google", {"Status": 0, "Answer": [
            {"name": "geo.example.ru.", "type": 5, "data": "cdn.example.ru."},
            {"name": "cdn.example.ru.", "type": 1, "data": "203.0.113.7"}]})])
        source = GeofeedSource(make_settings(), http, gazetteer())
        result = source.lookup(LookupContext(IP, shared={"whois": self.ATTRS}))
        self.assertIsNone(result.error)
        self.assertEqual(http.pinned[-1], {"geo.example.ru": "203.0.113.7"})
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-40", "sevastopol"))
        self.assertIn("через DoH", result.summary)
        # the feed is downloaded once per run
        source.lookup(LookupContext("198.51.101.9", shared={"whois": self.ATTRS}))
        self.assertEqual(sum(c == FEED_URL for c in http.calls), 2)

    def test_doh_off(self) -> None:
        settings = make_settings()
        settings.geofeed_doh = False
        http = DnsFailHttp([])
        result = GeofeedSource(settings, http, gazetteer()).lookup(
            LookupContext(IP, shared={"whois": self.ATTRS}))
        self.assertIsNotNone(result.error)
        self.assertFalse(any("dns.google" in c for c in http.calls))

    def test_doh_without_answer_keeps_the_error(self) -> None:
        http = DnsFailHttp([("dns.google", {"Status": 3})])
        result = GeofeedSource(make_settings(), http, gazetteer()).lookup(
            LookupContext(IP, shared={"whois": self.ATTRS}))
        self.assertIsNotNone(result.error)


if __name__ == "__main__":
    unittest.main()
