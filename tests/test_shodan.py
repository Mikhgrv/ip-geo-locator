"""Shodan source and the "Shodan decides" mode (no network)."""

from __future__ import annotations

import unittest
from unittest import mock

from tests.helpers import FakeHttp, gazetteer, make_settings
from tests.test_scoring import AgglomerationTest, obs
from ip_geo_locator.http import AUTH, NOT_FOUND, HttpError
from ip_geo_locator.scoring import ModelParams, score, shodan_split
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

    def test_shodan_suburb_beats_kyiv(self) -> None:
        # Lucky Net: Shodan says Ukrainka (Kyiv oblast), everything else says Kyiv
        votes = [obs("shodan", "UA-32", "ukrainka", 0.9, 0.8),
                 obs("whois", "UA-30", "kyiv", 0.51, 0.42),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertEqual(oblast.best.key, "UA-32")
        self.assertEqual(city.best.key, "ukrainka")

    def test_shodan_kyiv_keeps_suburbs(self) -> None:
        votes = [obs("shodan", "UA-30", "kyiv", 0.9, 0.8),
                 obs("whois", "UA-32", "ukrainka", 0.51, 0.42)]
        kept, overruled = shodan_split(votes, gazetteer())
        self.assertEqual(len(kept), 2)
        self.assertEqual(overruled, [])

    def test_unknown_village_takes_oblast_from_another_source(self) -> None:
        votes = [obs("shodan", None, "?mala-petrykivka", 0.9, 0.8),
                 obs("ip_api", "UA-12", "?mala-petrykivka", 0.65, 0.45),
                 obs("whois", "UA-30", "kyiv", 0.51, 0.42),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertEqual(oblast.best.key, "UA-12")
        self.assertEqual(city.best.key, "?mala-petrykivka")

    def test_unplaceable_shodan_city_is_not_kyiv(self) -> None:
        votes = [obs("shodan", None, "?nowhereivka", 0.9, 0.8),
                 obs("whois", "UA-30", "kyiv", 0.51, 0.42),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams(shodan_decisive=True))
        self.assertIsNone(oblast.best)
        self.assertEqual(city.best.key, "?nowhereivka")

    def test_petrykivka_is_known(self) -> None:
        self.assertEqual(gazetteer().city_oblast(gazetteer().find_city("Petrykivka")), "UA-12")

    def test_shodan_votes_when_not_decisive(self) -> None:
        oblast, _, _ = score(self.VOTES, gazetteer(), ModelParams(shodan_decisive=False))
        self.assertEqual(oblast.best.key, "UA-30")


PAGE = """<html><body><table class="table">
<tr><td>City</td><td><strong>Zaporizhzhia</strong></td></tr>
<tr><td>Country</td><td><strong>Ukraine</strong></td></tr>
<tr><td>Organization</td><td><strong>Gigabit-Online LLC</strong></td></tr>
</table></body></html>"""
PAGE_DIVS = """<div><label>City</label> <div class="v">Uman</div>
<label>Country</label> <div class="v">Ukraine</div></div>"""


def web(rules, **settings):
    import tempfile
    from pathlib import Path
    from ip_geo_locator.sources.shodan_web import ShodanWebSource
    if "output_dir" not in settings:
        settings["output_dir"] = Path(tempfile.mkdtemp(prefix="shodan-test-"))
    http = FakeHttp(rules)
    return ShodanWebSource(make_settings(**settings), http, gazetteer()), http


class ShodanWebTest(unittest.TestCase):
    def setUp(self) -> None:
        from ip_geo_locator.sources import shodan_web
        patcher = mock.patch.object(shodan_web.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_parse_table_and_divs(self) -> None:
        from ip_geo_locator.sources.shodan_web import parse_host_page
        self.assertEqual(parse_host_page(PAGE)["city"], "Zaporizhzhia")
        self.assertEqual(parse_host_page(PAGE)["organization"], "Gigabit-Online LLC")
        self.assertEqual(parse_host_page(PAGE_DIVS)["city"], "Uman")

    def test_city_from_page_and_cache(self) -> None:
        src, http = web([("www.shodan.io/host/", PAGE.encode())])
        result = src.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")
        self.assertEqual(result.observations[0].oblast_code, "UA-23")
        src.lookup(LookupContext(IP))
        self.assertEqual(len(http.calls), 1)  # cached within the run

    def test_requests_are_spaced(self) -> None:
        src, _ = web([("www.shodan.io/host/", PAGE.encode())], shodan_web_interval=10)
        src.lookup(LookupContext("91.0.0.1"))
        src.lookup(LookupContext("91.0.0.2"))
        waited = sum(call.args[0] for call in self.sleep.call_args_list)
        self.assertGreater(waited, 9)

    def test_challenge_three_times_turns_the_source_off(self) -> None:
        page = b"<html><title>Just a moment...</title>cf-challenge</html>"
        src, http = web([("www.shodan.io/host/", page)])
        first = src.lookup(LookupContext("91.0.0.1"))
        self.assertIn("перевірку або вхід", first.notes[0])
        self.assertEqual(first.summary, "не прочитано")
        src.lookup(LookupContext("91.0.0.2"))
        third = src.lookup(LookupContext("91.0.0.3"))
        self.assertIn("Shodan web недоступний", third.notes[0])
        fourth = src.lookup(LookupContext("91.0.0.4"))
        self.assertEqual(fourth.summary, "вимкнено")
        self.assertEqual(len(http.calls), 3)

    def test_device_banner_with_login_words_is_not_a_challenge(self) -> None:
        # a real host page shows the devices' banners: "Access denied", "Please log in"
        page = PAGE.replace("</table>", "</table><pre>HTTP/1.1 401 Access Denied\n"
                            "Please log in</pre>").encode()
        src, _ = web([("www.shodan.io/host/", page)])
        result = src.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")

    def test_good_page_resets_the_problem_count(self) -> None:
        src, http = web([])
        bad = b"<html>new layout</html>"
        for ip, page in (("91.0.0.1", bad), ("91.0.0.2", bad), ("91.0.0.3", PAGE.encode()),
                         ("91.0.0.4", bad), ("91.0.0.5", bad)):
            http.rules = [("www.shodan.io/host/", page)]
            result = src.lookup(LookupContext(ip))
        self.assertEqual(result.summary, "не прочитано")
        self.assertFalse(src._off)

    def test_rate_limit_backs_off_and_skips_the_address(self) -> None:
        from ip_geo_locator.http import RATE_LIMIT
        src, http = web([("www.shodan.io/host/", HttpError(RATE_LIMIT, "HTTP 429"))],
                        shodan_web_max_wait=0)
        result = src.lookup(LookupContext(IP))
        self.assertEqual(len(http.calls), 4)  # first try + 3 retries
        self.assertEqual(result.summary, "пропущено")
        self.assertFalse(src._off)
        waited = sum(call.args[0] for call in self.sleep.call_args_list)
        self.assertGreater(waited, 60 + 120 + 300 - 1)
        self.assertGreater(src.interval, 10)  # slower for the rest of the run

    def test_rate_limit_then_success(self) -> None:
        from ip_geo_locator.http import RATE_LIMIT
        src, http = web([], shodan_web_max_wait=0)
        replies = [HttpError(RATE_LIMIT, "HTTP 429"), PAGE.encode()]
        original = http.get

        def get(url, **kwargs):
            reply = replies.pop(0)
            http.rules = [("www.shodan.io/host/", reply)]
            return original(url, **kwargs)
        http.get = get
        result = src.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")

    def test_429_skips_the_address_at_once_by_default(self) -> None:
        from ip_geo_locator.http import RATE_LIMIT
        src, http = web([("www.shodan.io/host/", HttpError(RATE_LIMIT, "HTTP 429"))])
        result = src.lookup(LookupContext(IP))
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(result.summary, "пропущено")
        waited = sum(call.args[0] for call in self.sleep.call_args_list)
        self.assertLess(waited, 21)

    def test_wait_is_capped_by_max_wait(self) -> None:
        src, http = web([("www.shodan.io/host/", PAGE.encode())], shodan_web_timeout=30,
                        shodan_web_max_wait=20)
        seen = []
        original = http.get

        def get(url, **kwargs):
            seen.append(kwargs.get("timeout"))
            return original(url, **kwargs)
        http.get = get
        src.lookup(LookupContext(IP))
        self.assertEqual(seen, [20])

    def test_many_addresses_with_429_stop_the_source(self) -> None:
        from ip_geo_locator.http import RATE_LIMIT
        src, _ = web([("www.shodan.io/host/", HttpError(RATE_LIMIT, "HTTP 429"))])
        for i in range(10):
            result = src.lookup(LookupContext(f"91.0.0.{i}"))
        self.assertTrue(src._off)
        self.assertIn("недоступний", result.notes[0])

    def test_page_without_fields_is_tried_twice(self) -> None:
        src, http = web([])
        replies = [b"<html>cut</html>", PAGE.encode()]
        original = http.get

        def get(url, **kwargs):
            http.rules = [("www.shodan.io/host/", replies.pop(0))]
            return original(url, **kwargs)
        http.get = get
        result = src.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")

    def test_results_are_kept_between_runs(self) -> None:
        import tempfile
        from pathlib import Path
        folder = Path(tempfile.mkdtemp(prefix="shodan-test-"))
        first, http1 = web([("www.shodan.io/host/", PAGE.encode())], output_dir=folder)
        first.lookup(LookupContext(IP))
        second, http2 = web([("www.shodan.io/host/", PAGE.encode())], output_dir=folder)
        result = second.lookup(LookupContext(IP))
        self.assertEqual(result.observations[0].city_key, "zaporizhzhia")
        self.assertEqual((len(http1.calls), len(http2.calls)), (1, 0))

    def test_page_without_fields_is_reported_and_saved(self) -> None:
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            src, _ = web([("www.shodan.io/host/", b"<html>new layout</html>")],
                         output_dir=Path(tmp))
            result = src.lookup(LookupContext(IP))
            self.assertIn("не знайдено полів", result.notes[0])
            self.assertTrue((Path(tmp) / "shodan_pages" / f"{IP}.html").is_file())

    def test_no_information_page_is_not_a_problem(self) -> None:
        page = b"<html><h1>404: Not Found</h1><p>No information available for that IP.</p>"
        src, _ = web([("www.shodan.io/host/", page)])
        for i in range(4):
            result = src.lookup(LookupContext(f"91.0.0.{i}"))
        self.assertEqual(result.summary, "немає даних")
        self.assertFalse(src._off)

    def test_own_timeout(self) -> None:
        src, http = web([("www.shodan.io/host/", PAGE.encode())], shodan_web_timeout=45,
                        shodan_web_max_wait=0)
        seen = []
        original = http.get

        def get(url, **kwargs):
            seen.append(kwargs.get("timeout"))
            return original(url, **kwargs)
        http.get = get
        src.lookup(LookupContext(IP))
        self.assertEqual(seen, [45])

    def test_off_by_default_and_api_key_wins(self) -> None:
        names = [s.__class__.__name__ for s in build_sources(make_settings(), FakeHttp(),
                                                             gazetteer())]
        self.assertNotIn("ShodanWebSource", names)
        settings = make_settings(shodan_key="k")
        settings.services.update(shodan=True, shodan_web=True)
        names = [s.__class__.__name__ for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertIn("ShodanSource", names)
        self.assertNotIn("ShodanWebSource", names)
        settings = make_settings()
        settings.services["shodan_web"] = True
        names = [s.__class__.__name__ for s in build_sources(settings, FakeHttp(), gazetteer())]
        self.assertIn("ShodanWebSource", names)


if __name__ == "__main__":
    unittest.main()
