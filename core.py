"""Compatibility facade for the upgraded Driver Diesel Analyzer.

The implementation is split into focused modules:
``models``, ``db``, ``parser``, ``destinations``, ``analysis``, ``groq_client``
and ``pipeline``.  Existing callers/tests can still import the old public names
from ``core``.
"""

from __future__ import annotations

from analysis import (
    LEGACY_NORMAL,
    LEGACY_OVER,
    LEGACY_UNDER,
    STATUS_HIGH,
    STATUS_NORMAL,
    STATUS_WATCH,
    calculate,
    compute_trends,
    evaluate_driver,
    evaluate_range,
    parse_day,
    result_flag,
)
from db import DEFAULT_NORMS, DEFAULT_SETTINGS, SCHEMA_VERSION, Database
from destinations import (
    DestinationError,
    DestinationManager,
    DestinationMatcher,
    ImportReport,
)
from groq_client import (
    AI_ANALYSIS_SCHEMA,
    AI_ANALYSIS_SYSTEM_PROMPT,
    AI_MODEL,
    CLARIFY_SCHEMA,
    CLARIFY_SYSTEM_PROMPT,
    GROQ_API_URL,
    GROQ_USER_AGENT,
    ROUTE_SCHEMA,
    AiError,
    analyze_with_groq as _analyze_with_groq,
    ask_groq_for_route as _ask_groq_for_route,
    build_ai_payload,
    clarify_with_groq as _clarify_with_groq,
    get_groq_api_key,
    get_groq_model,
    groq_chat,
    groq_json_response,
    propose_new_route,
    render_clarified,
    summarize_trend_with_groq as _summarize_trend_with_groq,
    validate_ai_analysis,
)
from models import (
    AiAnalysis,
    AiDriverInsight,
    Analysis,
    ClarifyResult,
    Destination,
    DriverBlock,
    DriverEvaluation,
    DriverResult,
    DriverTrend,
    Norm,
    RouteMatch,
    TrendReport,
    Trip,
    UnmatchedLine,
)
from parser import DRIVER_LINE, EXTRA_WORDS, match_route, parse_local
from pipeline import analyze_text, reanalyze_saved
from textutils import BACKLOAD_RE, FUZZY_CUTOFF, WAIT_RE, is_backload_line, normalise

DEFAULT_EXTRA_SETTINGS = {
    key: value
    for key, value in DEFAULT_SETTINGS.items()
    if key in {
        "backload_norm_min",
        "backload_norm_max",
        "wait_allowance_liters",
        "wait_per_hours",
        "groq_model",
    }
}


def clarify_with_groq(raw_text: str, api_key: str, model: str = AI_MODEL, **kwargs):
    """Compatibility wrapper that keeps ``patch("core.groq_chat")`` working."""
    kwargs.setdefault("chat_fn", globals()["groq_chat"])
    return _clarify_with_groq(raw_text, api_key, model, **kwargs)


def ask_groq_for_route(
    line: str,
    routes: list[str],
    api_key: str,
    model: str = AI_MODEL,
    aliases: dict[str, list[str]] | None = None,
    **kwargs,
):
    """Compatibility wrapper that keeps ``patch("core.groq_chat")`` working."""
    kwargs.setdefault("chat_fn", globals()["groq_chat"])
    return _ask_groq_for_route(
        line, routes, api_key, model=model, aliases=aliases, **kwargs
    )


def analyze_with_groq(results: list[DriverResult], **kwargs):
    """Compatibility wrapper that keeps ``patch("core.groq_chat")`` working."""
    kwargs.setdefault("chat_fn", globals()["groq_chat"])
    return _analyze_with_groq(results, **kwargs)


def summarize_trend_with_groq(report: TrendReport, **kwargs):
    """Compatibility wrapper that keeps ``patch("core.groq_chat")`` working."""
    kwargs.setdefault("chat_fn", globals()["groq_chat"])
    return _summarize_trend_with_groq(report, **kwargs)


def status_for(diff_pct: float, tolerance: float, norm: float, actual: float) -> str:
    """Legacy helper kept for compatibility."""
    if norm <= 0:
        return "Over" if actual > 0 else "Normal"
    if diff_pct > tolerance:
        return "Over"
    if diff_pct < -tolerance:
        return "Under"
    return "Normal"


def status_for_range(
    actual: float, norm_min: float, norm_max: float, tolerance: float
) -> str:
    """Legacy range helper kept for compatibility."""
    if norm_max <= 0 and norm_min <= 0:
        return "Over" if actual > 0 else "Normal"
    if actual > norm_max * (1 + tolerance / 100):
        return "Over"
    if actual < norm_min * (1 - tolerance / 100):
        return "Under"
    return "Normal"


__all__ = [
    "AI_ANALYSIS_SCHEMA",
    "AI_ANALYSIS_SYSTEM_PROMPT",
    "AI_MODEL",
    "AiAnalysis",
    "AiDriverInsight",
    "AiError",
    "Analysis",
    "BACKLOAD_RE",
    "CLARIFY_SCHEMA",
    "CLARIFY_SYSTEM_PROMPT",
    "ClarifyResult",
    "DEFAULT_EXTRA_SETTINGS",
    "DEFAULT_NORMS",
    "DEFAULT_SETTINGS",
    "DRIVER_LINE",
    "Database",
    "Destination",
    "DestinationError",
    "DestinationManager",
    "DestinationMatcher",
    "DriverBlock",
    "DriverEvaluation",
    "DriverResult",
    "DriverTrend",
    "EXTRA_WORDS",
    "FUZZY_CUTOFF",
    "GROQ_API_URL",
    "GROQ_USER_AGENT",
    "ImportReport",
    "LEGACY_NORMAL",
    "LEGACY_OVER",
    "LEGACY_UNDER",
    "Norm",
    "ROUTE_SCHEMA",
    "RouteMatch",
    "SCHEMA_VERSION",
    "STATUS_HIGH",
    "STATUS_NORMAL",
    "STATUS_WATCH",
    "TrendReport",
    "Trip",
    "UnmatchedLine",
    "WAIT_RE",
    "analyze_text",
    "analyze_with_groq",
    "ask_groq_for_route",
    "build_ai_payload",
    "calculate",
    "clarify_with_groq",
    "compute_trends",
    "evaluate_driver",
    "evaluate_range",
    "get_groq_api_key",
    "get_groq_model",
    "groq_chat",
    "groq_json_response",
    "is_backload_line",
    "match_route",
    "normalise",
    "parse_day",
    "parse_local",
    "propose_new_route",
    "reanalyze_saved",
    "render_clarified",
    "result_flag",
    "status_for",
    "status_for_range",
    "summarize_trend_with_groq",
    "validate_ai_analysis",
]
