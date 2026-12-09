"""Tests for input_reader."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import tests.helpers  # noqa: F401  # adds src/ to sys.path
from ip_geo_locator.input_reader import extract_network, parse_lines, read_input


class ExtractTest(unittest.TestCase):
    def test_ipv4(self) -> None:
        net, cidr = extract_network("91.1.2.17")
        self.assertEqual(str(net.network_address), "91.1.2.17")
        self.assertFalse(cidr)

    def test_ipv6(self) -> None:
        net, cidr = extract_network("2001:67c:2e8:22::c100:68b")
        self.assertEqual(str(net.network_address), "2001:67c:2e8:22::c100:68b")
        self.assertFalse(cidr)

    def test_cidr(self) -> None:
        net, cidr = extract_network("91.1.2.17/22")
        self.assertEqual(str(net), "91.1.0.0/22")
        self.assertTrue(cidr)

    def test_ipv6_cidr(self) -> None:
        net, cidr = extract_network("2a00:1234::/32")
        self.assertEqual(str(net), "2a00:1234::/32")
        self.assertTrue(cidr)

    def test_log_line(self) -> None:
        line = '2024-05-01 12:00:01 GET /index.html from 31.43.0.1:51234 "Mozilla/5.0"'
        net, _ = extract_network(line)
        self.assertEqual(str(net.network_address), "31.43.0.1")

    def test_ipv6_in_log_line(self) -> None:
        net, _ = extract_network("[2024-05-01 12:00:01] client=2a02:2378::1 ok")
        self.assertEqual(str(net.network_address), "2a02:2378::1")

    def test_garbage(self) -> None:
        self.assertIsNone(extract_network("999.1.1.1 hello")[0])
        self.assertIsNone(extract_network("hello world 12:30:45")[0])


class ParseTest(unittest.TestCase):
    def test_comments_empty_duplicates_invalid(self) -> None:
        lines = ["# comment", "", "8.8.8.8", "not an ip", "8.8.8.8", "  1.1.1.1  ",
                 "10.0.0.1"]
        entries, warnings = parse_lines(lines)
        self.assertEqual(warnings, [])
        self.assertEqual([e.display for e in entries],
                         ["8.8.8.8", "not an ip", "1.1.1.1", "10.0.0.1"])
        self.assertEqual(entries[0].duplicates, [5])
        self.assertIsNotNone(entries[1].error)
        self.assertIn("4", entries[1].error)
        self.assertTrue(entries[0].is_public)
        self.assertFalse(entries[3].is_public)

    def test_private_and_reserved(self) -> None:
        entries, _ = parse_lines(["127.0.0.1", "192.168.0.1", "100.64.1.1", "::1",
                                  "fe80::1", "240.0.0.1"])
        self.assertTrue(all(not e.is_public for e in entries))

    def test_max_addresses(self) -> None:
        entries, warnings = parse_lines(["1.1.1.1", "8.8.8.8", "9.9.9.9"], max_addresses=2)
        self.assertEqual(len(entries), 2)
        self.assertEqual(len(warnings), 1)

    def test_read_file_with_bom(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ips.txt"
            path.write_text("﻿8.8.8.8\r\n1.1.1.1\r\n", encoding="utf-8")
            entries, _ = read_input(path)
        self.assertEqual([e.display for e in entries], ["8.8.8.8", "1.1.1.1"])


if __name__ == "__main__":
    unittest.main()
