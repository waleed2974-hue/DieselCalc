"""Matplotlib figures embedded in the Qt results screen."""

from __future__ import annotations

from matplotlib.figure import Figure

from analysis import result_flag
from models import DriverResult
from ui.theme import DARK, LIGHT


def _colors(dark: bool) -> dict[str, str]:
    return DARK if dark else LIGHT


def actual_norm_figure(results: list[DriverResult], dark: bool = False) -> Figure:
    colors = _colors(dark)
    fig = Figure(figsize=(6.2, 3.4), dpi=100)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor(colors["surface"])
    ax.set_facecolor(colors["surface"])
    ax.tick_params(colors=colors["muted"])
    for spine in ax.spines.values():
        spine.set_color(colors["border"])

    if not results:
        ax.text(
            0.5, 0.5, "No data", ha="center", va="center",
            transform=ax.transAxes, color=colors["muted"],
        )
        ax.set_xticks([])
        ax.set_yticks([])
        fig.tight_layout()
        return fig

    x = list(range(len(results)))
    width = 0.38
    ax.bar(
        [i - width / 2 for i in x],
        [r.actual for r in results],
        width,
        label="Actual",
        color=colors["amber"],
    )
    ax.bar(
        [i + width / 2 for i in x],
        [getattr(r, "norm_max", r.norm) or r.norm for r in results],
        width,
        label="Norm (max)",
        color=colors["border"],
    )
    ax.set_xticks(x, [r.driver for r in results], rotation=25, ha="right", color=colors["muted"])
    ax.set_ylabel("Litres", color=colors["muted"])
    ax.set_title("Actual vs norm per driver", color=colors["text"])
    legend = ax.legend(facecolor=colors["surface"], edgecolor=colors["border"])
    for text in legend.get_texts():
        text.set_color(colors["text"])
    fig.tight_layout()
    return fig


def diff_figure(results: list[DriverResult], dark: bool = False) -> Figure:
    colors = _colors(dark)
    fig = Figure(figsize=(6.2, 3.4), dpi=100)
    ax = fig.add_subplot(111)
    fig.patch.set_facecolor(colors["surface"])
    ax.set_facecolor(colors["surface"])
    ax.tick_params(colors=colors["muted"])
    for spine in ax.spines.values():
        spine.set_color(colors["border"])

    if not results:
        ax.text(
            0.5, 0.5, "No data", ha="center", va="center",
            transform=ax.transAxes, color=colors["muted"],
        )
        ax.set_xticks([])
        ax.set_yticks([])
        fig.tight_layout()
        return fig

    ordered = sorted(results, key=lambda r: getattr(r, "diff_pct_vs_norm", r.diff_pct), reverse=True)
    palette = {
        "High": colors["red"],
        "Watch": colors["amber"],
        "Normal": colors["green"],
    }
    ax.barh(
        [r.driver for r in ordered],
        [getattr(r, "diff_pct_vs_norm", r.diff_pct) for r in ordered],
        color=[palette.get(result_flag(r), colors["muted"]) for r in ordered],
    )
    ax.invert_yaxis()
    ax.axvline(0, color=colors["border"], linewidth=0.9)
    ax.set_xlabel("Difference from norm (%)", color=colors["muted"])
    ax.set_title("Difference from norm (highest first)", color=colors["text"])
    fig.tight_layout()
    return fig
