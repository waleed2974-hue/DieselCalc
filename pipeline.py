"""Orchestration: local parse -> optional Groq route fallback -> calculation."""

from __future__ import annotations

from analysis import calculate
from db import Database
from groq_client import (
    AiError,
    ask_groq_for_route,
    get_groq_api_key,
    get_groq_model,
    propose_new_route,
)
from models import Analysis, Norm, UnmatchedLine
from parser import parse_local


def resolve_unmatched(
    items: list[UnmatchedLine],
    norms: list[Norm],
    db: Database,
    api_key: str,
    model: str,
    *,
    propose_routes: bool = True,
) -> None:
    """Resolve unmatched lines via cache -> Groq -> manual list.

    Only unmatched lines are sent to the AI (small token cost).  AI failures
    never stop the local analysis; those lines simply remain manual.
    """
    api_key = api_key or ""
    route_names = [n.route for n in norms]
    alias_map = {n.route: n.aliases for n in norms}

    for item in items:
        route = db.get_cached_route(item.line)
        if route is not None and route not in route_names:
            route = None  # stale cache entry; destination may have been deleted
        if route is None and api_key:
            route = ask_groq_for_route(
                item.line, route_names, api_key, model=model, aliases=alias_map
            )
            if route:
                db.save_cached_route(item.line, route)  # never pay twice

        if route in route_names:
            item.ai_route = route
            item.match_method = "ai"
            if item.trip is not None:
                item.trip.route = route
                item.trip.match_method = "ai"
        else:
            item.needs_manual = True
            if api_key and propose_routes:
                proposed = propose_new_route(item.line, route_names, api_key, model=model)
                if proposed:
                    item.proposed_route = proposed


def analyze_text(
    raw_text: str,
    db: Database,
    day: str = "",
    use_ai: bool = True,
    api_key: str = "",
    ai_model: str = "",
) -> Analysis:
    """Run all steps: local parse -> optional Groq fallback -> calculation."""
    norms = db.get_active_norms()
    tolerance = db.get_tolerance()
    watch_margin = db.get_watch_margin()
    backload_min = db.get_float_setting("backload_norm_min", 190.0)
    backload_max = db.get_float_setting("backload_norm_max", 200.0)
    wait_liters = db.get_float_setting("wait_allowance_liters", 32.0)
    wait_hours = db.get_float_setting("wait_per_hours", 12.0)

    drivers, extras, unmatched = parse_local(raw_text, norms)

    manual_items: list[UnmatchedLine] = []
    if unmatched:
        if use_ai:
            key = api_key or get_groq_api_key(db)
            model = ai_model or get_groq_model(db)
            try:
                resolve_unmatched(unmatched, norms, db, key, model=model)
            except AiError:
                # Route resolution is best-effort; local analysis continues.
                pass
        manual_items = [
            u for u in unmatched if u.needs_manual or u.proposed_route or not u.ai_route
        ]

    results = calculate(
        drivers,
        norms,
        tolerance,
        backload_min,
        backload_max,
        wait_liters,
        wait_hours,
        watch_margin,
    )
    return Analysis(
        results=results,
        extras=extras,
        manual_items=manual_items,
        raw_text=raw_text,
        day=day,
    )


def reanalyze_saved(
    db: Database,
    entry: dict,
    *,
    use_ai: bool = True,
    api_key: str = "",
    ai_model: str = "",
) -> Analysis:
    """Re-run a saved day with the current destination scale.

    The saved day is not modified here; the caller decides whether to update the
    history row.  This keeps "change a destination" from silently changing past
    results while still offering an explicit Re-analyze action.
    """
    data = entry.get("data", {}) or {}
    clarified = str(data.get("clarified_text", "") or "").strip()
    raw = str(data.get("raw_text", "") or "").strip()
    text = clarified or raw
    analysis = analyze_text(
        text,
        db,
        day=str(entry.get("day", "") or data.get("day", "")),
        use_ai=use_ai,
        api_key=api_key,
        ai_model=ai_model,
    )
    analysis.raw_text = raw or analysis.raw_text
    analysis.clarified_text = clarified
    return analysis
