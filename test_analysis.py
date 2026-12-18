"""Tests for analysis.py: status boundaries, overage attribution and trends."""

from __future__ import annotations

import unittest

from analysis import (
    STATUS_HIGH,
    STATUS_NORMAL,
    STATUS_WATCH,
    calculate,
    compute_trends,
    evaluate_driver,
    evaluate_range,
    result_flag,
)
from models import DriverBlock, DriverResult, Norm, Trip


class StatusBoundaryTests(unittest.TestCase):
    def test_normal_below_watch_band(self):
        result = evaluate_driver(101.9, 100, tolerance_pct=5, watch_margin_pct=3)
        self.assertEqual(result.status, STATUS_NORMAL)
        self.assertAlmostEqual(result.high_limit, 105)
        self.assertAlmostEqual(result.watch_limit, 102)

    def test_exactly_at_watch_limit_is_watch(self):
        result = evaluate_driver(102, 100, tolerance_pct=5, watch_margin_pct=3)
        self.assertEqual(result.status, STATUS_WATCH)

    def test_exactly_at_tolerance_is_watch_not_high(self):
        result = evaluate_driver(105, 100, tolerance_pct=5, watch_margin_pct=3)
        self.assertEqual(result.status, STATUS_WATCH)
        self.assertAlmostEqual(result.diff_l, 5)
        self.assertAlmostEqual(result.diff_pct, 5)

    def test_just_over_tolerance_is_high(self):
        result = evaluate_driver(105.01, 100, tolerance_pct=5, watch_margin_pct=3)
        self.assertEqual(result.status, STATUS_HIGH)
        self.assertAlmostEqual(result.diff_l, 5.01)
        self.assertAlmostEqual(result.diff_pct, 5.01)

    def test_zero_norm(self):
        self.assertEqual(
            evaluate_driver(0, 0, tolerance_pct=5).status, STATUS_NORMAL
        )
        high = evaluate_driver(10, 0, tolerance_pct=5)
        self.assertEqual(high.status, STATUS_HIGH)
        self.assertTrue(high.missing_norm)
        self.assertEqual(high.diff_pct, 0)

    def test_zero_tolerance(self):
        self.assertEqual(
            evaluate_driver(100, 100, tolerance_pct=0, watch_margin_pct=0).status,
            STATUS_WATCH,
        )
        self.assertEqual(
            evaluate_driver(100.01, 100, tolerance_pct=0, watch_margin_pct=0).status,
            STATUS_HIGH,
        )

    def test_under_norm_is_normal_but_flagged_legacy_under(self):
        result = evaluate_range(80, 100, 100, tolerance_pct=5, watch_margin_pct=3)
        self.assertEqual(result.status, STATUS_NORMAL)
        self.assertTrue(result.below_norm)


class CalculationTests(unittest.TestCase):
    def test_backload_and_waiting_time(self):
        norms = [Norm("Test", 100, ["test"])]
        block = DriverBlock("A", 250, [
            Trip("A to Test", "Test", route="Test", has_backload=True, wait_hours=12)
        ])
        result = calculate(
            [block], norms, tolerance=5,
            backload_norm_min=190, backload_norm_max=200,
            wait_allowance_liters=32, wait_per_hours=12,
            watch_margin_pct=3,
        )[0]
        self.assertEqual(result.norm_min, 222)   # 190 + 32
        self.assertEqual(result.norm_max, 232)   # 200 + 32
        self.assertEqual(result.flag, STATUS_HIGH)
        self.assertEqual(result.status, "Over")
        self.assertIn("1 backload", result.notes)
        self.assertIn("wait 12h (+32 L)", result.notes)

    def test_destination_backload_norm_overrides_global_range(self):
        norms = [Norm("Test", 100, ["test"], back_load_norm=50)]
        block = DriverBlock("A", 50, [
            Trip("A to Test", "Test", route="Test", has_backload=True)
        ])
        result = calculate([block], norms, tolerance=5)[0]
        self.assertEqual(result.norm_min, 50)
        self.assertEqual(result.norm_max, 50)
        self.assertEqual(result.flag, STATUS_NORMAL)

    def test_overage_attribution_is_proportional(self):
        norms = [Norm("One", 100, ["one"]), Norm("Two", 50, ["two"])]
        block = DriverBlock("A", 180, [
            Trip("A to One", "One", route="One"),
            Trip("A to Two", "Two", route="Two"),
        ])
        result = calculate([block], norms, tolerance=5)[0]
        self.assertEqual(result.norm_max, 150)
        self.assertEqual(result.diff_l_vs_norm, 30)
        self.assertEqual(len(result.top_trips), 2)
        self.assertIn("~20 L of overage", result.top_trips[0])  # 100/150 share
        self.assertIn("~10 L of overage", result.top_trips[1])  # 50/150 share

    def test_missing_norm_is_flagged_and_warned(self):
        norms = [Norm("Known", 100, ["known"])]
        block = DriverBlock("A", 80, [Trip("A to Nowhere", "Nowhere")])
        result = calculate([block], norms, tolerance=5)[0]
        self.assertTrue(result.missing_norm)
        self.assertEqual(result.flag, STATUS_HIGH)
        self.assertEqual(result.status, "Over")
        self.assertTrue(any("No norm" in w for w in result.warnings))
        self.assertTrue(result.top_trips)

    def test_old_saved_result_without_flag_maps_status(self):
        old = DriverResult("A", [], 0, 100, 110, 10, 10, "Over")
        self.assertEqual(result_flag(old), STATUS_HIGH)
        normal = DriverResult("B", [], 0, 100, 90, 0, 0, "Normal")
        self.assertEqual(result_flag(normal), STATUS_NORMAL)


def _entry(day: str, driver: str, actual: float, norm: float, flag: str = "") -> dict:
    status = "Over" if flag == "High" or (not flag and actual > norm) else "Normal"
    result = {
        "driver": driver,
        "actual": actual,
        "norm": norm,
        "norm_max": norm,
        "diff_pct": (actual - norm) / norm * 100,
        "status": status,
    }
    if flag:
        result["flag"] = flag
    return {"day": day, "data": {"results": [result]}}


class TrendTests(unittest.TestCase):
    def test_insufficient_history_does_not_predict(self):
        report = compute_trends(
            [
                _entry("01/01/26", "A", 110, 100, "High"),
                _entry("02/01/26", "A", 112, 100, "High"),
            ],
            window_days=14,
            min_days=3,
        )
        self.assertTrue(report.insufficient)
        self.assertEqual(report.drivers, [])
        self.assertIn("at least 3", report.message)

    def test_likely_high_consumer_with_trend(self):
        report = compute_trends(
            [
                _entry("01/01/26", "A", 110, 100, "High"),
                _entry("02/01/26", "A", 112, 100, "High"),
                _entry("03/01/26", "A", 120, 100, "High"),
            ],
            window_days=14,
            min_days=3,
        )
        self.assertFalse(report.insufficient)
        self.assertEqual(len(report.drivers), 1)
        trend = report.drivers[0]
        self.assertEqual(trend.driver, "A")
        self.assertEqual(trend.high_days, 3)
        self.assertEqual(trend.total_days, 3)
        self.assertGreater(trend.slope, 0)
        self.assertIn("High on 3 of last 3 saved days", trend.label)
        self.assertIn("trending up", trend.label)
        self.assertGreater(trend.risk_score, 0)
        self.assertEqual(len(trend.series), 3)

    def test_old_over_status_counts_as_high(self):
        report = compute_trends(
            [
                _entry("01/01/26", "A", 110, 100),
                _entry("02/01/26", "A", 112, 100),
                _entry("03/01/26", "A", 120, 100),
            ],
            min_days=3,
        )
        self.assertEqual(report.drivers[0].high_days, 3)

    def test_window_uses_last_saved_days(self):
        report = compute_trends(
            [
                _entry("01/01/26", "A", 110, 100, "High"),
                _entry("02/01/26", "A", 112, 100, "High"),
                _entry("03/01/26", "A", 120, 100, "High"),
                _entry("04/01/26", "A", 121, 100, "High"),
            ],
            window_days=3,
            min_days=3,
        )
        self.assertEqual(report.saved_days, 4)
        self.assertEqual(report.used_days, 3)
        self.assertEqual(report.drivers[0].high_days, 3)

    def test_normal_drivers_are_not_predicted(self):
        report = compute_trends(
            [
                _entry("01/01/26", "A", 95, 100),
                _entry("02/01/26", "A", 96, 100),
                _entry("03/01/26", "A", 97, 100),
            ],
            min_days=3,
        )
        self.assertEqual(report.drivers, [])
        self.assertIn("No driver is trending high", report.message)


if __name__ == "__main__":
    unittest.main(verbosity=2)
