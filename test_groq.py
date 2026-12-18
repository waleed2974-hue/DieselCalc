"""Tests for groq_client.py: JSON validation, retries and AI explanation safety."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest.mock import patch

from groq_client import (
    AiError,
    analyze_with_groq,
    build_ai_payload,
    clarify_with_groq,
    groq_chat,
    propose_new_route,
    summarize_trend_with_groq,
    validate_ai_analysis,
)
from models import DriverResult, DriverTrend, TrendReport


def _result(name: str = "A", flag: str = "High") -> DriverResult:
    return DriverResult(
        driver=name,
        trips=["Alain to Oman"],
        trip_count=1,
        norm=300,
        actual=350,
        diff_l=50,
        diff_pct=16.67,
        status="Over" if flag == "High" else "Normal",
        norm_min=300,
        norm_max=300,
        flag=flag,
        diff_l_vs_norm=50,
        diff_pct_vs_norm=16.67,
        top_trips=["Alain to Oman — norm 300 L, ~50 L of overage"],
    )


class AiValidationTests(unittest.TestCase):
    def test_valid_payload(self):
        payload = {
            "drivers": [{
                "name": "A",
                "status": "high",
                "reason": "Used 50 L more than the norm on the Oman trip.",
                "top_trips": ["Alain to Oman"],
            }]
        }
        insights = validate_ai_analysis(payload, {"A": "High"})
        self.assertEqual(len(insights), 1)
        self.assertEqual(insights[0].name, "A")
        self.assertEqual(insights[0].status, "High")

    def test_status_mismatch_is_rejected(self):
        payload = {
            "drivers": [{
                "name": "A", "status": "normal", "reason": "Looks fine.", "top_trips": [],
            }]
        }
        with self.assertRaises(AiError):
            validate_ai_analysis(payload, {"A": "High"})

    def test_invalid_status_is_rejected(self):
        payload = {
            "drivers": [{
                "name": "A", "status": "over", "reason": "x", "top_trips": [],
            }]
        }
        with self.assertRaises(AiError):
            validate_ai_analysis(payload, {"A": "High"})

    def test_empty_reason_is_rejected(self):
        payload = {
            "drivers": [{
                "name": "A", "status": "high", "reason": "  ", "top_trips": [],
            }]
        }
        with self.assertRaises(AiError):
            validate_ai_analysis(payload, {"A": "High"})

    def test_bad_top_trips_is_rejected(self):
        payload = {
            "drivers": [{
                "name": "A", "status": "high", "reason": "x", "top_trips": "nope",
            }]
        }
        with self.assertRaises(AiError):
            validate_ai_analysis(payload, {"A": "High"})

    def test_unknown_driver_is_ignored(self):
        payload = {
            "drivers": [{
                "name": "Ghost", "status": "high", "reason": "x", "top_trips": [],
            }]
        }
        with self.assertRaises(AiError):
            validate_ai_analysis(payload, {"A": "High"})

    def test_missing_drivers_list_is_rejected(self):
        with self.assertRaises(AiError):
            validate_ai_analysis({}, {"A": "High"})


class AiAnalysisTests(unittest.TestCase):
    def test_analyze_with_groq_returns_explanations_only(self):
        payload = {
            "drivers": [{
                "name": "A",
                "status": "high",
                "reason": "The Oman trip used 50 L more than the norm.",
                "top_trips": ["Alain to Oman"],
            }]
        }

        def fake_chat(messages, api_key, model, **kwargs):
            return json.dumps(payload)

        analysis = analyze_with_groq(
            [_result()], api_key="gsk_test", chat_fn=fake_chat
        )
        self.assertEqual(len(analysis.drivers), 1)
        self.assertEqual(analysis.drivers[0].reason, payload["drivers"][0]["reason"])
        # The AI result contains no litre fields at all, so it cannot override.
        self.assertFalse(hasattr(analysis.drivers[0], "actual"))

    def test_invalid_json_raises_instead_of_showing_wrong_text(self):
        def fake_chat(messages, api_key, model, **kwargs):
            return "this is not json"

        with self.assertRaises(AiError):
            analyze_with_groq([_result()], api_key="gsk_test", chat_fn=fake_chat)

    def test_payload_contains_deterministic_numbers(self):
        payload = build_ai_payload([_result()], tolerance_pct=5, watch_margin_pct=3)
        driver = payload["drivers"][0]
        self.assertEqual(driver["actual_litres"], 350)
        self.assertEqual(driver["norm_litres"], 300)
        self.assertEqual(driver["difference_litres"], 50)
        self.assertEqual(driver["computed_status"], "high")

    def test_no_key_raises_clear_error(self):
        with self.assertRaises(AiError) as ctx:
            analyze_with_groq([_result()], api_key="")
        self.assertIn("No Groq API key", str(ctx.exception))


class ClarifyAndRouteTests(unittest.TestCase):
    def test_clarify_with_mocked_json(self):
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

        def fake_chat(messages, api_key, model, **kwargs):
            return json.dumps(payload)

        result = clarify_with_groq("raw", "gsk_test", chat_fn=fake_chat)
        self.assertEqual(result.driver_count, 1)
        self.assertEqual(result.trip_count, 1)
        self.assertIn("Khurram Shahzad 430 liter", result.text)

    def test_propose_new_route(self):
        def fake_chat(messages, api_key, model, **kwargs):
            return '{"route":"New Industrial Area"}'

        proposed = propose_new_route(
            "Alain to New Industrial Area", ["Oman"], "gsk_test", chat_fn=fake_chat
        )
        self.assertEqual(proposed, "New Industrial Area")

    def test_propose_rejects_known_route(self):
        def fake_chat(messages, api_key, model, **kwargs):
            return '{"route":"Oman"}'

        proposed = propose_new_route("Alain to Oman", ["Oman"], "gsk_test", chat_fn=fake_chat)
        self.assertIsNone(proposed)


class RetryTests(unittest.TestCase):
    def test_transient_error_is_retried_with_backoff(self):
        calls = []

        def fake_post(payload, api_key, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise AiError("rate limit", status_code=429, retryable=True)
            return {"choices": [{"message": {"content": "ok"}}]}

        sleeps: list[float] = []
        with patch("groq_client._http_post", side_effect=fake_post):
            text = groq_chat(
                [], "gsk_test", retries=2, sleep_fn=lambda s: sleeps.append(s)
            )
        self.assertEqual(text, "ok")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(sleeps), 1)
        self.assertGreater(sleeps[0], 0)

    def test_auth_error_is_not_retried(self):
        calls = []

        def fake_post(payload, api_key, timeout):
            calls.append(1)
            raise AiError("bad key", status_code=401)

        with patch("groq_client._http_post", side_effect=fake_post):
            with self.assertRaises(AiError):
                groq_chat([], "gsk_test", retries=3, sleep_fn=lambda s: None)
        self.assertEqual(len(calls), 1)

    def test_missing_key_is_clear(self):
        with self.assertRaises(AiError) as ctx:
            groq_chat([], "")
        self.assertIn("No Groq API key", str(ctx.exception))


class TrendSummaryTests(unittest.TestCase):
    def test_summary_is_labelled_text_only(self):
        report = TrendReport(
            drivers=[
                DriverTrend(
                    driver="A", average_diff_pct=12, high_days=3, total_days=3,
                    slope=2.0, risk_score=40, series=[10, 12, 14],
                    label="High on 3 of last 3 saved days, trending up",
                )
            ],
            saved_days=3, used_days=3, window_days=14, min_days=3,
            insufficient=False, message="ok",
        )

        def fake_chat(messages, api_key, model, **kwargs):
            return "Driver A is trending up over the last three saved days."

        text = summarize_trend_with_groq(
            report, api_key="gsk_test", chat_fn=fake_chat
        )
        self.assertIn("Driver A", text)


class SecurityTests(unittest.TestCase):
    def test_no_groq_key_literal_in_source_or_docs(self):
        root = Path(__file__).resolve().parent
        for name in (
            "core.py", "db.py", "groq_client.py", "pipeline.py",
            "README.md", "build.bat", "app.py",
        ):
            path = root / name
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            self.assertNotRegex(text, r"gsk_[A-Za-z0-9]{20,}", f"key-like literal in {name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
