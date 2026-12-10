"""Other scanners, deciding without Shodan, /24 neighbours, config.local.ini template."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import FakeHttp, gazetteer, make_settings, ROOT
from tests.test_scoring import AgglomerationTest, obs
from ip_geo_locator.config import LOCAL_TEMPLATE, load_settings
from ip_geo_locator.http import AUTH, HttpError
from ip_geo_locator.models import IpResult, Observation, SourceResult
from ip_geo_locator.runner import Processor, apply_neighbours
from ip_geo_locator.scoring import ModelParams, score
from ip_geo_locator.sources import LookupContext, build_sources
from ip_geo_locator.sources.scanners import (
    CensysSource, CriminalIpSource, NetlasSource, ZoomEyeSource, find_place,
)
from ip_geo_locator.sources.territory import Territory

IP = "82.207.90.205"
KEYS = {"censys": "c", "netlas": "n", "criminalip": "k", "zoomeye": "z"}


def make(cls, reply):
    http = FakeHttp([("", reply)])
    src = cls(make_settings(scanner_keys=dict(KEYS)), http, gazetteer())
    src.min_interval = 0
    return src, http


class ScannerTest(unittest.TestCase):
    def test_censys(self) -> None:
        reply = {"result": {"resource": {"ip": IP, "location": {
            "city": "Petrykivka", "province": "Dnipropetrovsk Oblast", "country": "Ukraine",
            "country_code": "UA"}}}}
        src, http = make(CensysSource, reply)
        obs_ = src.lookup(LookupContext(IP)).observations[0]
        self.assertEqual((obs_.oblast_code, obs_.city_key), ("UA-12", "petrykivka"))
        self.assertEqual(http.headers[0], {"Authorization": "Bearer c"})
        self.assertIn("/v3/global/asset/host/" + IP, http.calls[0])

    def test_netlas(self) -> None:
        reply = {"geo": {"city": "Zhashkiv", "country": "UA",
                         "subdivisions": [{"names": {"en": "Cherkasy Oblast"}}]}}
        src, http = make(NetlasSource, reply)
        obs_ = src.lookup(LookupContext(IP)).observations[0]
        self.assertEqual((obs_.oblast_code, obs_.city_key), ("UA-71", "zhashkiv"))
        self.assertEqual(http.headers[0], {"Authorization": "Bearer n"})

    def test_criminalip(self) -> None:
        reply = {"ip": IP, "whois": {"count": 1, "data": [
            {"city": "Dnipro", "region": "Dnipropetrovsk", "org_country_code": "ua"}]}}
        src, http = make(CriminalIpSource, reply)
        obs_ = src.lookup(LookupContext(IP)).observations[0]
        self.assertEqual(obs_.city_key, "dnipro")
        self.assertEqual(http.headers[0], {"x-api-key": "k"})

    def test_zoomeye_posts_query(self) -> None:
        reply = {"code": 60000, "total": 1, "data": [
            {"ip": IP, "country.name": "Ukraine", "province.name": "Cherkasy",
             "city.name": "Uman"}]}
        src, http = make(ZoomEyeSource, reply)
        obs_ = src.lookup(LookupContext(IP)).observations[0]
        self.assertEqual(obs_.city_key, "uman")
        body = json.loads(http.bodies[0].decode())
        self.assertIn("qbase64", body)
        self.assertEqual(http.headers[0], {"API-KEY": "z"})

    def test_empty_answer_and_bad_key(self) -> None:
        src, _ = make(ZoomEyeSource, {"code": 60000, "total": 0, "data": []})
        self.assertEqual(src.lookup(LookupContext(IP)).summary, "немає даних")
        src, _ = make(CensysSource, HttpError(AUTH, "HTTP 401", status=401))
        result = src.lookup(LookupContext(IP))
        self.assertIn("keys.ini, [censys]", result.error)

    def test_outside_ukraine_and_crimea(self) -> None:
        src, _ = make(NetlasSource, {"geo": {"city": "Moscow", "country": "RU"}})
        self.assertIn("за межами", src.lookup(LookupContext(IP)).notes[0])
        src, _ = make(NetlasSource, {"geo": {"city": "Simferopol", "country": "RU"}})
        self.assertEqual(src.lookup(LookupContext(IP)).observations[0].oblast_code, "UA-43")

    def test_find_place_ignores_whois_contacts(self) -> None:
        data = {"whois": {"city": "Kyiv"}, "location": {"city": "Uman", "country_code": "UA"}}
        self.assertEqual(find_place(data)["city"], "Uman")

    def test_rate_limited_scanner_stops_for_the_run(self) -> None:
        from ip_geo_locator.http import RATE_LIMIT
        http = FakeHttp([("", HttpError(RATE_LIMIT, "HTTP 429", status=429))])
        src = NetlasSource(make_settings(scanner_keys=dict(KEYS), give_up_after=3), http,
                           gazetteer())
        src.min_interval = 0
        for i in range(6):
            src.lookup(LookupContext(f"82.207.90.{i}"))
        self.assertEqual(len(http.calls), 3)

    def test_built_only_with_keys(self) -> None:
        settings = make_settings()
        for name in KEYS:
            settings.services[name] = True
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertFalse(set(KEYS) & set(names))
        settings.scanner_keys = {"netlas": "n"}
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertIn("netlas", names)


class ScannerDecidesTest(unittest.TestCase):
    def test_scanner_decides_when_shodan_is_silent(self) -> None:
        votes = [obs("netlas", "UA-12", "petrykivka", 0.8, 0.7),
                 obs("whois", "UA-30", "kyiv", 0.51, 0.42),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertEqual(oblast.best.key, "UA-12")
        self.assertEqual(city.best.key, "petrykivka")

    def test_shodan_beats_a_scanner(self) -> None:
        votes = [obs("netlas", "UA-30", "kyiv", 0.8, 0.7),
                 obs("shodan", "UA-12", "petrykivka", 0.9, 0.8)]
        oblast, _, _ = score(votes, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertEqual(oblast.best.key, "UA-12")


class FakeShodanWeb:
    name = "shodan"

    def __init__(self, cities):
        self.cities = cities

    def known_cities(self):
        return dict(self.cities)


def kyiv_result(ip):
    result = IpResult(1, ip, ip)
    result.sources = [SourceResult(source="maxmind")]
    result.observations = [Observation("maxmind", "UA-30", "kyiv", 0.7, 0.5),
                           Observation("geofeed", "UA-30", "kyiv", 0.95, 0.9)]
    return result


class NeighboursTest(unittest.TestCase):
    def processor(self, cities):
        settings = make_settings()
        params_sources = [FakeShodanWeb(cities)]
        return Processor(settings, gazetteer(), params_sources, Territory.load(None))

    def test_place_of_most_neighbours(self) -> None:
        proc = self.processor({"82.207.90.1": "Petrykivka", "82.207.90.2": "Petrykivka",
                               "82.207.90.3": "Petrykivka", "82.207.91.4": "Kyiv"})
        result = kyiv_result("82.207.90.205")
        proc.conclude(result)
        self.assertEqual(result.oblast.best.key, "UA-30")
        self.assertEqual(apply_neighbours([result], proc), 1)
        self.assertEqual(result.oblast.best.key, "UA-12")
        self.assertEqual(result.city.best.key, "petrykivka")
        self.assertIn("за сусідами /24: Петриківка (3 з 3)", result.notes)

    def test_neighbours_from_the_same_run(self) -> None:
        proc = self.processor({})
        known = []
        for i in (1, 2):
            r = kyiv_result(f"82.207.7.{i}")
            r.observations.append(Observation("shodan", "UA-12", "petrykivka", 0.9, 0.8))
            proc.conclude(r)
            known.append(r)
        target = kyiv_result("82.207.7.9")
        proc.conclude(target)
        apply_neighbours(known + [target], proc)
        self.assertEqual(target.city.best.key, "petrykivka")

    def test_split_neighbours_do_not_decide(self) -> None:
        proc = self.processor({"82.207.90.1": "Petrykivka", "82.207.90.2": "Dnipro",
                               "82.207.90.3": "Kyiv"})
        result = kyiv_result("82.207.90.205")
        proc.conclude(result)
        self.assertEqual(apply_neighbours([result], proc), 0)

    def test_one_neighbour_is_not_enough(self) -> None:
        proc = self.processor({"82.207.90.1": "Petrykivka"})
        result = kyiv_result("82.207.90.205")
        proc.conclude(result)
        self.assertEqual(apply_neighbours([result], proc), 0)


class LocalTemplateTest(unittest.TestCase):
    def test_template_loads_with_comments_after_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "config.ini").write_text(
                (ROOT / "config.ini").read_text(encoding="utf-8"), encoding="utf-8")
            (folder / "config.local.ini").write_text(LOCAL_TEMPLATE, encoding="utf-8")
            settings = load_settings(folder / "config.ini")
            self.assertTrue(settings.enabled("geofeed"))
            self.assertEqual(settings.give_up_after, 5)
            self.assertEqual(settings.shodan_web_interval, 20)

    def test_section_written_twice_is_merged(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "config.ini").write_text(
                (ROOT / "config.ini").read_text(encoding="utf-8"), encoding="utf-8")
            (folder / "config.local.ini").write_text(
                "[services]\ngeofeed = ні\n\n[services]\nfreeipapi = ні   # РФ\n",
                encoding="utf-8")
            settings = load_settings(folder / "config.ini")
            self.assertFalse(settings.enabled("geofeed"))
            self.assertFalse(settings.enabled("freeipapi"))


if __name__ == "__main__":
    unittest.main()
