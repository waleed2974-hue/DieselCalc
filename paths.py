"""Filesystem locations used by the app and the packaged executable."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def database_path() -> Path:
    """Store the DB in AppData so the packaged .exe keeps history between runs."""
    base = Path(os.environ.get("APPDATA", Path.home()))
    folder = base / "DriverDieselAnalyzer"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "diesel_analyzer.db"


def resource_path(*parts: str) -> Path:
    """Find a bundled asset both when run from source and from the .exe."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base.joinpath(*parts)
