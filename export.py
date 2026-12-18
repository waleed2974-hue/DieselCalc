"""Excel/CSV/chart export helpers.  No API key or secret is ever exported."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from analysis import result_flag
from models import DriverResult


def results_dataframe(results: list[DriverResult]) -> pd.DataFrame:
    """Build the export table used by Excel and CSV.

    The first eight columns keep the legacy names/order so existing
    spreadsheets and downstream tools continue to work.  New columns are added
    after them.
    """
    rows = [
        {
            "Driver": r.driver,
            "Trips": r.trip_count,
            "Trip routes": ", ".join(r.trips),
            "Norm (L)": r.norm,
            "Actual (L)": r.actual,
            "Diff L": r.diff_l,
            "Diff %": r.diff_pct,
            "Status": r.status,
            "Flag": result_flag(r),
            "Diff vs norm (L)": getattr(r, "diff_l_vs_norm", 0),
            "Diff vs norm (%)": getattr(r, "diff_pct_vs_norm", 0),
            "High limit (L)": getattr(r, "high_limit", 0),
            "Top contributing trips": " | ".join(getattr(r, "top_trips", []) or []),
            "Notes": getattr(r, "notes", ""),
        }
        for r in results
    ]
    columns = [
        "Driver", "Trips", "Trip routes", "Norm (L)", "Actual (L)",
        "Diff L", "Diff %", "Status", "Flag", "Diff vs norm (L)",
        "Diff vs norm (%)", "High limit (L)", "Top contributing trips", "Notes",
    ]
    return pd.DataFrame(rows, columns=columns)


def export_excel(results: list[DriverResult], path: str | Path) -> None:
    results_dataframe(results).to_excel(path, index=False, engine="openpyxl")


def export_csv(results: list[DriverResult], path: str | Path) -> None:
    results_dataframe(results).to_csv(path, index=False, encoding="utf-8-sig")


def save_charts_png(figures: list, base_path: str | Path) -> list[Path]:
    """Save the provided matplotlib figures next to ``base_path``."""
    base = Path(base_path)
    if base.suffix.lower() == ".png":
        base = base.with_suffix("")
    names = ["actual_vs_norm", "diff_pct", "trend"]
    saved: list[Path] = []
    for index, figure in enumerate(figures):
        suffix = names[index] if index < len(names) else f"chart_{index + 1}"
        target = base.with_name(f"{base.name}_{suffix}.png")
        figure.savefig(target, dpi=200, bbox_inches="tight")
        saved.append(target)
    return saved
