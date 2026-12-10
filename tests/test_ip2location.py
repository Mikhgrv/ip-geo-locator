"""Tests for the optional IP2Location LITE CSV source."""

from __future__ import annotations

import ipaddress
import tempfile
import unittest
from pathlib import Path

from tests.helpers import FakeHttp, gazetteer, make_settings
from ip_geo_locator.sources import LookupContext, build_sources
from ip_geo_locator.sources.ip2location import Ip2LocationSource, RangeCsv


def write_db(path: Path, ipv6: bool) -> None:
    """A synthetic DB3 file with many ranges so the binary search is exercised."""
    offset = (0xFFFF << 32) if ipv6 else 0
    lines = []
    for i in range(0, 60000):
        start = offset + i * 256
        lines.append(f'"{start}","{start + 255}","-","-","-","-"')
    target = int(ipaddress.ip_address("62.244.25.0")) + offset
    lines.append(f'"{target}","{target + 255}","UA","Ukraine","Kyiv Oblast","Ukrainka"')
    poland = int(ipaddress.ip_address("83.0.0.0")) + offset
    lines.append(f'"{poland}","{poland + 255}","PL","Poland","Mazowieckie","Warsaw"')
    if ipv6:
        v6 = int(ipaddress.ip_address("2a02:2378::"))
        lines.append(f'"{v6}","{v6 + 2**64}","UA","Ukraine","Chernihivska Oblast","Chernihiv"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class Ip2LocationTest(unittest.TestCase):
    def _source(self, path: Path) -> Ip2LocationSource:
        settings = make_settings(ip2location_file=path)
        return Ip2LocationSource(settings, FakeHttp(), gazetteer())

    def test_ipv4_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "IP2LOCATION-LITE-DB3.CSV"
            write_db(path, ipv6=False)
            self.assertFalse(RangeCsv(path).ipv6_file)
            source = self._source(path)
            obs = source.lookup(LookupContext("62.244.25.249")).observations[0]
            self.assertEqual((obs.oblast_code, obs.city_key), ("UA-32", "ukrainka"))
            result = source.lookup(LookupContext("83.0.0.7"))
            self.assertIn("за межами України", result.notes[0])
            self.assertEqual(source.lookup(LookupContext("0.0.1.5")).observations, [])
            self.assertEqual(source.lookup(LookupContext("2a02:2378::1")).observations, [])

    def test_ipv6_file_with_mapped_ipv4(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "IP2LOCATION-LITE-DB3.IPV6.CSV"
            write_db(path, ipv6=True)
            source = self._source(path)
            self.assertTrue(source.database.ipv6_file)
            obs = source.lookup(LookupContext("62.244.25.1")).observations[0]
            self.assertEqual(obs.city_key, "ukrainka")
            obs = source.lookup(LookupContext("2a02:2378::5")).observations[0]
            self.assertEqual(obs.city_key, "chernihiv")

    def test_not_used_without_file(self) -> None:
        names = [s.name for s in build_sources(make_settings(), FakeHttp(), gazetteer())]
        self.assertNotIn("ip2location", names)


if __name__ == "__main__":
    unittest.main()
