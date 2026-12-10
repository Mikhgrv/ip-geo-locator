"""Tests for every source with a fake HTTP client (no network)."""

from __future__ import annotations

import socket
import time
import unittest

from tests.helpers import FakeHttp, fixture_bytes, fixture_json, gazetteer, make_settings, \
    ripestat_rules
from ip_geo_locator.http import AUTH, NETWORK, RATE_LIMIT, TIMEOUT, HttpError
from ip_geo_locator.input_reader import InputEntry
from ip_geo_locator.models import NETWORK_FIXED, NETWORK_MOBILE
from ip_geo_locator.runner import Processor, offline_suspected
from ip_geo_locator.sources import LookupContext, build_sources
from ip_geo_locator.sources.freeipapi import FreeIpApiSource
from ip_geo_locator.sources.geofeed import GeofeedSource, find_geofeed_url, parse_geofeed
from ip_geo_locator.sources.ip_api import IpApiSource
from ip_geo_locator.sources.maxmind_web import MaxMindSource
from ip_geo_locator.sources.ptr import PtrSource
from ip_geo_locator.sources.ripestat import RipeStatSource
from ip_geo_locator.sources.territory import Territory
from ip_geo_locator.sources.whois_text import WhoisTextSource

IP = "198.51.100.17"


def build(cls, rules=None, **kwargs):
    http = FakeHttp(rules)
    return cls(make_settings(), http, gazetteer(), **kwargs), http


class RipeStatTest(unittest.TestCase):
    def test_prefix_asn_provider_suballocation(self) -> None:
        source, http = build(RipeStatSource, ripestat_rules())
        ctx = LookupContext(IP)
        result = source.lookup(ctx)
        self.assertIsNone(result.error)
        self.assertEqual(result.info["prefix"], "198.51.100.0/22")
        self.assertEqual(result.info["asn"], 64500)
        self.assertEqual(result.info["provider"], "ExampleNet LLC")
        self.assertIn("UA-SMALLNET-NIZHYN", result.info["inetnum"])
        self.assertIn("субвиділення", result.info["inetnum"])
        self.assertEqual(ctx.shared["whois"]["netname"], ["UA-SMALLNET-NIZHYN"])
        self.assertTrue(all("sourceapp=ip-geo-locator" in url for url in http.calls
                            if "stat.ripe.net" in url))
        self.assertEqual(ctx.shared["org"]["org-name"], ["SmallNet LLC"])
        self.assertEqual(ctx.shared["route"]["route"], ["198.51.100.0/22"])
        self.assertEqual(ctx.shared["autnum"]["as-name"], ["EXNET-AS"])

    def test_ripe_db_search_fills_geofeed_org_and_route(self) -> None:
        # RIPEstat's answer has no geofeed attribute and names another org; the RIPE DB
        # search supplies the geofeed link and the organisation with its address.
        rules = [("rest.db.ripe.net/search.json", fixture_json("ripe_db_search.json"))] \
            + ripestat_rules()
        source, http = build(RipeStatSource, rules)
        ctx = LookupContext(IP)
        result = source.lookup(ctx)
        self.assertIsNone(result.error)
        self.assertTrue(any("query-string=198.51.100.17" in url for url in http.calls))
        self.assertEqual(ctx.shared["whois"]["geofeed"], ["https://geofeed.example.org/feed.csv"])
        self.assertEqual(ctx.shared["whois"]["netname"], ["UA-SMALLNET-NIZHYN"])
        self.assertIn("Zaporozhie", ctx.shared["org"]["address"][0])
        self.assertEqual(result.info["org_from"], "search")
        self.assertIn("organisation", result.info["ripe_db"])

    def test_ripe_db_search_failure_is_recorded_not_fatal(self) -> None:
        source, _ = build(RipeStatSource, ripestat_rules())
        ctx = LookupContext(IP)
        result = source.lookup(ctx)
        self.assertIsNone(result.error)
        self.assertTrue(result.info["ripe_db"].startswith("помилка"))
        self.assertEqual(result.info["org_from"], "lookup")

    def test_slow_whois_keeps_the_rest(self) -> None:
        # whois times out twice (first try and the retry); prefix, ASN, provider stay
        rules = [("whois/data.json?resource=198", HttpError(TIMEOUT))] + ripestat_rules()
        source, http = build(RipeStatSource, rules)
        result = source.lookup(LookupContext(IP))
        self.assertIsNone(result.error)
        self.assertEqual(result.info["asn"], 64500)
        self.assertEqual(result.info["provider"], "ExampleNet LLC")
        self.assertEqual(sum("whois/data.json?resource=198" in u for u in http.calls), 2)
        self.assertIn("whois", result.notes[0])
        self.assertIn("решта даних є", result.notes[0])

    def test_one_timeout_is_retried(self) -> None:
        class Flaky(FakeHttp):
            failed = False

            def get(self, url, auth=None, max_bytes=None):
                if "network-info" in url and not self.failed:
                    self.failed = True
                    self.calls.append(url)
                    raise HttpError(TIMEOUT)
                return super().get(url, auth, max_bytes)

        http = Flaky(ripestat_rules())
        source = RipeStatSource(make_settings(), http, gazetteer())
        result = source.lookup(LookupContext(IP))
        self.assertEqual(result.info["prefix"], "198.51.100.0/22")
        self.assertNotIn("failed_calls", result.info)

    def test_rate_limit_is_a_note(self) -> None:
        source, _ = build(RipeStatSource, [("stat.ripe.net", HttpError(RATE_LIMIT))])
        result = source.lookup(LookupContext(IP))
        self.assertIn("429", result.error)
        self.assertTrue(result.notes[0].startswith("RIPEstat:"))


class WhoisTextTest(unittest.TestCase):
    def test_city_from_descr(self) -> None:
        source, _ = build(WhoisTextSource)
        ctx = LookupContext(IP, shared={"whois": {
            "netname": ["UA-SMALLNET"], "descr": ["SmallNet LLC", "Nizhyn, Chernihiv region"]}})
        result = source.lookup(ctx)
        self.assertEqual(len(result.observations), 1)
        self.assertEqual(result.observations[0].city_key, "nizhyn")
        self.assertEqual(result.observations[0].oblast_code, "UA-74")

    def test_falls_back_to_org_address_with_lower_trust(self) -> None:
        source, _ = build(WhoisTextSource)
        ctx = LookupContext(IP, shared={
            "whois": {"netname": ["UA-LUCKY"], "descr": ["Lucky Net"]},
            "route": {"descr": ["Lucky Net"]},
            "org": {"address": ["vul. Kyivska 5", "08720, Ukrainka", "Kyiv oblast"]},
            "autnum": {"descr": ["Kyiv, Ukraine"]}})
        result = source.lookup(ctx)
        obs = result.observations[0]
        self.assertEqual(obs.city_key, "ukrainka")
        self.assertAlmostEqual(obs.reliability_city, 0.7 * 0.6)
        self.assertIn("організація", result.summary)

    def test_route_descr(self) -> None:
        source, _ = build(WhoisTextSource)
        ctx = LookupContext(IP, shared={"whois": {"netname": ["X"]},
                                        "route": {"descr": ["UkrNet Services, Kiev"]}})
        self.assertEqual(source.lookup(ctx).observations[0].city_key, "kyiv")

    def test_nothing_found(self) -> None:
        source, _ = build(WhoisTextSource)
        result = source.lookup(LookupContext(IP, shared={"whois": {"netname": ["NET-1"]}}))
        self.assertEqual(result.observations, [])


class GeofeedTest(unittest.TestCase):
    def test_parse_and_longest_match(self) -> None:
        entries = parse_geofeed(fixture_bytes("geofeed.csv").decode("utf-8"))
        self.assertEqual(len(entries), 4)
        source, http = build(GeofeedSource, ripestat_rules())
        attrs = {"remarks": ["Geofeed https://geofeed.example.net/geofeed.csv"]}
        self.assertEqual(find_geofeed_url(attrs), "https://geofeed.example.net/geofeed.csv")
        result = source.lookup(LookupContext("198.51.100.200", shared={"whois": attrs}))
        self.assertEqual(result.observations[0].city_key, "nizhyn")
        self.assertIn("/25", result.observations[0].details)
        source.lookup(LookupContext("198.51.101.5", shared={"whois": attrs}))
        self.assertEqual(sum("geofeed.example.net" in c for c in http.calls), 1)

    def test_http_only_link_ignored(self) -> None:
        self.assertIsNone(find_geofeed_url({"geofeed": ["http://insecure.example/feed.csv"]}))

    def test_download_error(self) -> None:
        source, _ = build(GeofeedSource, [("geofeed", HttpError(TIMEOUT))])
        attrs = {"geofeed": ["https://geofeed.example.net/geofeed.csv"]}
        result = source.lookup(LookupContext(IP, shared={"whois": attrs}))
        self.assertEqual(result.error, "таймаут")


class PtrTest(unittest.TestCase):
    def test_hostname_tokens(self) -> None:
        source, _ = build(PtrSource, resolver=lambda ip: "17-100.bila-tserkva.example.net")
        result = source.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "bila-tserkva")

    def test_no_ptr(self) -> None:
        def fail(ip):
            raise socket.herror("not found")
        source, _ = build(PtrSource, resolver=fail)
        result = source.lookup(LookupContext(IP))
        self.assertIsNone(result.error)
        self.assertEqual(result.observations, [])

    def test_timeout(self) -> None:
        settings = make_settings(timeout_seconds=0.05)
        source = PtrSource(settings, FakeHttp(), gazetteer(),
                           resolver=lambda ip: time.sleep(0.3) or "x")
        result = source.lookup(LookupContext(IP))
        self.assertEqual(result.error, "таймаут")


class IpApiTest(unittest.TestCase):
    def test_success(self) -> None:
        source, http = build(IpApiSource, [("ip-api.com", fixture_json("ip_api_success.json"))])
        result = source.lookup(LookupContext(IP))
        self.assertTrue(http.calls[0].startswith("http://ip-api.com/json/"))
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-74", "chernihiv"))
        self.assertFalse(result.info["mobile"])

    def test_not_ukraine(self) -> None:
        source, _ = build(IpApiSource, [("ip-api.com", fixture_json("ip_api_not_ua.json"))])
        result = source.lookup(LookupContext(IP))
        self.assertEqual(result.observations, [])
        self.assertIn("за межами України за даними ip-api", result.notes[0])

    def test_fail_status(self) -> None:
        source, _ = build(IpApiSource, [("ip-api.com", fixture_json("ip_api_fail.json"))])
        result = source.lookup(LookupContext(IP))
        self.assertIn("reserved range", result.notes[0])

    def test_429(self) -> None:
        source, _ = build(IpApiSource, [("ip-api.com", HttpError(RATE_LIMIT, status=429))])
        result = source.lookup(LookupContext(IP))
        self.assertIn("забагато запитів", result.notes[0])


class FreeIpApiTest(unittest.TestCase):
    def test_success(self) -> None:
        source, http = build(FreeIpApiSource,
                             [("freeipapi.com", fixture_json("freeipapi_success.json"))])
        result = source.lookup(LookupContext(IP))
        self.assertTrue(http.calls[0].startswith("https://"))
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key), ("UA-74", "chernihiv"))

    def test_garbage_answer(self) -> None:
        source, _ = build(FreeIpApiSource, [("freeipapi.com", b"<html>oops</html>")])
        result = source.lookup(LookupContext(IP))
        self.assertIsNotNone(result.error)


class MaxMindTest(unittest.TestCase):
    def test_success_with_basic_auth(self) -> None:
        source, http = build(MaxMindSource, [("geolite.info", fixture_json("maxmind_city.json"))])
        result = source.lookup(LookupContext(IP))
        self.assertEqual(http.auth[0], ("123", "secret"))
        obs = result.observations[0]
        self.assertEqual((obs.oblast_code, obs.city_key, obs.accuracy_radius_km),
                         ("UA-74", "nizhyn", 20))
        self.assertIn("r=20 км", result.summary)

    def test_wrong_key(self) -> None:
        err = HttpError(AUTH, status=401, body=fixture_bytes("maxmind_error_auth.json"))
        source, _ = build(MaxMindSource, [("geolite.info", err)])
        result = source.lookup(LookupContext(IP))
        self.assertIn("неправильний Account ID або License Key", result.notes[0])

    def test_not_built_without_key(self) -> None:
        settings = make_settings(maxmind_license_key="")
        names = [s.name for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertNotIn("maxmind", names)


class TerritoryTest(unittest.TestCase):
    def test_load(self) -> None:
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.csv"
            path.write_text("asn;oblast_codes\n64500;UA-74,32\n", encoding="utf-8")
            territory = Territory.load(path)
        self.assertEqual(territory.allowed(64500), {"UA-74", "UA-32"})
        self.assertIsNone(territory.allowed(1))


def full_rules(ip_api="ip_api_success.json"):
    return ripestat_rules() + [
        ("geolite.info", fixture_json("maxmind_city.json")),
        ("ip-api.com", fixture_json(ip_api)),
        ("freeipapi.com", fixture_json("freeipapi_success.json")),
    ]


def processor(rules, ptr=lambda ip: "static.example.net", **overrides) -> Processor:
    settings = make_settings(**overrides)
    http = FakeHttp(rules)
    sources = [s if s.name != "ptr" else PtrSource(settings, http, gazetteer(), resolver=ptr)
               for s in build_sources(settings, http, gazetteer())]
    return Processor(settings, gazetteer(), sources, Territory())


def entry(text="91.0.0.17"):
    from ip_geo_locator.input_reader import extract_network
    net, cidr = extract_network(text)
    return InputEntry(1, text, network=net, is_cidr=cidr)


class PipelineTest(unittest.TestCase):
    def test_all_sources(self) -> None:
        result = processor(full_rules()).process(entry())
        self.assertEqual(result.asn, "AS64500")
        self.assertEqual(result.provider, "ExampleNet LLC")
        self.assertEqual(result.network_type, NETWORK_FIXED)
        self.assertEqual(result.oblast.best.key, "UA-74")
        self.assertEqual(result.city.best.key, "nizhyn")
        self.assertGreater(result.oblast.best.probability, 0.9)

    def test_one_failing_source_does_not_stop_others(self) -> None:
        rules = [("ip-api.com", HttpError(TIMEOUT)), ("geolite.info", HttpError(AUTH))] \
            + full_rules()
        result = processor(rules).process(entry())
        self.assertEqual(result.oblast.best.key, "UA-74")
        joined = " / ".join(result.notes)
        self.assertIn("ip-api: таймаут", joined)
        self.assertIn("MaxMind:", joined)

    def test_mobile_operator(self) -> None:
        result = processor(full_rules("ip_api_mobile.json")).process(entry())
        self.assertEqual(result.network_type, NETWORK_MOBILE)
        self.assertIn("мобільний оператор", result.notes)

    def test_everything_offline(self) -> None:
        result = processor([("", HttpError(NETWORK))]).process(entry())
        self.assertIsNone(result.oblast.best)
        self.assertTrue(offline_suspected([result]))

    def test_private_without_requests(self) -> None:
        proc = processor([])
        result = proc.process(entry("192.168.1.1"))
        self.assertEqual(result.notes[0], "приватна / зарезервована")
        self.assertEqual(result.sources, [])


if __name__ == "__main__":
    unittest.main()


def kyiv_geo_rules(search=None):
    """RIPE data without any place, and both free geo services saying Kyiv."""
    empty = {"data": {"records": [], "irr_records": []}}
    rules = [("rest.db.ripe.net/search.json", search)] if search else []
    return rules + [
        ("network-info", fixture_json("ripestat_network_info.json")),
        ("as-overview", fixture_json("ripestat_as_overview.json")),
        ("whois/data.json", empty),
        ("ip-api.com", {"status": "success", "countryCode": "UA", "region": "30",
                        "regionName": "Kyiv City", "city": "Kyiv", "lat": 50.45,
                        "lon": 30.52, "isp": "x", "org": "x", "as": "AS64500 x",
                        "mobile": False, "proxy": False, "hosting": False}),
        ("freeipapi.com", {"countryCode": "UA", "cityName": "Kyiv",
                           "regionName": "Kyiv City", "latitude": 50.45,
                           "longitude": 30.52}),
    ]


class KyivDefaultTest(unittest.TestCase):
    def test_kyiv_only_from_geo_databases_gets_a_note(self) -> None:
        result = processor(kyiv_geo_rules(), maxmind_license_key="").process(entry())
        self.assertEqual(result.oblast.best.key, "UA-30")
        self.assertIn("Київ лише за геобазами", " / ".join(result.notes))
        whois = next(s for s in result.sources if s.source == "whois")
        self.assertEqual(whois.summary, "місто не вказано")

    def test_org_address_from_ripe_db_search_beats_kyiv_default(self) -> None:
        search = fixture_json("ripe_db_search.json")
        result = processor(kyiv_geo_rules(search), maxmind_license_key="").process(entry())
        self.assertEqual(result.oblast.best.key, "UA-23")
        self.assertNotIn("Київ лише за геобазами", " / ".join(result.notes))


class GlobalNetLikeTest(unittest.TestCase):
    """Geofeed says Kyiv, the org address and the observed path say Zaporizhzhia."""

    def test_sources_disagree_and_the_path_decides(self) -> None:
        from tests.test_traceroute import HOP_OWNER, OWNED, TARGET
        from ip_geo_locator.sources.traceroute import TracerouteSource
        search = fixture_json("ripe_db_search.json")
        rules = [("query-string=91.195.90.62", HOP_OWNER),
                 ("geofeed.example.org", b"91.0.0.0/24,UA,UA-30,Kyiv,02000\n")] \
            + kyiv_geo_rules(search)
        settings = make_settings(maxmind_license_key="")
        http = FakeHttp(rules)
        sources = [s for s in build_sources(settings, http, gazetteer()) if s.name != "ptr"]
        sources.append(TracerouteSource(
            settings, http, gazetteer(), command=["traceroute"],
            runner=lambda c, t: OWNED.replace(TARGET, "91.0.0.17")))
        result = Processor(settings, gazetteer(), sources, Territory()).process(entry())
        probs = {c.key: round(c.probability, 2) for c in result.oblast.candidates}
        self.assertEqual(result.oblast.best.key, "UA-23", probs)
        self.assertGreater(probs["UA-30"], 0.0)
        self.assertEqual(result.city.best.key, "zaporizhzhia")
        self.assertIn("джерела розходяться", " / ".join(result.notes))

