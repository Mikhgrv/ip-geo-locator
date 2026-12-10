"""Tests for the probability model."""

from __future__ import annotations

import unittest

from tests.helpers import gazetteer
from ip_geo_locator.models import Observation
from ip_geo_locator.scoring import ModelParams, combine, rounded_variants, score, Vote


def obs(source: str, oblast: str = None, city: str = None, r_obl: float = 0.8,
        r_city: float = 0.6, radius: int = None) -> Observation:
    return Observation(source, oblast, city, r_obl, r_city, accuracy_radius_km=radius)


NO_CORRECTION = ModelParams(correction_percent=0, city_count=460)


def total(level) -> float:
    return sum(c.probability for c in level.candidates) + level.other


class CombineTest(unittest.TestCase):
    def test_single_source_equals_r(self) -> None:
        oblast, _, _ = score([obs("whois", "UA-74", r_obl=0.85)], gazetteer(), NO_CORRECTION)
        self.assertAlmostEqual(oblast.best.probability, 0.85, places=9)
        self.assertAlmostEqual(oblast.other, 0.15, places=9)

    def test_two_independent_agreeing_sources_increase(self) -> None:
        one, _, _ = score([obs("whois", "UA-74")], gazetteer(), NO_CORRECTION)
        two, _, _ = score([obs("whois", "UA-74"), obs("ptr", "UA-74")], gazetteer(),
                          NO_CORRECTION)
        self.assertGreater(two.best.probability, one.best.probability)

    def test_conflicting_sources_split_mass(self) -> None:
        oblast, _, _ = score([obs("whois", "UA-74", r_obl=0.8), obs("ptr", "UA-32", r_obl=0.8)],
                             gazetteer(), NO_CORRECTION)
        probs = {c.key: c.probability for c in oblast.candidates}
        self.assertAlmostEqual(probs["UA-74"], probs["UA-32"], places=9)
        self.assertLess(probs["UA-74"], 0.8)

    def test_sum_is_one(self) -> None:
        cases = [
            [obs("whois", "UA-74", "chernihiv")],
            [obs("whois", "UA-74", "nizhyn"), obs("maxmind", "UA-32", "brovary"),
             obs("ip_api", "UA-30", "kyiv"), obs("freeipapi", "UA-74", "chernihiv")],
            [obs("geofeed", "UA-74", "?unknown village", r_obl=0.95, r_city=0.9)],
        ]
        for case in cases:
            oblast, city, _ = score(case, gazetteer(), ModelParams())
            self.assertAlmostEqual(total(oblast), 1.0, places=9)
            self.assertAlmostEqual(total(city), 1.0, places=9)

    def test_no_observations_unknown(self) -> None:
        oblast, city, _ = score([], gazetteer(), ModelParams())
        self.assertIsNone(oblast.best)
        self.assertIsNone(city.best)
        self.assertEqual(rounded_variants(oblast, 3), [])

    def test_combine_k_grows_with_many_names(self) -> None:
        votes = [Vote("a", str(i), 0.5) for i in range(5)]
        probs, other, dbg = combine(votes, 3)
        self.assertAlmostEqual(sum(probs.values()) + other, 1.0)
        self.assertGreaterEqual(dbg["k"], 6)


class CorrectionsTest(unittest.TestCase):
    def test_correction_percent_lowers_all(self) -> None:
        base, _, _ = score([obs("whois", "UA-74", r_obl=0.85)], gazetteer(), NO_CORRECTION)
        corr, _, _ = score([obs("whois", "UA-74", r_obl=0.85)], gazetteer(),
                           ModelParams(correction_percent=10))
        self.assertAlmostEqual(corr.best.probability, 0.85 * 0.9, places=9)
        self.assertLess(corr.best.probability, base.best.probability)

    def test_territory_constraint(self) -> None:
        observations = [obs("maxmind", "UA-30", "kyiv", r_obl=0.7)]
        free, _, _ = score(observations, gazetteer(), NO_CORRECTION)
        limited, city, _ = score(observations, gazetteer(), NO_CORRECTION,
                                 allowed_oblasts={"UA-74", "UA-32", "UA-59"})
        probs = {c.key: c.probability for c in limited.candidates}
        self.assertAlmostEqual(free.best.probability, 0.7, places=9)
        # outside the operator's territory is ruled out
        self.assertEqual(probs.get("UA-30", 0.0), 0.0)
        # the allowed oblasts nobody named are shown as equal candidates
        self.assertAlmostEqual(probs["UA-74"], probs["UA-59"], places=9)
        self.assertAlmostEqual(total(limited), 1.0, places=9)
        self.assertTrue(all(c.key != "kyiv" or c.probability == 0 for c in city.candidates))

    def test_territory_beats_unanimous_databases(self) -> None:
        votes = [obs("whois", "UA-23", "zaporizhzhia", 0.5, 0.4),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)] + AgglomerationTest.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams(), allowed_oblasts={"UA-23"})
        self.assertEqual(oblast.best.key, "UA-23")
        self.assertEqual(city.best.key, "zaporizhzhia")

    def test_mobile_correction(self) -> None:
        observations = [obs("ip_api", "UA-74", "nizhyn", r_obl=0.65, r_city=0.45)]
        fixed_o, fixed_c, _ = score(observations, gazetteer(), NO_CORRECTION)
        mob_o, mob_c, _ = score(observations, gazetteer(), NO_CORRECTION, mobile=True)
        self.assertAlmostEqual(mob_o.best.probability, 0.65 * 0.6, places=9)
        self.assertLess(mob_c.best.probability, 0.45 * 0.3 * 1.2)
        self.assertLess(mob_c.best.probability, fixed_c.best.probability / 2)
        # the city never exceeds its oblast
        self.assertLessEqual(mob_c.best.probability, mob_o.best.probability)

    def test_mobile_does_not_touch_whois(self) -> None:
        observations = [obs("whois", "UA-74", r_obl=0.85)]
        mob, _, _ = score(observations, gazetteer(), NO_CORRECTION, mobile=True)
        self.assertAlmostEqual(mob.best.probability, 0.85, places=9)

    def test_correlated_geoservices(self) -> None:
        geo = [obs("maxmind", "UA-74", r_obl=0.7), obs("ip_api", "UA-74", r_obl=0.7),
               obs("freeipapi", "UA-74", r_obl=0.7)]
        # registry data and the observed path are independent of each other
        indep = [obs("whois", "UA-74", r_obl=0.7), obs("traceroute", "UA-74", r_obl=0.7)]
        geo_o, _, _ = score(geo, gazetteer(), NO_CORRECTION)
        ind_o, _, _ = score(indep, gazetteer(), NO_CORRECTION)
        self.assertLess(geo_o.best.probability, ind_o.best.probability)
        self.assertLess(geo_o.best.probability, 0.99)


    def test_radius(self) -> None:
        near = score([obs("maxmind", "UA-74", "nizhyn", r_city=0.5, radius=20)],
                     gazetteer(), NO_CORRECTION)[1]
        mid = score([obs("maxmind", "UA-74", "nizhyn", r_city=0.5, radius=50)],
                    gazetteer(), NO_CORRECTION)[1]
        far = score([obs("maxmind", "UA-74", "nizhyn", r_city=0.5, radius=1000)],
                    gazetteer(), NO_CORRECTION)[1]
        self.assertGreater(near.best.probability, mid.best.probability)
        self.assertLess(near.best.probability, 0.8)  # below the oblast (0.8)
        self.assertIsNone(far.best)


class RoundingTest(unittest.TestCase):
    def test_rounded_sum_is_100(self) -> None:
        observations = [obs("whois", "UA-74", "nizhyn"), obs("maxmind", "UA-32", "brovary"),
                        obs("ip_api", "UA-30", "kyiv"), obs("freeipapi", "UA-74", "chernihiv"),
                        obs("ptr", "UA-74", "pryluky")]
        oblast, city, _ = score(observations, gazetteer(), ModelParams())
        for level in (oblast, city):
            for top in (1, 2, 3):
                variants = rounded_variants(level, top)
                self.assertEqual(sum(p for _, p in variants), 100)
                self.assertEqual(variants[-1][0], "інше")
                self.assertEqual(len(variants), min(top, len(level.candidates)) + 1)


if __name__ == "__main__":
    unittest.main()


class AgglomerationTest(unittest.TestCase):
    GEO = [obs("maxmind", "UA-30", "kyiv", 0.7, 0.5, radius=20),
           obs("ip_api", "UA-30", "kyiv", 0.65, 0.45),
           obs("freeipapi", "UA-30", "kyiv", 0.6, 0.4)]

    def test_suburb_not_crushed_by_kyiv_votes(self) -> None:
        suburb = obs("whois", "UA-32", "ukrainka", 0.85 * 0.6, 0.7 * 0.6)
        oblast, city, _ = score([suburb] + self.GEO, gazetteer(), ModelParams())
        probs = {c.key: c.probability for c in city.candidates}
        # registry and databases disagree: both stay clearly visible
        self.assertGreater(probs["ukrainka"], 0.2)
        self.assertGreater(probs["kyiv"], 0.2)
        self.assertAlmostEqual(total(city), 1.0, places=9)
        obl = {c.key: c.probability for c in oblast.candidates}
        self.assertAlmostEqual(probs["kyiv"], obl["UA-30"], places=9)

    def test_city_level_follows_oblast_level(self) -> None:
        votes = [obs("whois", "UA-23", "zaporizhzhia", 0.5, 0.4)] + self.GEO
        oblast, city, _ = score(votes, gazetteer(), ModelParams())
        for cand in city.candidates:
            obl = next(o.probability for o in oblast.candidates if o.key == cand.oblast_code)
            self.assertLessEqual(cand.probability, obl + 1e-9)

    def test_regional_whois_beats_kyiv_fallback(self) -> None:
        # Org address says Zaporizhzhia, three databases say Kyiv (their usual fallback)
        regional = obs("whois", "UA-23", "zaporizhzhia", 0.85 * 0.6, 0.7 * 0.6)
        oblast, city, debug = score([regional] + self.GEO, gazetteer(), ModelParams())
        self.assertEqual(oblast.best.key, "UA-23")
        self.assertEqual(city.best.key, "zaporizhzhia")
        self.assertTrue(any(row["kyiv_fallback"] for row in debug))
        self.assertAlmostEqual(total(oblast), 1.0, places=9)

    def test_no_source_decides_alone(self) -> None:
        # Geofeed says Kyiv, the org address says Zaporizhzhia: neither wins outright,
        # both stay visible, and the databases' Kyiv counts as their fallback.
        feed = obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)
        office = obs("whois", "UA-23", "zaporizhzhia", 0.85 * 0.6, 0.7 * 0.6)
        oblast, _, debug = score([feed, office] + self.GEO, gazetteer(), ModelParams())
        probs = {c.key: c.probability for c in oblast.candidates}
        self.assertGreater(probs["UA-30"], 0.1)
        self.assertGreater(probs["UA-23"], 0.1)
        self.assertTrue(any(row["geofeed_conflict"] for row in debug))
        self.assertTrue(any(row["kyiv_fallback"] for row in debug))

    def test_observed_path_breaks_the_tie(self) -> None:
        feed = obs("geofeed", "UA-30", "kyiv", 0.95, 0.9)
        office = obs("whois", "UA-23", "zaporizhzhia", 0.85 * 0.6, 0.7 * 0.6)
        path = obs("traceroute", "UA-23", "zaporizhzhia", 0.75, 0.55)
        oblast, city, _ = score([feed, office, path] + self.GEO, gazetteer(), ModelParams())
        self.assertEqual(oblast.best.key, "UA-23")
        self.assertEqual(city.best.key, "zaporizhzhia")
        probs = {c.key: c.probability for c in oblast.candidates}
        self.assertGreater(probs["UA-30"], 0.02)  # Kyiv stays a visible alternative

    def test_declared_only_never_reaches_100(self) -> None:
        votes = [obs("geofeed", "UA-71", "uman", 0.95, 0.9),
                 obs("whois", "UA-71", "uman", 0.85, 0.7)] + [
            obs(name, "UA-71", "uman", 0.7, 0.5) for name in ("maxmind", "ip_api")]
        oblast, city, _ = score(votes, gazetteer(), ModelParams())
        self.assertLessEqual(oblast.best.probability, 0.95 + 1e-9)
        self.assertLessEqual(city.best.probability, 0.95 + 1e-9)
        self.assertAlmostEqual(total(city), 1.0, places=9)

    def test_no_fallback_discount_for_other_cities(self) -> None:
        regional = obs("whois", "UA-23", "zaporizhzhia", 0.85 * 0.6, 0.7 * 0.6)
        kharkiv = [obs("maxmind", "UA-63", "kharkiv", 0.7, 0.5),
                   obs("ip_api", "UA-63", "kharkiv", 0.65, 0.45)]
        oblast, _, _ = score([regional] + kharkiv, gazetteer(), ModelParams())
        self.assertEqual(oblast.best.key, "UA-63")

    def test_only_geo_services_give_credit(self) -> None:
        votes = [obs("whois", "UA-30", "kyiv", 0.85, 0.7), obs("ptr", "UA-32", "boiarka")]
        _, city, _ = score(votes, gazetteer(), NO_CORRECTION)
        probs = {c.key: c.probability for c in city.candidates}
        # symmetric model without agglomeration credit: the stronger source wins clearly
        self.assertGreater(probs["kyiv"], probs["boiarka"])


class DisagreementNoteTest(unittest.TestCase):
    def test_registry_place_is_never_hidden(self) -> None:
        # 192.162.142.199: only the org address says Zaporizhzhia, all else says Kyiv
        from ip_geo_locator.models import IpResult
        from ip_geo_locator.runner import disagreement_note
        result = IpResult(1, "x", "192.0.2.1")
        result.observations = [
            obs("whois", "UA-23", "zaporizhzhia", 0.85 * 0.6, 0.7 * 0.6),
            obs("geofeed", "UA-30", "kyiv", 0.95, 0.9),
            obs("traceroute_net", "UA-30", "kyiv", 0.3, 0.22)] + AgglomerationTest.GEO
        result.oblast, result.city, _ = score(result.observations, gazetteer(), ModelParams())
        self.assertEqual(result.oblast.best.key, "UA-30")
        note = disagreement_note(result, gazetteer())
        self.assertIn("Запорізька", note)
        self.assertIn("whois", note)


class SmallPlaceTest(unittest.TestCase):
    VOTES = [obs("ip_api", "UA-71", "cherkasy", 0.65, 0.45),
             obs("freeipapi", "UA-71", "uman", 0.6, 0.4)]

    def test_small_place_is_preferred(self) -> None:
        _, city, debug = score(self.VOTES, gazetteer(), ModelParams())
        self.assertEqual(city.best.key, "uman")
        self.assertTrue(any(row["small_place"] for row in debug))

    def test_factor_one_turns_it_off(self) -> None:
        _, city, _ = score(self.VOTES, gazetteer(), ModelParams(small_place_factor=1.0))
        self.assertEqual(city.best.key, "cherkasy")

    def test_unknown_village_counts_as_small(self) -> None:
        votes = [obs("maxmind", "UA-46", "lviv", 0.7, 0.5),
                 Observation("freeipapi", "UA-46", "?horbachi", 0.6, 0.4, city_label="Horbachi")]
        _, city, _ = score(votes, gazetteer(), ModelParams())
        probs = {c.key: c.probability for c in city.candidates}
        self.assertGreater(probs["?horbachi"], probs["lviv"])


class LevelAgreementTest(unittest.TestCase):
    def test_best_city_lies_in_best_oblast(self) -> None:
        # 80.254.1.154: whois and FreeIPAPI say Zaporizhzhia, geofeed and two databases Kyiv
        votes = [obs("whois", "UA-23", "zaporizhzhia", 0.85, 0.7),
                 obs("freeipapi", "UA-23", "zaporizhzhia", 0.6, 0.4),
                 obs("geofeed", "UA-30", "kyiv", 0.95, 0.9),
                 obs("maxmind", "UA-30", "kyiv", 0.7, 0.5, radius=20),
                 obs("ip_api", "UA-30", "kyiv", 0.65, 0.45)]
        oblast, city, _ = score(votes, gazetteer(), ModelParams())
        self.assertEqual(city.best.oblast_code, oblast.best.key)
        self.assertAlmostEqual(total(city), 1.0, places=9)
