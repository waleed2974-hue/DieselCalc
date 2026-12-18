"""Pure consumption analysis, overage attribution and trend statistics.

The calculator is the single source of truth for litres, norms and status.  AI
is never allowed to change these numbers; it only receives them for explanation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from textutils import normalise

from models import (
    DriverBlock,
    Trip,
    DriverEvaluation,
    DriverResult,
    DriverTrend,
    Norm,
    TrendReport,
)

STATUS_HIGH = "High"
STATUS_WATCH = "Watch"
STATUS_NORMAL = "Normal"

LEGACY_OVER = "Over"
LEGACY_UNDER = "Under"
LEGACY_NORMAL = "Normal"


def evaluate_driver(
    actual: float,
    norm: float,
    tolerance_pct: float,
    watch_margin_pct: float = 3.0,
) -> DriverEvaluation:
    """Compare one actual value with a single norm.

    High  : actual > norm * (1 + tolerance%)
    Watch : actual is within ``watch_margin_pct`` of the High limit
    Normal: otherwise
    """
    return evaluate_range(
        actual, norm, norm, tolerance_pct, watch_margin_pct
    )


def evaluate_range(
    actual: float,
    norm_min: float,
    norm_max: float,
    tolerance_pct: float,
    watch_margin_pct: float = 3.0,
) -> DriverEvaluation:
    """Compare actual litres with a norm range (min/max) and tolerance."""
    actual = float(actual or 0.0)
    norm_min = float(norm_min or 0.0)
    norm_max = float(norm_max or 0.0)
    tolerance_pct = float(tolerance_pct or 0.0)
    watch_margin_pct = max(0.0, float(watch_margin_pct or 0.0))

    if norm_max <= 0:
        status = STATUS_HIGH if actual > 0 else STATUS_NORMAL
        return DriverEvaluation(
            actual=actual,
            norm=0.0,
            norm_min=norm_min,
            norm_max=norm_max,
            diff_l=0.0,
            diff_pct=0.0,
            status=status,
            high_limit=0.0,
            watch_limit=0.0,
            missing_norm=True,
        )

    high_limit = norm_max * (1.0 + tolerance_pct / 100.0)
    watch_limit = high_limit - norm_max * (watch_margin_pct / 100.0)
    # Keep Watch above the norm itself; a driver exactly on norm is Normal.
    watch_limit = max(watch_limit, norm_max)

    if actual > high_limit:
        status = STATUS_HIGH
    elif actual >= watch_limit:
        status = STATUS_WATCH
    else:
        status = STATUS_NORMAL

    below_norm = actual < norm_min * (1.0 - tolerance_pct / 100.0)
    diff_l = actual - norm_max
    diff_pct = (diff_l / norm_max * 100.0) if norm_max > 0 else 0.0
    return DriverEvaluation(
        actual=actual,
        norm=norm_max,
        norm_min=norm_min,
        norm_max=norm_max,
        diff_l=diff_l,
        diff_pct=diff_pct,
        status=status,
        high_limit=high_limit,
        watch_limit=watch_limit,
        below_norm=below_norm,
        missing_norm=False,
    )


def result_flag(result: DriverResult) -> str:
    """Return the new High/Watch/Normal flag for old or new saved results."""
    if result.flag in (STATUS_HIGH, STATUS_WATCH, STATUS_NORMAL):
        return result.flag
    if result.status == LEGACY_OVER:
        return STATUS_HIGH
    return STATUS_NORMAL


def _trip_norm(
    trip,
    norm: Norm | None,
    backload_norm_min: float,
    backload_norm_max: float,
    wait_allowance_liters: float,
    wait_per_hours: float,
) -> tuple[float, float, float]:
    """Return (trip_min, trip_max, wait_litres) for one trip."""
    route_norm = float(norm.norm) if norm else 0.0
    trip_min = trip_max = route_norm

    if trip.has_backload:
        if norm is not None and norm.back_load_norm is not None:
            trip_min = trip_max = float(norm.back_load_norm)
        else:
            trip_min = float(backload_norm_min)
            trip_max = float(backload_norm_max)

    wait_litres = 0.0
    if trip.wait_hours > 0 and wait_per_hours > 0:
        wait_litres = float(trip.wait_hours) / float(wait_per_hours) * float(
            wait_allowance_liters
        )
    trip_min += wait_litres
    trip_max += wait_litres
    return trip_min, trip_max, wait_litres


def calculate(
    drivers: list[DriverBlock],
    norms: list[Norm],
    tolerance: float,
    backload_norm_min: float = 190.0,
    backload_norm_max: float = 200.0,
    wait_allowance_liters: float = 32.0,
    wait_per_hours: float = 12.0,
    watch_margin_pct: float = 3.0,
) -> list[DriverResult]:
    """Compute norm range, difference and status for each driver (all local)."""
    norm_values = {n.route.lower(): n for n in norms}
    # Vehicles such as "Pick up 50 liter" arrive as a driver line with no trip
    # lines.  If that name exactly matches an active destination (name or
    # alias), use that destination's norm as a single fixed trip.
    fixed_norms: dict[str, Norm] = {}
    for n in norms:
        if not n.active:
            continue
        for key in [n.route, *n.aliases]:
            k = normalise(key)
            if k:
                fixed_norms.setdefault(k, n)
    results: list[DriverResult] = []

    for block in drivers:
        if not block.trips:
            fixed = fixed_norms.get(normalise(block.name))
            if fixed is not None:
                block.trips.append(
                    Trip(
                        raw_line=block.name,
                        destination=block.name,
                        route=fixed.route,
                        match_method="fixed",
                    )
                )
        total_min = 0.0
        total_max = 0.0
        backloads = 0
        total_wait_hours = 0.0
        total_wait_liters = 0.0
        trip_details: list[dict] = []
        missing_routes: list[str] = []

        for trip in block.trips:
            norm = norm_values.get(trip.route.lower()) if trip.route else None
            if trip.route and norm is None:
                missing_routes.append(trip.route)
            trip_min, trip_max, wait_litres = _trip_norm(
                trip,
                norm,
                backload_norm_min,
                backload_norm_max,
                wait_allowance_liters,
                wait_per_hours,
            )
            if trip.has_backload:
                backloads += 1
            if trip.wait_hours > 0:
                total_wait_hours += trip.wait_hours
                total_wait_liters += wait_litres

            total_min += trip_min
            total_max += trip_max
            trip_details.append(
                {
                    "route": trip.route or trip.destination,
                    "line": trip.raw_line,
                    "destination": trip.destination,
                    "norm_min": trip_min,
                    "norm_max": trip_max,
                    "wait_hours": trip.wait_hours,
                    "has_backload": trip.has_backload,
                }
            )

        evaluation = evaluate_range(
            block.actual,
            total_min,
            total_max,
            tolerance,
            watch_margin_pct,
        )

        # Legacy status/diff values are kept for old saved history, exports and
        # the existing test suite.  The new UI uses ``flag``.
        if evaluation.status == STATUS_HIGH:
            legacy_status = LEGACY_OVER
            reference = total_max
        elif evaluation.below_norm:
            legacy_status = LEGACY_UNDER
            reference = total_min
        else:
            legacy_status = LEGACY_NORMAL
            reference = 0.0
        legacy_diff = block.actual - reference if reference else 0.0
        legacy_diff_pct = (legacy_diff / reference * 100.0) if reference > 0 else 0.0

        notes = []
        if backloads:
            notes.append(f"{backloads} backload" + ("s" if backloads > 1 else ""))
        if total_wait_hours:
            notes.append(f"wait {total_wait_hours:g}h (+{total_wait_liters:g} L)")
        notes_text = ", ".join(notes)

        warnings: list[str] = []
        if missing_routes:
            unique_missing = sorted({r for r in missing_routes if r})
            if unique_missing:
                warnings.append("No norm for: " + ", ".join(unique_missing))
        if evaluation.missing_norm and block.trips:
            warnings.append("No norm available for this driver's route(s).")
        if not block.trips:
            warnings.append("No trip lines found for this driver.")

        top_trips = _top_overage_trips(
            trip_details, block.actual, total_max, evaluation.status
        )

        results.append(
            DriverResult(
                driver=block.name,
                trips=[t.route or t.destination for t in block.trips],
                trip_count=len(block.trips),
                norm=round(total_max, 2),
                actual=round(block.actual, 2),
                diff_l=round(legacy_diff, 2),
                diff_pct=round(legacy_diff_pct, 2),
                status=legacy_status,
                extras=list(block.extras),
                norm_min=round(total_min, 2),
                norm_max=round(total_max, 2),
                notes=notes_text,
                flag=evaluation.status,
                high_limit=round(evaluation.high_limit, 2),
                watch_limit=round(evaluation.watch_limit, 2),
                diff_l_vs_norm=round(evaluation.diff_l, 2),
                diff_pct_vs_norm=round(evaluation.diff_pct, 2),
                top_trips=top_trips,
                missing_norm=evaluation.missing_norm,
                warnings=warnings,
            )
        )
    return results


def _top_overage_trips(
    trip_details: list[dict],
    actual: float,
    total_norm_max: float,
    status: str,
) -> list[str]:
    """Attribute the driver-level overage across trips by norm share.

    We cannot know how many litres were burned on each individual leg from a
    single driver total, so the deterministic approach is to allocate the
    overage in proportion to each trip's norm contribution.  This is clearly
    labelled as an estimate in the UI.
    """
    if status != STATUS_HIGH:
        return []
    overage = actual - total_norm_max
    if overage <= 0 or not trip_details:
        return []

    if total_norm_max > 0:
        shares = [
            (d["norm_max"] / total_norm_max, d) for d in trip_details
        ]
    else:
        shares = [(1.0 / len(trip_details), d) for d in trip_details]

    ranked = sorted(shares, key=lambda item: item[0], reverse=True)
    out: list[str] = []
    for share, detail in ranked[:3]:
        attributed = overage * share
        label = detail["line"] or detail["route"] or detail["destination"]
        if total_norm_max > 0:
            out.append(
                f"{label} — norm {detail['norm_max']:g} L, ~{attributed:.0f} L of overage"
            )
        else:
            out.append(f"{label} — no norm, ~{attributed:.0f} L unallocated")
    return out


# ---------------------------------------------------------------------------
# Trend prediction
# ---------------------------------------------------------------------------

DAY_FORMATS = ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%y", "%d-%m-%Y")


def parse_day(day: str) -> date | None:
    """Parse the day formats used by the app and old saved history."""
    text = str(day or "").strip()
    for fmt in DAY_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _slope(points: list[tuple[float, float]]) -> float:
    if len(points) < 2:
        return 0.0
    mean_x = sum(p[0] for p in points) / len(points)
    mean_y = sum(p[1] for p in points) / len(points)
    denom = sum((p[0] - mean_x) ** 2 for p in points)
    if denom <= 0:
        return 0.0
    return sum((p[0] - mean_x) * (p[1] - mean_y) for p in points) / denom


def compute_trends(
    history: list[dict],
    *,
    window_days: int = 14,
    min_days: int = 3,
) -> TrendReport:
    """Compute per-driver risk from saved days.

    "Days" means distinct saved days, not calendar days, so gaps in the data do
    not hide a trend.  The window is the last ``window_days`` saved days.
    """
    window_days = max(1, int(window_days or 14))
    min_days = max(1, int(min_days or 3))

    # One entry per day; history is newest-first, so keep the newest copy.
    by_day: dict[str, dict] = {}
    for entry in history:
        day = str(entry.get("day", "") or "").strip()
        if day and day not in by_day:
            by_day[day] = entry
    parsed: list[tuple[date | None, str, dict]] = []
    for day, entry in by_day.items():
        parsed.append((parse_day(day), day, entry))
    parsed.sort(key=lambda item: (item[0] is None, item[0] or date.min, item[1]))

    total_days = len(parsed)
    selected = parsed[-window_days:]
    used_days = len(selected)

    if total_days < min_days:
        return TrendReport(
            drivers=[],
            saved_days=total_days,
            window_days=window_days,
            min_days=min_days,
            insufficient=True,
            used_days=used_days,
            message=(
                f"Need at least {min_days} saved days to predict; "
                f"you have {total_days}."
            ),
        )
    if used_days < min_days:
        return TrendReport(
            drivers=[],
            saved_days=total_days,
            window_days=window_days,
            min_days=min_days,
            insufficient=True,
            used_days=used_days,
            message=(
                f"Need at least {min_days} saved days in the selected window; "
                f"only {used_days} available."
            ),
        )

    # x values are days since the first selected day (or index when unparsable).
    first_date = selected[0][0]
    x_values: list[float] = []
    for index, (day_date, _day, _entry) in enumerate(selected):
        if first_date is not None and day_date is not None:
            x_values.append(float((day_date - first_date).days))
        else:
            x_values.append(float(index))

    per_driver: dict[str, dict] = {}
    for index, (_day_date, _day, entry) in enumerate(selected):
        data = entry.get("data", {}) or {}
        for result in data.get("results", []) or []:
            if not isinstance(result, dict):
                continue
            name = str(result.get("driver", "") or "").strip()
            if not name:
                continue
            try:
                actual = float(result.get("actual", 0) or 0)
                norm = float(result.get("norm_max", result.get("norm", 0)) or 0)
            except (TypeError, ValueError):
                actual, norm = 0.0, 0.0
            if norm > 0:
                diff_pct = (actual - norm) / norm * 100.0
            else:
                try:
                    diff_pct = float(
                        result.get("diff_pct_vs_norm", result.get("diff_pct", 0)) or 0
                    )
                except (TypeError, ValueError):
                    diff_pct = 0.0
            flag = str(result.get("flag", "") or "")
            high = flag == STATUS_HIGH or (
                not flag and str(result.get("status", "") or "") == LEGACY_OVER
            )
            item = per_driver.setdefault(
                name,
                {"points": [], "series": [], "high_days": 0, "appearances": 0},
            )
            item["points"].append((x_values[index], diff_pct))
            item["series"].append(round(diff_pct, 2))
            item["appearances"] += 1
            if high:
                item["high_days"] += 1

    trends: list[DriverTrend] = []
    for name, item in per_driver.items():
        points = item["points"]
        if not points:
            continue
        average = sum(p[1] for p in points) / len(points)
        slope = _slope(points)
        high_days = int(item["high_days"])
        risk = max(average, 0.0) + 10.0 * high_days + max(slope, 0.0) * 2.0
        if high_days == 0 and average <= 0.5:
            continue  # not a likely high consumer
        if slope > 0.5:
            trend_word = "up"
        elif slope < -0.5:
            trend_word = "down"
        else:
            trend_word = "flat"
        if high_days:
            label = (
                f"High on {high_days} of last {used_days} saved days, "
                f"trending {trend_word}"
            )
        else:
            label = (
                f"Within norm on last {used_days} saved days, "
                f"trending {trend_word}"
            )
        if item["appearances"] < used_days:
            label += f" (seen {item['appearances']} days)"
        trends.append(
            DriverTrend(
                driver=name,
                average_diff_pct=round(average, 2),
                high_days=high_days,
                total_days=used_days,
                slope=round(slope, 3),
                risk_score=round(risk, 2),
                series=item["series"],
                label=label,
                appearances=int(item["appearances"]),
            )
        )

    trends.sort(key=lambda t: (t.risk_score, t.high_days, t.average_diff_pct), reverse=True)
    if not trends:
        message = f"No driver is trending high in the last {used_days} saved days."
    else:
        message = f"Using the last {used_days} saved days (of {total_days})."
    return TrendReport(
        drivers=trends,
        saved_days=total_days,
        window_days=window_days,
        min_days=min_days,
        insufficient=False,
        used_days=used_days,
        message=message,
    )
