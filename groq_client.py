"""Groq API access with timeouts, retries/backoff and strict JSON validation.

Only the standard library is used.  The API key is read from the local Settings
database or ``GROQ_API_KEY`` and is never logged or included in error messages.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable

from models import AiAnalysis, AiDriverInsight, ClarifyResult, DriverResult, TrendReport

AI_MODEL = "openai/gpt-oss-120b"
GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_USER_AGENT = "DriverDieselAnalyzer/2.0"


class AiError(RuntimeError):
    """A readable AI failure that the GUI can show to the user."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


def get_groq_api_key(db) -> str:
    """Saved Settings key first, then the GROQ_API_KEY environment variable."""
    return (
        str(db.get_setting("groq_api_key", "") or "").strip()
        or os.environ.get("GROQ_API_KEY", "").strip()
    )


def get_groq_model(db) -> str:
    """Saved model, then GROQ_MODEL env var, then the app default."""
    return (
        str(db.get_setting("groq_model", "") or "").strip()
        or os.environ.get("GROQ_MODEL", "").strip()
        or AI_MODEL
    )


# ---------------------------------------------------------------------------
# Prompts and schemas
# ---------------------------------------------------------------------------

CLARIFY_SYSTEM_PROMPT = """You convert raw WhatsApp diesel trip messages into JSON.

Return ONLY valid JSON in exactly this shape:
{"drivers":[{"name":"string","liters":number,"trips":[{"from":"string","to":"string","backload":"string","wait_hours":number}],"extras":["string"]}],"extras":["string"]}

Rules:
- A driver line contains a person's name followed by a litre number (e.g. "Khurram Shahzad 430 liter").
- Each "X to Y" line is one trip. from = X, to = Y.
- A "Back Load ..." line belongs to the trip directly above it. Put its text in that trip's backload field, without the words "Back Load".
- A waiting line belongs to the trip directly above it. wait_hours is a number, else 0.
- Keep every litre value, place and name exactly as written. Never invent, merge, or drop a trip.
- Lines like "Oman Received Diesel 346 liter", "Return", "MRV", "MIV" are extras. Keep them in extras; do not treat them as drivers or trips.
- Use an empty string when a field is not present. Use 0 for wait_hours.
- Do not add commentary."""

CLARIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "drivers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "liters": {"type": "number"},
                    "trips": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "from": {"type": "string"},
                                "to": {"type": "string"},
                                "backload": {"type": "string"},
                                "wait_hours": {"type": "number"},
                            },
                            "required": ["from", "to", "backload", "wait_hours"],
                            "additionalProperties": False,
                        },
                    },
                    "extras": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "liters", "trips", "extras"],
                "additionalProperties": False,
            },
        },
        "extras": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["drivers", "extras"],
    "additionalProperties": False,
}

ROUTE_SCHEMA = {
    "type": "object",
    "properties": {"route": {"type": "string"}},
    "required": ["route"],
    "additionalProperties": False,
}

AI_ANALYSIS_SCHEMA = {
    "type": "object",
    "properties": {
        "drivers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "status": {"type": "string", "enum": ["normal", "watch", "high"]},
                    "reason": {"type": "string"},
                    "top_trips": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "status", "reason", "top_trips"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["drivers"],
    "additionalProperties": False,
}

AI_ANALYSIS_SYSTEM_PROMPT = """You explain already-calculated diesel consumption results.

The numbers and statuses were calculated by the app. You must NEVER change,
invent or recalculate litres, norms, differences or statuses. Only explain them.

Return ONLY valid JSON in exactly this shape:
{"drivers":[{"name":"string","status":"normal|watch|high","reason":"string","top_trips":["string"]}]}

Rules:
- Include one entry for each driver in the input.
- status must exactly match the provided computed status (normal, watch or high).
- reason: one short, plain-language sentence (maximum 200 characters) explaining
  the provided numbers. Do not mention a different litre value.
- top_trips: up to 3 trip lines from that driver's provided trip list, most
  important first. Use the exact strings from the input.
- Do not add commentary outside the JSON."""

TREND_SUMMARY_SYSTEM_PROMPT = """You write one short paragraph about diesel consumption trends.
Use ONLY the statistics provided. Do not invent drivers, litres or days.
Do not change any status. Keep it under 120 words and plain-language."""


# ---------------------------------------------------------------------------
# Low-level HTTP + retry
# ---------------------------------------------------------------------------

def _clean_text(value) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _as_number(value) -> float:
    """Accept 430, "430", "430 liter" or "12 hours" and return a float."""
    if isinstance(value, (int, float)):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value or ""))
    return float(match.group()) if match else 0.0


def _message_text(data: dict) -> str:
    try:
        content = (data["choices"][0]["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise AiError("Groq returned an unexpected response.") from exc
    if not content:
        raise AiError("Groq returned an empty response. Try again.")
    return content


def _json_payload(text: str) -> dict:
    """Read JSON even if the model wrapped it in ``` fences."""
    text = str(text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise AiError("Groq did not return JSON. Try again.")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise AiError("Groq returned invalid JSON. Try again.") from exc
    if not isinstance(data, dict):
        raise AiError("Groq returned unexpected JSON.")
    return data


def _http_post(payload: dict, api_key: str, timeout: float) -> dict:
    """POST to Groq and return the parsed response JSON."""
    request = urllib.request.Request(
        GROQ_API_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Groq rejects requests without a User-Agent from some networks.
            "User-Agent": GROQ_USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        detail = body.strip()
        try:
            error_obj = json.loads(body).get("error", {}) or {}
            detail = error_obj.get("message") or detail
            extras = []
            if error_obj.get("code"):
                extras.append(f"code={error_obj['code']}")
            if error_obj.get("failed_generation"):
                extras.append(
                    f"failed_generation={str(error_obj['failed_generation'])[:400]}"
                )
            if extras:
                detail = f"{detail} ({'; '.join(extras)})"
        except (ValueError, AttributeError):
            pass
        if exc.code == 401:
            raise AiError(
                "Groq rejected the API key (401). Check it in Settings.",
                status_code=401,
            ) from exc
        if exc.code == 403:
            raise AiError(
                "Groq denied access (403). Check the key and model permissions.",
                status_code=403,
            ) from exc
        if exc.code == 429:
            raise AiError(
                "Groq rate limit reached (429). Wait a moment and try again.",
                status_code=429,
                retryable=True,
            ) from exc
        retryable = 500 <= exc.code < 600 or exc.code == 408
        raise AiError(
            f"Groq API error {exc.code}: {str(detail)[:700]}",
            status_code=exc.code,
            retryable=retryable,
        ) from exc
    except urllib.error.URLError as exc:
        raise AiError(
            f"Could not reach Groq: {exc.reason}", retryable=True
        ) from exc
    except TimeoutError as exc:
        raise AiError(
            "Groq took too long to answer. Check the internet and try again.",
            retryable=True,
        ) from exc
    except json.JSONDecodeError as exc:
        raise AiError("Groq returned an invalid response. Try again.") from exc


def groq_chat(
    messages: list[dict],
    api_key: str,
    model: str = AI_MODEL,
    *,
    json_mode: bool = False,
    response_format: dict | None = None,
    reasoning_effort: str | None = None,
    max_tokens: int = 2000,
    timeout: float = 30.0,
    retries: int = 3,
    backoff: float = 1.0,
    sleep_fn: Callable[[float], None] | None = None,
    http_fn: Callable[[dict, str, float], dict] | None = None,
) -> str:
    """Call Groq's chat endpoint with retries/backoff for transient failures."""
    api_key = (api_key or "").strip()
    if not api_key:
        raise AiError("No Groq API key. Add it in Settings first.")

    model_name = model or AI_MODEL
    payload: dict[str, Any] = {
        "model": model_name,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    elif json_mode:
        payload["response_format"] = {"type": "json_object"}
    if reasoning_effort and "gpt-oss" in model_name.lower():
        payload["reasoning_effort"] = reasoning_effort

    attempts = max(1, int(retries))
    sleep = sleep_fn or time.sleep
    post = http_fn or _http_post
    last_error: AiError | None = None
    for attempt in range(attempts):
        try:
            data = post(payload, api_key, timeout)
            return _message_text(data)
        except AiError as exc:
            last_error = exc
            if not exc.retryable or attempt >= attempts - 1:
                raise
            sleep(backoff * (2 ** attempt))
    raise last_error or AiError("Groq did not return a response.")


def _is_fatal(exc: AiError) -> bool:
    if exc.status_code in (401, 403, 429):
        return True
    if exc.retryable:
        return True
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "401", "403", "429", "api key", "rate limit",
            "could not reach", "too long",
        )
    )


def groq_json_response(
    messages: list[dict],
    api_key: str,
    model: str = AI_MODEL,
    *,
    schema: dict | None = None,
    schema_name: str = "result",
    max_tokens: int = 4096,
    timeout: float = 30.0,
    chat_fn: Callable[..., str] | None = None,
) -> dict:
    """Get a JSON object from Groq reliably.

    First tries strict Structured Outputs (json_schema). If the configured model
    does not support a schema, retries once without response_format and parses
    JSON from normal text.
    """
    attempts: list[dict | None] = []
    if schema is not None:
        attempts.append({
            "type": "json_schema",
            "json_schema": {
                "name": schema_name,
                "strict": True,
                "schema": schema,
            },
        })
    attempts.append(None)  # plain text fallback, still parsed as JSON

    chat = chat_fn or groq_chat
    last_error: AiError | None = None
    for response_format in attempts:
        try:
            content = chat(
                messages,
                api_key,
                model,
                response_format=response_format,
                reasoning_effort="low",
                max_tokens=max_tokens,
                timeout=timeout,
            )
            return _json_payload(content)
        except AiError as exc:
            last_error = exc
            if _is_fatal(exc):
                raise
            if response_format is None:
                raise
            continue

    raise last_error or AiError("Groq did not return JSON.")


# ---------------------------------------------------------------------------
# Clarify / route matching
# ---------------------------------------------------------------------------

def render_clarified(payload: dict) -> str:
    """Turn Groq's JSON into the plain-text pattern the local parser expects."""
    lines: list[str] = []
    drivers = payload.get("drivers")
    if not isinstance(drivers, list):
        drivers = []

    for driver in drivers:
        if not isinstance(driver, dict):
            continue
        name = _clean_text(driver.get("name"))
        liters = _as_number(driver.get("liters"))
        if not name or liters <= 0:
            continue

        lines.append(f"{name} {liters:g} liter")

        trips = driver.get("trips")
        if not isinstance(trips, list):
            trips = []
        for trip in trips:
            if not isinstance(trip, dict):
                continue
            origin = _clean_text(trip.get("from"))
            destination = _clean_text(trip.get("to"))
            if not destination:
                continue
            lines.append(f"{origin} to {destination}" if origin else destination)

            backload = _clean_text(trip.get("backload"))
            if backload:
                if not re.match(r"^back\s*load\b", backload, re.I):
                    backload = f"Back Load {backload}"
                lines.append(backload)

            wait_hours = _as_number(trip.get("wait_hours"))
            if wait_hours > 0:
                lines.append(f"Wait for offloading {wait_hours:g} hours")

        driver_extras = driver.get("extras")
        if isinstance(driver_extras, list):
            lines.extend(text for text in map(_clean_text, driver_extras) if text)
        lines.append("")

    extras = payload.get("extras")
    if isinstance(extras, list):
        lines.extend(text for text in map(_clean_text, extras) if text)

    return "\n".join(lines).strip()


def clarify_with_groq(
    raw_text: str,
    api_key: str,
    model: str = AI_MODEL,
    *,
    chat_fn: Callable[..., str] | None = None,
    timeout: float = 30.0,
) -> ClarifyResult:
    """Send the whole paste to Groq and return clean pattern text."""
    raw_text = (raw_text or "").strip()
    if not raw_text:
        raise AiError("Paste some WhatsApp diesel messages first.")

    payload = groq_json_response(
        [
            {"role": "system", "content": CLARIFY_SYSTEM_PROMPT},
            {"role": "user", "content": raw_text},
        ],
        api_key,
        model,
        schema=CLARIFY_SCHEMA,
        schema_name="diesel_trips",
        max_tokens=4096,
        timeout=timeout,
        chat_fn=chat_fn,
    )
    text = render_clarified(payload)

    driver_count = 0
    trip_count = 0
    drivers = payload.get("drivers")
    if isinstance(drivers, list):
        for driver in drivers:
            if not isinstance(driver, dict):
                continue
            if not _clean_text(driver.get("name")) or _as_number(driver.get("liters")) <= 0:
                continue
            driver_count += 1
            trips = driver.get("trips")
            if isinstance(trips, list):
                trip_count += sum(
                    1 for trip in trips
                    if isinstance(trip, dict) and _clean_text(trip.get("to"))
                )

    if not driver_count or not text:
        raise AiError(
            "Groq could not find a 'Name <litres> liter' driver line. "
            "Check the pasted text and try again."
        )
    return ClarifyResult(
        text=text, driver_count=driver_count, trip_count=trip_count, model=model
    )


def ask_groq_for_route(
    line: str,
    routes: list[str],
    api_key: str,
    model: str = AI_MODEL,
    aliases: dict[str, list[str]] | None = None,
    *,
    chat_fn: Callable[..., str] | None = None,
    timeout: float = 20.0,
) -> str | None:
    """Map one unmatched trip line to a configured route using Groq."""
    if not api_key or not routes:
        return None

    aliases = aliases or {}
    route_lines = "\n".join(
        "- " + route + (
            f" (aliases: {', '.join(aliases.get(route, []))})"
            if aliases.get(route) else ""
        )
        for route in routes
    )
    system_prompt = (
        "You map the DESTINATION of a diesel trip line to exactly one route. "
        'Return strict JSON only: {"route": ""}.\n'
        "Allowed routes:\n" + route_lines + "\n"
        "Use the destination (the text after ' to '), not the origin. "
        "If no route fits, return an empty route string."
    )
    try:
        payload = groq_json_response(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Line: {line}"},
            ],
            api_key,
            model,
            schema=ROUTE_SCHEMA,
            schema_name="route_match",
            max_tokens=1000,
            timeout=timeout,
            chat_fn=chat_fn,
        )
    except AiError:
        return None

    route = _clean_text(payload.get("route"))
    for name in routes:
        if route.lower() == name.lower():
            return name
    return None


def propose_new_route(
    line: str,
    known_routes: list[str],
    api_key: str,
    model: str = AI_MODEL,
    *,
    chat_fn: Callable[..., str] | None = None,
    timeout: float = 20.0,
) -> str | None:
    """Ask Groq for a short new route name when no known route fits."""
    if not api_key:
        return None
    system_prompt = (
        "A diesel trip line could not be matched to the existing route scale. "
        "Propose one short, human-readable destination/route name for it. "
        'Return strict JSON only: {"route": ""}. '
        "Return an empty string if the line is not a real route. "
        "Never return one of the known routes.\nKnown routes:\n"
        + "\n".join(f"- {r}" for r in known_routes)
    )
    try:
        payload = groq_json_response(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Line: {line}"},
            ],
            api_key,
            model,
            schema=ROUTE_SCHEMA,
            schema_name="new_route",
            max_tokens=500,
            timeout=timeout,
            chat_fn=chat_fn,
        )
    except AiError:
        return None
    route = _clean_text(payload.get("route"))
    if not route or len(route) > 80:
        return None
    if any(route.lower() == known.lower() for known in known_routes):
        return None
    if route.lower() in {"unknown", "n/a", "none", "route"}:
        return None
    return route


# ---------------------------------------------------------------------------
# AI analysis (explanation only)
# ---------------------------------------------------------------------------

def build_ai_payload(
    results: list[DriverResult],
    *,
    tolerance_pct: float,
    watch_margin_pct: float,
) -> dict:
    """Build the compact structured input sent to Groq for explanation."""
    return {
        "tolerance_pct": tolerance_pct,
        "watch_margin_pct": watch_margin_pct,
        "rule": "high if actual > norm*(1+tolerance%); watch within watch margin below high limit",
        "drivers": [
            {
                "name": r.driver,
                "actual_litres": r.actual,
                "norm_litres": r.norm,
                "norm_min_litres": r.norm_min,
                "norm_max_litres": r.norm_max,
                "difference_litres": r.diff_l_vs_norm,
                "difference_pct": r.diff_pct_vs_norm,
                "computed_status": (r.flag or ("High" if r.status == "Over" else "Normal")).lower(),
                "trips": list(r.trips),
                "backloads_and_waiting": r.notes,
                "top_trips": list(r.top_trips),
            }
            for r in results
        ],
    }


def validate_ai_analysis(
    payload: dict, computed_flags: dict[str, str]
) -> list[AiDriverInsight]:
    """Validate the strict AI-analysis JSON and reject unsafe text.

    - names must be known drivers,
    - status must exactly match the deterministic flag,
    - reasons must be non-empty strings,
    - top_trips must be a list of strings.

    Raises AiError on invalid JSON/schema/status.  Unknown driver names are
    ignored rather than allowed to inject text for a driver that does not exist.
    """
    if not isinstance(payload, dict):
        raise AiError("AI analysis was not a JSON object.")
    drivers = payload.get("drivers")
    if not isinstance(drivers, list):
        raise AiError("AI analysis JSON is missing a 'drivers' list.")

    computed_lookup = {name.lower(): flag.lower() for name, flag in computed_flags.items()}
    insights: list[AiDriverInsight] = []
    for item in drivers:
        if not isinstance(item, dict):
            raise AiError("AI analysis contains a driver entry that is not an object.")
        name = _clean_text(item.get("name"))
        status = _clean_text(item.get("status")).lower()
        reason = _clean_text(item.get("reason"))
        top_trips = item.get("top_trips")
        if not name:
            raise AiError("AI analysis contains an empty driver name.")
        if status not in {"normal", "watch", "high"}:
            raise AiError("AI analysis returned an invalid status.")
        if not isinstance(top_trips, list) or any(
            not isinstance(trip, str) for trip in top_trips
        ):
            raise AiError("AI analysis returned invalid top_trips.")
        if not reason:
            raise AiError("AI analysis returned an empty reason.")
        if len(reason) > 1000:
            raise AiError("AI analysis returned an overlong reason.")
        key = name.lower()
        if key not in computed_lookup:
            continue  # ignore hallucinated driver names
        if status != computed_lookup[key]:
            raise AiError(
                "AI analysis returned a status that conflicts with the calculated result."
            )
        insights.append(
            AiDriverInsight(
                name=name,
                status=status.capitalize(),
                reason=reason[:1000],
                top_trips=[_clean_text(t) for t in top_trips if _clean_text(t)][:3],
            )
        )
    if not insights:
        raise AiError("AI analysis did not include any known driver.")
    return insights


def analyze_with_groq(
    results: list[DriverResult],
    *,
    api_key: str,
    model: str = AI_MODEL,
    tolerance_pct: float = 5.0,
    watch_margin_pct: float = 3.0,
    chat_fn: Callable[..., str] | None = None,
    timeout: float = 40.0,
) -> AiAnalysis:
    """Ask Groq for explanations only; never for numbers or final statuses."""
    if not api_key:
        raise AiError("No Groq API key. Add it in Settings first.")
    if not results:
        raise AiError("There are no results to explain.")

    payload = build_ai_payload(
        results,
        tolerance_pct=tolerance_pct,
        watch_margin_pct=watch_margin_pct,
    )
    computed = {
        r.driver: (r.flag or ("High" if r.status == "Over" else "Normal"))
        for r in results
    }
    response = groq_json_response(
        [
            {"role": "system", "content": AI_ANALYSIS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Explain these already-calculated results:\n"
                + json.dumps(payload, ensure_ascii=False),
            },
        ],
        api_key,
        model,
        schema=AI_ANALYSIS_SCHEMA,
        schema_name="diesel_analysis",
        max_tokens=3000,
        timeout=timeout,
        chat_fn=chat_fn,
    )
    insights = validate_ai_analysis(response, computed)
    return AiAnalysis(
        drivers=insights,
        model=model,
        generated_at=datetime.now().isoformat(timespec="seconds"),
    )


def summarize_trend_with_groq(
    report: TrendReport,
    *,
    api_key: str,
    model: str = AI_MODEL,
    chat_fn: Callable[..., str] | None = None,
    timeout: float = 30.0,
) -> str:
    """Optional one-paragraph AI summary of already-computed trend stats."""
    if not api_key:
        raise AiError("No Groq API key. Add it in Settings first.")
    stats = {
        "saved_days": report.saved_days,
        "used_days": report.used_days,
        "window_days": report.window_days,
        "drivers": [
            {
                "driver": t.driver,
                "average_diff_pct": t.average_diff_pct,
                "high_days": t.high_days,
                "total_days": t.total_days,
                "slope_per_day": t.slope,
                "risk_score": t.risk_score,
                "label": t.label,
            }
            for t in report.drivers
        ],
    }
    content = None
    messages = [
        {"role": "system", "content": TREND_SUMMARY_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(stats, ensure_ascii=False)},
    ]
    if chat_fn is not None:
        content = chat_fn(messages, api_key, model, max_tokens=500, timeout=timeout)
    else:
        content = groq_chat(messages, api_key, model, max_tokens=500, timeout=timeout)
    text = _clean_text(content)
    if not text:
        raise AiError("Groq returned an empty trend summary.")
    return text[:1500]
