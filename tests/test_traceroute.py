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
 1  _gateway (192.168.0.1)  12.512 ms  12.700 ms  13.100 ms
 2  gw.teremki.kiev.ua (198.51.100.1)  13.401 ms  13.380 ms  13.900 ms
 3  dtel-ix.example.net (198.51.100.2)  14.200 ms  14.100 ms *
 4  gigabitonline.ix.net.ua (198.51.100.3)  15.802 ms  15.900 ms  16.000 ms
 5  198.51.100.4 (198.51.100.4)  16.300 ms  16.200 ms  16.250 ms
 6  {TARGET} ({TARGET})  16.513 ms  16.600 ms  16.700 ms
"""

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
        self.assertEqual(len(hops), 6)
        self.assertEqual(hops[1].host, "gw.teremki.kiev.ua")
        self.assertEqual(hops[5].ip, TARGET)
        self.assertAlmostEqual(hops[5].best, 16.513)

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
        self.assertEqual(hop_place(g, "gigabitonline.ix.net.ua"), "kyiv")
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
    def test_kyiv_trace(self) -> None:
        result = source(LINUX).lookup(LookupContext(TARGET))
        self.assertIsNone(result.error)
        # 16.5 ms to the target, 12.5 ms own access latency -> about 4 ms -> <= ~500 km
        self.assertAlmostEqual(result.info["excess_ms"], 4.0, places=1)
        allowed = set(result.info["allowed_oblasts"])
        self.assertIn("UA-30", allowed)
        self.assertNotIn("UA-21", allowed)  # Uzhhorod is ~650 km away
        self.assertEqual(result.observations[0].city_key, "kyiv")
        self.assertIn("ix.net.ua", result.info["hop"])

    def test_target_silent_still_uses_last_named_hop(self) -> None:
        text = "\n".join(LINUX.splitlines()[:5])
        result = source(text).lookup(LookupContext(TARGET))
        self.assertNotIn("allowed_oblasts", result.info)
        self.assertIn("ціль не відповіла", result.summary)
        self.assertEqual(result.observations[0].city_key, "kyiv")

    def test_no_program(self) -> None:
        src = TracerouteSource(make_settings(), FakeHttp(), gazetteer(),
                               runner=lambda c, t: "", command=[])
        result = src.lookup(LookupContext(TARGET))
        self.assertIsNone(result.error)
        self.assertEqual(result.observations, [])

    def test_vantage_coordinates(self) -> None:
        src = source(LINUX, traceroute_vantage="49.84,24.03")  # Lviv
        result = src.lookup(LookupContext(TARGET))
        self.assertIn("UA-46", result.info["allowed_oblasts"])
        self.assertNotIn("UA-09", result.info["allowed_oblasts"])

    def test_constraints_intersect(self) -> None:
        trace = SourceResult(source="traceroute", info={"allowed_oblasts": ["UA-30", "UA-32"]})
        self.assertEqual(combine_constraints({"UA-32", "UA-23"}, [trace]), {"UA-32"})
        self.assertEqual(combine_constraints({"UA-23"}, [trace]), {"UA-30", "UA-32"})
        self.assertEqual(combine_constraints(None, [trace]), {"UA-30", "UA-32"})
        self.assertIsNone(combine_constraints(None, []))


if __name__ == "__main__":
    unittest.main()
