"""Round data: parsing, validation, and RBE / cash / duration against BloonsWiki's published numbers."""

import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from btd6_overlay.bloons import bloon_rbe, cash_multiplier, health_multiplier, parse_bloon_id
from btd6_overlay.data import (
    BUNDLED_DATA_DIR,
    DatasetError,
    discover_round_sets,
    load_round_set,
    parse_round_set,
)

FIXTURES = Path(__file__).parent / "fixtures"


class ParseBloonIdTest(unittest.TestCase):
    def test_compound_game_ids(self):
        self.assertEqual(parse_bloon_id("CeramicRegrowFortifiedCamo"), ("Ceramic", True, True, True))
        self.assertEqual(parse_bloon_id("DdtFortifiedCamo"), ("Ddt", True, False, True))
        self.assertEqual(parse_bloon_id("Bfb"), ("Bfb", False, False, False))

    def test_readable_forms_and_case(self):
        self.assertEqual(parse_bloon_id("Fortified Camo Lead"), ("Lead", True, False, True))
        self.assertEqual(parse_bloon_id("camo regrow purple"), ("Purple", True, True, False))
        self.assertEqual(parse_bloon_id("MOAB"), ("Moab", False, False, False))
        self.assertEqual(parse_bloon_id("zomg_fortified"), ("Zomg", False, False, True))

    def test_unknown(self):
        for bad in ("", "Camo", "Orange", "RedBlue", "Fortified"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_bloon_id(bad)


class RulesTest(unittest.TestCase):
    def test_classic_rbe(self):
        expected = {"Red": 1, "Pink": 5, "Black": 11, "Zebra": 23, "Lead": 23, "Rainbow": 47,
                    "Ceramic": 104, "Moab": 616, "Bfb": 3164, "Zomg": 16656, "Ddt": 816, "Bad": 55760}
        for key, rbe in expected.items():
            with self.subTest(key=key):
                self.assertEqual(bloon_rbe(key, 40), rbe)

    def test_fortified(self):
        self.assertEqual(bloon_rbe("Lead", 40, fortified=True), 26)
        self.assertEqual(bloon_rbe("Ceramic", 40, fortified=True), 114)
        self.assertEqual(bloon_rbe("Red", 40, fortified=True), 1)  # cannot be fortified

    def test_super_ceramics_from_round_81(self):
        self.assertEqual(bloon_rbe("Ceramic", 80), 104)
        self.assertEqual(bloon_rbe("Ceramic", 81), 68)  # 60 health + one-child chain of 8
        self.assertEqual(bloon_rbe("Ceramic", 81, fortified=True), 128)

    def test_multipliers_are_continuous(self):
        for boundary in (80, 100, 124, 150, 250, 300, 400, 500):
            with self.subTest(boundary=boundary):
                step = health_multiplier(boundary + 1) - health_multiplier(boundary)
                self.assertGreater(step, 0)
                self.assertLessEqual(step, 5)
        self.assertEqual(health_multiplier(80), 1)
        self.assertEqual(health_multiplier(100), Fraction(7, 5))
        self.assertEqual(cash_multiplier(50), 1)
        self.assertEqual(cash_multiplier(51), Fraction(1, 2))
        self.assertEqual(cash_multiplier(141), Fraction(1, 50))


class BundledDataTest(unittest.TestCase):
    """Every round of the bundled sets must match the numbers the wiki publishes."""

    def check_against_wiki(self, set_id):
        rs = load_round_set(BUNDLED_DATA_DIR / f"{set_id}.json")
        wiki = json.loads((FIXTURES / f"wiki_{set_id}_stats.json").read_text(encoding="utf-8"))["rounds"]
        self.assertEqual((rs.first_round, rs.last_round), (1, 140))
        self.assertEqual(len(wiki), 140)
        for rnd in rs.rounds:
            published = wiki[str(rnd.number)]
            with self.subTest(set=set_id, round=rnd.number):
                self.assertEqual(rnd.rbe, published["rbe"])
                self.assertAlmostEqual(rnd.cash, published["cash_pops"], delta=0.011)
                self.assertEqual(rnd.end_bonus, published["cash_round_end"])
                self.assertAlmostEqual(rnd.duration, published["duration"], delta=0.0051)

    def test_default_matches_wiki(self):
        self.check_against_wiki("default")

    def test_abr_matches_wiki(self):
        self.check_against_wiki("abr")

    def test_known_rounds(self):
        rs = load_round_set(BUNDLED_DATA_DIR / "default.json")
        r40 = rs.get(40)
        self.assertEqual([(s.label, s.count) for s in r40.stacks], [("MOAB", 1)])
        self.assertEqual(r40.rbe, 616)
        # Round 63's three ceramic groups are combined into one stack.
        r63 = rs.get(63)
        self.assertEqual([(s.label, s.count) for s in r63.stacks], [("Lead", 75), ("Ceramic", 122)])
        self.assertEqual(len(r63.stacks[1].groups), 3)
        self.assertEqual(sum(s.rbe for s in r63.stacks), r63.rbe)
        r24 = rs.get(24)
        self.assertTrue(r24.has_camo)
        self.assertIsNone(rs.get(141))
        self.assertEqual(rs.clamp(500), 140)

    def test_flags(self):
        rs = load_round_set(BUNDLED_DATA_DIR / "default.json")
        self.assertFalse(rs.get(1).has_camo or rs.get(1).has_regrow or rs.get(1).has_fortified)
        r90 = rs.get(90)  # Fortified Camo Regrow Leads and Camo DDTs
        self.assertTrue(r90.has_camo and r90.has_regrow and r90.has_fortified and r90.has_moab_class)

    def test_source_attribution(self):
        for set_id in ("default", "abr"):
            rs = load_round_set(BUNDLED_DATA_DIR / f"{set_id}.json")
            self.assertIn("bloonswiki.com", rs.source["url"])
            self.assertEqual(rs.source["license"], "CC BY-NC-SA 4.0")


class FormatTest(unittest.TestCase):
    def test_wiki_export_format_equals_normalised(self):
        """A round set in the game's compound-id layout loads to the same rounds."""
        normal = load_round_set(BUNDLED_DATA_DIR / "default.json")
        raw = {"rounds": []}
        for rnd in normal.rounds:
            groups = []
            for g in rnd.groups:
                name = g.bloon + ("Regrow" if g.regrow else "") + ("Fortified" if g.fortified else "") + (
                    "Camo" if g.camo else "")
                groups.append({"bloon": name, "count": g.count, "start": g.start, "duration": g.duration})
            raw["rounds"].append({"bloonGroups": groups})
        exported = parse_round_set(raw, set_id="export")
        self.assertEqual(exported.rounds, normal.rounds)
        self.assertEqual(exported.name, "export")

    def test_minimal_forms(self):
        rs = parse_round_set([[{"bloon": "Red"}], {"groups": []}], set_id="tiny")
        self.assertEqual(rs.get(1).bloon_count, 1)
        self.assertEqual(rs.get(2).stacks, ())
        rs = parse_round_set({"first_round": 6, "rounds": [{"round": 6, "groups": [{"bloon": "Blue", "count": 3}]}]},
                             set_id="later")
        self.assertEqual((rs.first_round, rs.last_round, rs.get(6).rbe), (6, 6, 6))

    def test_errors(self):
        cases = {
            "unknown bloon": {"rounds": [[{"bloon": "Orange", "count": 1}]]},
            "bad count": {"rounds": [[{"bloon": "Red", "count": -1}]]},
            "count not int": {"rounds": [[{"bloon": "Red", "count": "5"}]]},
            "missing bloon": {"rounds": [[{"count": 5}]]},
            "bad flag": {"rounds": [[{"bloon": "Red", "camo": "yes"}]]},
            "negative duration": {"rounds": [[{"bloon": "Red", "duration": -1}]]},
            "out of order": {"rounds": [{"round": 2, "groups": []}]},
            "no rounds": {"rounds": []},
            "not a set": {"name": "x"},
        }
        for name, doc in cases.items():
            with self.subTest(name), self.assertRaises(DatasetError):
                parse_round_set(doc, set_id="bad")

    def test_explicit_flags_add_to_compound_id(self):
        rs = parse_round_set([[{"bloon": "LeadCamo", "fortified": True, "count": 2}]], set_id="x")
        g = rs.get(1).groups[0]
        self.assertEqual((g.bloon, g.camo, g.regrow, g.fortified), ("Lead", True, False, True))
        self.assertEqual(rs.get(1).rbe, 52)


class DiscoveryTest(unittest.TestCase):
    def test_user_set_overrides_bundled_and_bad_files_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "mine.json").write_text(json.dumps(
                {"id": "default", "name": "My default", "rounds": [[{"bloon": "Red"}]]}), encoding="utf-8")
            (tmp / "broken.json").write_text("{not json", encoding="utf-8")
            (tmp / "custom.json").write_text(json.dumps({"rounds": [[{"bloon": "Bad"}]]}), encoding="utf-8")
            sets, errors = discover_round_sets([BUNDLED_DATA_DIR, tmp, tmp / "missing"])
        ids = [s.id for s in sets]
        self.assertEqual(ids[0], "default")
        self.assertEqual(sets[0].name, "My default")
        self.assertIn("abr", ids)
        self.assertIn("custom", ids)
        self.assertEqual(len(errors), 1)
        self.assertIn("broken.json", errors[0])
        self.assertIn("invalid JSON", errors[0])


if __name__ == "__main__":
    unittest.main()
