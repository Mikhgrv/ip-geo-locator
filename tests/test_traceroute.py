"""Tests for the optional traceroute source (no real traceroute is run)."""

from __future__ import annotations

import unittest

from tests.helpers import FakeHttp, gazetteer, make_settings
from ip_geo_locator.sources import LookupContext
from ip_geo_locator.sources.traceroute import (
    TracerouteSource, distance_km, hop_place, oblasts_within, parse_trace, OBLAST_CENTRES,
)
from ip_geo_locator.runner import combine_constraints
from ip_geo_locator.models import SourceResult

TARGET = "192.0.2.199"

LINUX = f"""traceroute to {TARGET} ({TARGET}), 20 hops max, 60 byte packets
 1  unifi.localdomain (192.168.1.1)  12.735 ms  12.678 ms  12.661 ms
 2  10.20.70.1 (10.20.70.1)  12.630 ms  12.613 ms  12.599 ms
 3  local-gw.46.teremki.kiev.ua (198.51.100.1)  12.578 ms  12.555 ms  12.533 ms
 4  inet-ua.teremki.net.ua (198.51.100.2)  12.514 ms  12.494 ms  12.477 ms
 5  et-40g-dtel-ix.l9.gw.as6723.net (198.51.100.3)  12.365 ms  12.350 ms  12.340 ms
 6  gigabitonline-10G-gw.ix.net.ua (198.51.100.4)  12.409 ms  6.881 ms  6.810 ms
 7  198.51.100.5 (198.51.100.5)  15.710 ms  16.403 ms  15.669 ms
 8  {TARGET} ({TARGET})  16.377 ms  16.360 ms *
"""

#: A trace whose last routers carry a regional name after the exchange point.
REGIONAL = LINUX.replace("198.51.100.5 (198.51.100.5)", "core1.example.zp.ua (198.51.100.5)")

WINDOWS_UK = f"""
Трасування маршруту до {TARGET} з максимальною кількістю переходів 20

  1    <1 мс    <1 мс    <1 мс  192.168.0.1
  2     9 мс     8 мс     9 мс  core.example.zp.ua [198.51.100.9]
  3     *        *        *     Перевищено інтервал очікування для запиту.
  4    14 мс    15 мс    14 мс  {TARGET}

Трасування завершено.
"""

TRACEPATH = f""" 1?: [LOCALHOST]                      pmtu 1500
 1:  _gateway                                              1.012ms
 1:  _gateway                                              0.950ms
 2:  odesa-core.example.net                               11.500ms
 3:  {TARGET}                                             12.100ms reached
"""


def source(output: str, **settings) -> TracerouteSource:
    return TracerouteSource(make_settings(**settings), FakeHttp(), gazetteer(),
                            runner=lambda cmd, timeout: output, command=["traceroute"])


class ParseTest(unittest.TestCase):
    def test_linux(self) -> None:
        hops = parse_trace(LINUX)
        self.assertEqual(len(hops), 8)
        self.assertEqual(hops[2].host, "local-gw.46.teremki.kiev.ua")
        self.assertEqual(hops[7].ip, TARGET)
        self.assertAlmostEqual(hops[7].best, 16.360)
        self.assertAlmostEqual(hops[5].best, 6.810)

    def test_windows_ukrainian(self) -> None:
        hops = parse_trace(WINDOWS_UK)
        self.assertEqual([h.number for h in hops], [1, 2, 3, 4])
        self.assertEqual(hops[0].best, 1.0)
        self.assertEqual(hops[1].host, "core.example.zp.ua")
        self.assertEqual(hops[1].ip, "198.51.100.9")
        self.assertIsNone(hops[2].best)
        self.assertEqual(hops[3].ip, TARGET)

    def test_tracepath(self) -> None:
        hops = parse_trace(TRACEPATH)
        self.assertEqual([h.number for h in hops], [1, 2, 3])
        self.assertAlmostEqual(hops[0].best, 0.95)
        self.assertEqual(hops[2].ip, TARGET)


class PlaceTest(unittest.TestCase):
    def test_hop_names(self) -> None:
        g = gazetteer()
        # an exchange point is where traffic is handed over, not where the target is
        self.assertIsNone(hop_place(g, "gigabitonline-10G-gw.ix.net.ua"))
        self.assertEqual(hop_place(g, "core.example.zp.ua"), "zaporizhzhia")
        self.assertEqual(hop_place(g, "odesa-core.example.net"), "odesa")
        self.assertIsNone(hop_place(g, "be1.core.example.net"))

    def test_distance_bound(self) -> None:
        kyiv = OBLAST_CENTRES["UA-30"]
        self.assertAlmostEqual(distance_km(kyiv, OBLAST_CENTRES["UA-46"]), 470, delta=15)
        near = oblasts_within(kyiv, 100)
        self.assertIn("UA-30", near)
        self.assertIn("UA-32", near)
        self.assertNotIn("UA-23", near)
        self.assertNotIn("UA-46", near)


class SourceTest(unittest.TestCase):
    def test_exchange_hop_is_not_a_vote(self) -> None:
        result = source(LINUX).lookup(LookupContext(TARGET))
        self.assertIsNone(result.error)
        # Baseline is the fastest answer of any router (6.8 ms), not the first hop:
        # 16.4 - 6.8 = 9.6 ms, so the bound stays loose and excludes nothing near.
        self.assertAlmostEqual(result.info["baseline_ms"], 6.81)
        self.assertAlmostEqual(result.info["excess_ms"], 9.55, places=2)
        self.assertEqual(result.observations, [])
        self.assertEqual(result.info["exchange_hop"], 6)
        self.assertIn("обмін у Києві", result.summary)

    def test_regional_router_after_exchange_votes(self) -> None:
        result = source(REGIONAL).lookup(LookupContext(TARGET))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")

    def test_own_side_routers_never_vote(self) -> None:
        # teremki.kiev.ua is our own provider, before the exchange point
        text = LINUX.replace("6.881 ms  6.810 ms", "12.4 ms  12.4 ms")
        result = source(text, traceroute_baseline_ms=12.4).lookup(LookupContext(TARGET))
        self.assertEqual(result.observations, [])
        self.assertIn("UA-30", result.info["allowed_oblasts"])
        self.assertNotIn("UA-21", result.info["allowed_oblasts"])

    def test_target_silent_still_uses_last_named_hop(self) -> None:
        text = "\n".join(REGIONAL.splitlines()[:8])
        result = source(text).lookup(LookupContext(TARGET))
        self.assertNotIn("allowed_oblasts", result.info)
        self.assertIn("ціль не відповіла", result.summary)
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")

    def test_no_program(self) -> None:
        src = TracerouteSource(make_settings(), FakeHttp(), gazetteer(),
                               runner=lambda c, t: "", command=[])
        result = src.lookup(LookupContext(TARGET))
        self.assertIsNone(result.error)
        self.assertEqual(result.observations, [])

    def test_vantage_coordinates(self) -> None:
        src = source(LINUX, traceroute_vantage="49.84,24.03",  # Lviv
                     traceroute_baseline_ms=12.4)
        result = src.lookup(LookupContext(TARGET))
        self.assertIn("UA-46", result.info["allowed_oblasts"])
        self.assertNotIn("UA-09", result.info["allowed_oblasts"])

    def test_constraints_intersect(self) -> None:
        trace = SourceResult(source="traceroute", info={"allowed_oblasts": ["UA-30", "UA-32"]})
        self.assertEqual(combine_constraints({"UA-32", "UA-23"}, [trace]), {"UA-32"})
        self.assertEqual(combine_constraints({"UA-23"}, [trace]), {"UA-30", "UA-32"})
        self.assertEqual(combine_constraints(None, [trace]), {"UA-30", "UA-32"})
        self.assertIsNone(combine_constraints(None, []))


HOP_OWNER = {"objects": {"object": [
    {"type": "inetnum", "attributes": {"attribute": [
        {"name": "inetnum", "value": "91.195.88.0 - 91.195.91.255"},
        {"name": "netname", "value": "EXAMPLE-NET"},
        {"name": "org", "value": "ORG-EX9-RIPE"}]}},
    {"type": "organisation", "attributes": {"attribute": [
        {"name": "organisation", "value": "ORG-EX9-RIPE"},
        {"name": "address", "value": "Zaporizhzhia, Ukraine"}]}}]}}

#: Like the real trace: after the Kyiv exchange the traffic enters a router whose
#: network is registered in Zaporizhzhia.
OWNED = LINUX.replace("198.51.100.5 (198.51.100.5)", "91.195.90.62 (91.195.90.62)")


class PathOwnerTest(unittest.TestCase):
    def test_router_network_after_exchange_votes(self) -> None:
        http = FakeHttp([("query-string=91.195.90.62", HOP_OWNER)])
        src = TracerouteSource(make_settings(), http, gazetteer(),
                               runner=lambda c, t: OWNED, command=["traceroute"])
        result = src.lookup(LookupContext(TARGET))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")
        self.assertIn("EXAMPLE-NET", result.observations[0].details)
        self.assertIn("власник вузла: Запоріжжя", result.summary)
        self.assertEqual(result.observations[0].source, "traceroute_net")
        # private and documentation addresses are never looked up
        self.assertEqual(http.calls, [
            "https://rest.db.ripe.net/search.json?query-string=91.195.90.62&source=RIPE"])

    def test_lookup_failure_is_quiet(self) -> None:
        src = TracerouteSource(make_settings(), FakeHttp(), gazetteer(),
                               runner=lambda c, t: OWNED, command=["traceroute"])
        result = src.lookup(LookupContext(TARGET))
        self.assertIsNone(result.error)
        self.assertEqual(result.observations, [])


if __name__ == "__main__":
    unittest.main()
