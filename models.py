"""Shared data containers for Driver Diesel Analyzer.

Keeping these in one small module avoids circular imports between the database,
parser, analysis and UI layers.  Every dataclass is JSON-friendly because saved
history stores the result of ``Analysis.to_dict()``.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class Norm:
    """A route norm as used by the legacy parser/calculator API."""

    route: str
    norm: float
    aliases: list[str] = field(default_factory=list)
    back_load_norm: float | None = None
    active: bool = True
    id: int | None = None


@dataclass
class Destination:
    """A destination/route in the destination manager."""

    id: int | None
    name: str
    norm_litres: float
    back_load_norm_litres: float | None = None
    aliases: list[str] = field(default_factory=list)
    active: bool = True
    created_at: str = ""
    updated_at: str = ""


@dataclass
class RouteMatch:
    """Result of matching a free-text destination to the scale."""

    route: str
    method: str  # "exact", "alias" or "fuzzy"
    score: float = 1.0


@dataclass
class Trip:
    raw_line: str
    destination: str
    route: str | None = None
    has_backload: bool = False
    wait_hours: float = 0.0
    match_method: str = ""


@dataclass
class DriverBlock:
    name: str
    actual: float
    trips: list[Trip] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)


@dataclass
class UnmatchedLine:
    """A trip-like line we could not map to a route locally."""

    line: str
    destination: str
    driver: str
    trip: Trip | None = None
    needs_manual: bool = False
    ai_route: str | None = None
    proposed_route: str | None = None
    match_method: str = ""


@dataclass
class DriverResult:
    """One driver's calculated result.

    ``status`` is the legacy three-way value (Over/Normal/Under) kept for
    backwards compatibility with saved history and spreadsheets.  ``flag`` is
    the new High/Watch/Normal value used by the modern UI.
    """

    driver: str
    trips: list[str]
    trip_count: int
    norm: float
    actual: float
    diff_l: float
    diff_pct: float
    status: str
    extras: list[str] = field(default_factory=list)
    norm_min: float = 0.0
    norm_max: float = 0.0
    notes: str = ""
    # New fields. Defaults let old saved history load unchanged.
    flag: str = ""
    high_limit: float = 0.0
    watch_limit: float = 0.0
    diff_l_vs_norm: float = 0.0
    diff_pct_vs_norm: float = 0.0
    top_trips: list[str] = field(default_factory=list)
    missing_norm: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass
class DriverEvaluation:
    """Pure result of comparing one actual value with a norm range."""

    actual: float
    norm: float
    norm_min: float
    norm_max: float
    diff_l: float
    diff_pct: float
    status: str  # High, Watch or Normal
    high_limit: float
    watch_limit: float
    below_norm: bool = False
    missing_norm: bool = False


@dataclass
class AiDriverInsight:
    name: str
    status: str
    reason: str
    top_trips: list[str] = field(default_factory=list)


@dataclass
class AiAnalysis:
    drivers: list[AiDriverInsight] = field(default_factory=list)
    model: str = ""
    generated_at: str = ""


@dataclass
class ClarifyResult:
    text: str
    driver_count: int
    trip_count: int
    model: str = ""


@dataclass
class Analysis:
    results: list[DriverResult]
    extras: list[str]
    manual_items: list[UnmatchedLine]
    raw_text: str = ""
    day: str = ""
    clarified_text: str = ""
    ai_insights: list[AiDriverInsight] = field(default_factory=list)
    ai_summary: str = ""
    ai_model: str = ""

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly version for the history table."""
        return {
            "results": [asdict(r) for r in self.results],
            "extras": self.extras,
            "raw_text": self.raw_text,
            "clarified_text": self.clarified_text,
            "day": self.day,
            "ai_insights": [asdict(i) for i in self.ai_insights],
            "ai_summary": self.ai_summary,
            "ai_model": self.ai_model,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Analysis":
        """Load history written by either the old or the new app version."""
        result_fields = {f.name for f in fields(DriverResult)}
        results = [
            DriverResult(**{k: v for k, v in r.items() if k in result_fields})
            for r in data.get("results", [])
            if isinstance(r, dict)
        ]
        insight_fields = {f.name for f in fields(AiDriverInsight)}
        insights = [
            AiDriverInsight(**{k: v for k, v in i.items() if k in insight_fields})
            for i in data.get("ai_insights", [])
            if isinstance(i, dict)
        ]
        return cls(
            results=results,
            extras=list(data.get("extras", [])),
            manual_items=[],
            raw_text=data.get("raw_text", ""),
            day=data.get("day", ""),
            clarified_text=data.get("clarified_text", ""),
            ai_insights=insights,
            ai_summary=data.get("ai_summary", ""),
            ai_model=data.get("ai_model", ""),
        )


@dataclass
class DriverTrend:
    """Computed trend statistics for one driver."""

    driver: str
    average_diff_pct: float
    high_days: int
    total_days: int
    slope: float
    risk_score: float
    series: list[float] = field(default_factory=list)
    label: str = ""
    appearances: int = 0


@dataclass
class TrendReport:
    """Trend panel data; empty when there is not enough saved history."""

    drivers: list[DriverTrend] = field(default_factory=list)
    saved_days: int = 0
    window_days: int = 14
    min_days: int = 3
    insufficient: bool = True
    message: str = ""
    used_days: int = 0
