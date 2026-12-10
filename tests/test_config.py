"""Tests for config.ini / keys.ini loading."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ROOT
from ip_geo_locator.config import (
    ConfigError, describe_sources, ensure_local_config, load_settings,
)


class ConfigTest(unittest.TestCase):
    def test_shipped_config_loads(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MAXMIND_ACCOUNT_ID", None)
            os.environ.pop("MAXMIND_LICENSE_KEY", None)
            settings = load_settings(ROOT / "config.ini")
        self.assertEqual(settings.r("geofeed", "oblast"), 0.95)
        self.assertEqual(settings.csv_delimiter, ";")
        self.assertIn(15895, settings.mobile_asns)
        self.assertTrue(settings.enabled("ip_api"))

    def _write(self, tmp: str, text: str, keys: str = "") -> Path:
        path = Path(tmp) / "config.ini"
        path.write_text(text, encoding="utf-8")
        if keys:
            (Path(tmp) / "keys.ini").write_text(keys, encoding="utf-8")
        return path

    def test_bad_reliability_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[model]\nwhois_city = 1.5\n")
            with self.assertRaises(ConfigError) as ctx:
                load_settings(path)
        self.assertIn("[model] whois_city", str(ctx.exception))

    def test_local_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[services]\ntimeout_seconds = 10\n")
            (Path(tmp) / "config.local.ini").write_text(
                "[services]\ntimeout_seconds = 25\n", encoding="utf-8")
            self.assertEqual(load_settings(path).timeout_seconds, 25)

    def test_local_template_is_valid_and_kept(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[services]\ntimeout_seconds = 10\n")
            local = ensure_local_config(path)
            self.assertEqual(load_settings(path).timeout_seconds, 10)
            local.write_text("[services]\ntimeout_seconds = 30\n", encoding="utf-8")
            ensure_local_config(path)  # never overwrites
            self.assertEqual(load_settings(path).timeout_seconds, 30)

    def test_bad_bool(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[services]\nptr = можливо\n")
            with self.assertRaises(ConfigError):
                load_settings(path)

    def test_missing_territory_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[territory]\nfile = nope.csv\n")
            with self.assertRaises(ConfigError):
                load_settings(path)

    def test_keys_file_and_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[services]\nptr = ні\n",
                               "[maxmind]\naccount_id = 1\nlicense_key = k\n")
            with mock.patch.dict(os.environ, {"MAXMIND_ACCOUNT_ID": "",
                                              "MAXMIND_LICENSE_KEY": ""}):
                settings = load_settings(path)
            self.assertEqual(settings.maxmind_key_origin, "keys.ini")
            self.assertFalse(settings.enabled("ptr"))
            with mock.patch.dict(os.environ, {"MAXMIND_ACCOUNT_ID": "2",
                                              "MAXMIND_LICENSE_KEY": "e"}):
                settings = load_settings(path)
            self.assertEqual(settings.maxmind_account_id, "2")

    def test_describe_without_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "")
            with mock.patch.dict(os.environ, {"MAXMIND_ACCOUNT_ID": "",
                                              "MAXMIND_LICENSE_KEY": ""}):
                lines = describe_sources(load_settings(path))
        self.assertTrue(any("MaxMind: вимкнено, немає ключа" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
