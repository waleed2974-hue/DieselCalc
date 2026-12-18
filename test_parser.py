"""
test_parser.py - run with:  python test_parser.py

Checks the 17/11/26 sample data through the local parser:
  - 1 driver (Naresh Kumar)
  - 2 trips (Muscat -> Oman, Dip Tecno park -> Dubai DCC)
  - "Back Load" attaches to the trip above it, extra-info lines shown but not counted
  - norm / diff / status calculated correctly
  - new back-load and waiting-time rules, plus a no-rule baseline
"""

import json
import os
import unittest
from unittest.mock import patch

from core import (
    AiError, DEFAULT_NORMS, Database, Norm, analyze_text,
    ask_groq_for_route, calculate, clarify_with_groq, get_groq_api_key, match_route,
    parse_local, render_clarified,
)

SAMPLE_17_11_26 = """Naresh Kumar 687 liter
Alain Coca-Cola to Muscat
Alain Coca-Cola to Dip Tecno park
Back Load crown to Alain

Oman Received Diesel 346 liter
Oman Return Diesel 346 liter
MRV 0 liter"""

SAMPLE_KHURRAM = """Khurram Shahzad 430 liter
Al Ain Coca-Cola to DIP Techno Park
Back Load can pack to Al Ain
Al Ain Coca-Cola to DIP
Back Load crown to Al Ain"""


class ParserTests(unittest.TestCase):
    def setUp(self):
        # In-memory SQLite: gets the same default norm scale as the real app.
        self.db = Database(":memory:")
        self.norms = self.db.get_norms()

    def tearDown(self):
        self.db.close()

    def test_default_norms_loaded(self):
        self.assertEqual(len(self.norms), len(DEFAULT_NORMS))
        self.assertEqual(
            [n.route for n in self.norms], [n[0] for n in DEFAULT_NORMS]
        )

    def test_alias_matching(self):
        self.assertEqual(match_route("Muscat", self.norms), "Oman")
        self.assertEqual(match_route("dip tecno park", self.norms), "Dubai DCC")
        self.assertEqual(match_route("RAK", self.norms), "Ras Al Khaimah")
        self.assertIsNone(match_route("Atlantis", self.norms))

    def test_fuzzy_matching(self):
        # A small typo should still find the right route (cutoff 0.8).
        self.assertEqual(match_route("MUsccat", self.norms), "Oman")

    def test_sample_driver_and_trip_counts(self):
        drivers, extras, unmatched = parse_local(SAMPLE_17_11_26, self.norms)

        self.assertEqual(len(drivers), 1)
        self.assertEqual(drivers[0].name, "Naresh Kumar")
        self.assertEqual(len(drivers[0].trips), 2)  # Back Load is not a separate trip
        self.assertFalse(drivers[0].trips[0].has_backload)
        self.assertTrue(drivers[0].trips[1].has_backload)  # attaches to trip above
        self.assertEqual(extras, [])                # no orphan extra lines
        self.assertEqual(
            len(drivers[0].extras), 3               # Received / Return / MRV
        )
        self.assertEqual(unmatched, [])

    def test_sample_calculation(self):
        analysis = analyze_text(SAMPLE_17_11_26, self.db, day="17/11/26", use_ai=False)

        self.assertEqual(len(analysis.results), 1)
        result = analysis.results[0]
        self.assertEqual(result.driver, "Naresh Kumar")
        self.assertEqual(result.trip_count, 2)
        self.assertEqual(result.trips, ["Oman", "Dubai DCC"])
        # Oman 300 + backload range 190-200, so the Norm column shows a range.
        self.assertEqual(result.norm_min, 490)
        self.assertEqual(result.norm_max, 500)
        self.assertEqual(result.norm, 500)
        self.assertEqual(result.actual, 687)
        self.assertEqual(result.diff_l, 187)     # compared with norm_max
        self.assertAlmostEqual(result.diff_pct, 37.4, places=2)
        self.assertEqual(result.status, "Over")
        self.assertEqual(result.notes, "1 backload")
        self.assertEqual(len(result.extras), 3)
        self.assertEqual(analysis.manual_items, [])

    def test_empty_input_is_safe(self):
        analysis = analyze_text("", self.db, use_ai=False)
        self.assertEqual(analysis.results, [])
        self.assertEqual(analysis.extras, [])

    def test_tolerance_status(self):
        norms = [Norm("Test", 100, ["test"])]
        drivers, _, _ = parse_local("John Doe 104 liter\nAlain to Test", norms)
        over = calculate(drivers, norms, 2)[0]
        normal = calculate(drivers, norms, 5)[0]
        self.assertEqual(over.status, "Over")
        self.assertEqual(normal.status, "Normal")

    # ---------------- NEW RULE TESTS ----------------

    def test_wait_allowance_onkar(self):
        text = "Onkar Singh 252 liter\nAlain Coca-Cola to UMQ\nWait for offloading 12 hour's"
        result = analyze_text(text, self.db, use_ai=False).results[0]
        self.assertEqual(result.trip_count, 1)
        self.assertEqual(result.norm_min, 252)   # UAQ 220 + (12/12 * 32)
        self.assertEqual(result.norm_max, 252)
        self.assertEqual(result.norm, 252)
        self.assertEqual(result.actual, 252)
        self.assertEqual(result.diff_l, 0)
        self.assertEqual(result.status, "Normal")
        self.assertEqual(result.notes, "wait 12h (+32 L)")

    def test_backload_normal_195(self):
        text = "Ravi 195 liter\nAlain to UMQ\nBack Load crown to Alain"
        result = analyze_text(text, self.db, use_ai=False).results[0]
        self.assertEqual(result.norm_min, 190)
        self.assertEqual(result.norm_max, 200)
        self.assertEqual(result.status, "Normal")
        self.assertEqual(result.diff_l, 0)
        self.assertEqual(result.notes, "1 backload")

    def test_backload_over_230(self):
        text = "Ravi 230 liter\nAlain to UMQ\nBackload crown to Alain"
        result = analyze_text(text, self.db, use_ai=False).results[0]
        self.assertEqual(result.status, "Over")
        self.assertEqual(result.diff_l, 30)       # 230 - 200
        self.assertAlmostEqual(result.diff_pct, 15.0, places=2)
        self.assertEqual(result.notes, "1 backload")

    def test_no_backload_no_wait_matches_old_results(self):
        # Same 17/11/26 sample, minus the Back Load line: identical to before.
        text = SAMPLE_17_11_26.replace("Back Load crown to Alain\n", "")
        result = analyze_text(text, self.db, day="17/11/26", use_ai=False).results[0]
        self.assertEqual(result.norm_min, 480)
        self.assertEqual(result.norm_max, 480)
        self.assertEqual(result.norm, 480)       # Oman 300 + Dubai DCC 180
        self.assertEqual(result.diff_l, 207)
        self.assertAlmostEqual(result.diff_pct, 43.12, places=2)
        self.assertEqual(result.status, "Over")
        self.assertEqual(result.notes, "")

    def test_fuzzy_backload_keyword(self):
        text = "Ravi 195 liter\nAlain to UMQ\nBacklod crown to Alain"
        result = analyze_text(text, self.db, use_ai=False).results[0]
        self.assertTrue(result.notes == "1 backload")
        self.assertEqual(result.norm_min, 190)

    def test_new_settings_seeded_and_custom_values(self):
        self.assertEqual(self.db.get_float_setting("backload_norm_min", 0), 190)
        self.assertEqual(self.db.get_float_setting("backload_norm_max", 0), 200)
        self.assertEqual(self.db.get_float_setting("wait_allowance_liters", 0), 32)
        self.assertEqual(self.db.get_float_setting("wait_per_hours", 0), 12)

        self.db.set_setting("wait_allowance_liters", "48")
        text = "Onkar 268 liter\nAlain to UMQ\nwaiting 12 hours"
        result = analyze_text(text, self.db, use_ai=False).results[0]
        self.assertEqual(result.norm_min, 268)   # 220 + 48
        self.assertEqual(result.status, "Normal")

    # ---------------- KHURRAM SAMPLE + GROQ TESTS ----------------

    def test_khurram_sample_parse(self):
        drivers, extras, unmatched = parse_local(SAMPLE_KHURRAM, self.norms)

        self.assertEqual(len(drivers), 1)
        self.assertEqual(drivers[0].name, "Khurram Shahzad")
        self.assertEqual(drivers[0].actual, 430)
        self.assertEqual(len(drivers[0].trips), 2)
        self.assertEqual(drivers[0].trips[0].route, "Dubai DCC")
        self.assertEqual(drivers[0].trips[1].route, "Dubai DCC")
        self.assertTrue(drivers[0].trips[0].has_backload)
        self.assertTrue(drivers[0].trips[1].has_backload)
        self.assertEqual(extras, [])
        self.assertEqual(unmatched, [])

    def test_khurram_sample_calculation(self):
        analysis = analyze_text(SAMPLE_KHURRAM, self.db, day="20/11/26", use_ai=False)
        result = analysis.results[0]

        self.assertEqual(result.driver, "Khurram Shahzad")
        self.assertEqual(result.trips, ["Dubai DCC", "Dubai DCC"])
        self.assertEqual(result.trip_count, 2)
        self.assertEqual(result.norm_min, 380)   # 190 + 190 for two backloads
        self.assertEqual(result.norm_max, 400)   # 200 + 200
        self.assertEqual(result.norm, 400)
        self.assertEqual(result.actual, 430)
        self.assertEqual(result.diff_l, 30)
        self.assertAlmostEqual(result.diff_pct, 7.5, places=2)
        self.assertEqual(result.status, "Over")
        self.assertEqual(result.notes, "2 backloads")

    def test_dip_alias_matches(self):
        self.assertEqual(match_route("DIP", self.norms), "Dubai DCC")
        self.assertEqual(match_route("DIP Techno Park", self.norms), "Dubai DCC")

    def test_groq_key_not_seeded(self):
        # The old build embedded a key in source and seeded it.  That must never
        # happen again; only Settings or GROQ_API_KEY may provide a key.
        self.assertEqual(self.db.get_setting("groq_api_key", ""), "")
        with patch.dict(os.environ, {"GROQ_API_KEY": "env_test_key"}, clear=False):
            self.assertEqual(get_groq_api_key(self.db), "env_test_key")

    def test_render_clarified_pattern(self):
        payload = {
            "drivers": [{
                "name": "Khurram Shahzad",
                "liters": 430,
                "trips": [
                    {
                        "from": "Al Ain Coca-Cola",
                        "to": "DIP Techno Park",
                        "backload": "can pack to Al Ain",
                        "wait_hours": 0,
                    },
                    {
                        "from": "Al Ain Coca-Cola",
                        "to": "DIP",
                        "backload": "Back Load crown to Al Ain",
                        "wait_hours": 12,
                    },
                ],
                "extras": ["MRV 0 liter"],
            }],
            "extras": ["Oman Received Diesel 346 liter"],
        }
        text = render_clarified(payload)

        self.assertEqual(
            text,
            "Khurram Shahzad 430 liter\n"
            "Al Ain Coca-Cola to DIP Techno Park\n"
            "Back Load can pack to Al Ain\n"
            "Al Ain Coca-Cola to DIP\n"
            "Back Load crown to Al Ain\n"
            "Wait for offloading 12 hours\n"
            "MRV 0 liter\n"
            "\n"
            "Oman Received Diesel 346 liter",
        )

    def test_clarify_with_groq_uses_json(self):
        payload = {
            "drivers": [{
                "name": "Khurram Shahzad",
                "liters": 430,
                "trips": [
                    {
                        "from": "Al Ain Coca-Cola",
                        "to": "DIP Techno Park",
                        "backload": "can pack to Al Ain",
                        "wait_hours": 0,
                    },
                    {
                        "from": "Al Ain Coca-Cola",
                        "to": "DIP",
                        "backload": "crown to Al Ain",
                        "wait_hours": 0,
                    },
                ],
                "extras": [],
            }],
            "extras": [],
        }
        with patch("core.groq_chat", return_value=json.dumps(payload)) as mocked:
            result = clarify_with_groq(SAMPLE_KHURRAM, "gsk_test")

        self.assertEqual(result.driver_count, 1)
        self.assertEqual(result.trip_count, 2)
        self.assertEqual(result.model, "openai/gpt-oss-120b")
        self.assertIn("Khurram Shahzad 430 liter", result.text)
        self.assertIn("Back Load can pack to Al Ain", result.text)
        self.assertTrue(mocked.called)

    def test_clarify_rejects_empty_drivers(self):
        with patch("core.groq_chat", return_value='{"drivers":[],"extras":[]}'):
            with self.assertRaises(AiError):
                clarify_with_groq("some chatter", "gsk_test")

    def test_json_validation_error_falls_back_to_plain_text(self):
        payload = {
            "drivers": [{
                "name": "Khurram Shahzad",
                "liters": 430,
                "trips": [{
                    "from": "Al Ain Coca-Cola",
                    "to": "DIP Techno Park",
                    "backload": "can pack to Al Ain",
                    "wait_hours": 0,
                }],
                "extras": [],
            }],
            "extras": [],
        }
        with patch("core.groq_chat", side_effect=[
            AiError(
                "Groq API error 400: Failed to validate JSON. Please adjust "
                "your prompt. (code=json_validate_failed)"
            ),
            json.dumps(payload),
        ]) as mocked:
            result = clarify_with_groq(SAMPLE_KHURRAM, "gsk_test")

        self.assertIn("Khurram Shahzad 430 liter", result.text)
        self.assertEqual(mocked.call_count, 2)
        first, second = mocked.call_args_list
        self.assertEqual(first.kwargs["response_format"]["type"], "json_schema")
        self.assertIsNone(second.kwargs["response_format"])

    def test_auth_error_is_not_retried(self):
        with patch("core.groq_chat", side_effect=AiError(
            "Groq rejected the API key (401). Check it in Settings."
        )) as mocked:
            with self.assertRaises(AiError):
                clarify_with_groq(SAMPLE_KHURRAM, "gsk_test")
        self.assertEqual(mocked.call_count, 1)

    def test_groq_route_mapping(self):
        routes = ["Dubai DCC", "Oman"]
        with patch("core.groq_chat", return_value='{"route":"Dubai DCC"}'):
            route = ask_groq_for_route(
                "Al Ain Coca-Cola to DIP", routes, "gsk_test",
                aliases={"Dubai DCC": ["dip", "techno park"]},
            )
        self.assertEqual(route, "Dubai DCC")

    def test_groq_route_rejects_unknown(self):
        with patch("core.groq_chat", return_value='{"route":"Atlantis"}'):
            route = ask_groq_for_route("Alain to Nowhere", ["Oman"], "gsk_test")
        self.assertIsNone(route)


if __name__ == "__main__":
    unittest.main(verbosity=2)
