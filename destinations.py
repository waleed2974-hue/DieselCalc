"""Destination manager: validation, CRUD, CSV import/export and route matching.

Matching order is deliberately deterministic:
1. exact destination name,
2. exact alias,
3. fuzzy match (difflib, cutoff 0.8),
4. Groq fallback for lines that are still unknown (handled by the pipeline),
5. manual fix.
"""

from __future__ import annotations

import csv
import difflib
import math
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from db import Database
from models import Destination, Norm, RouteMatch
from textutils import FUZZY_CUTOFF, normalise


class DestinationError(ValueError):
    """A validation/duplicate error that can be shown inline in the UI."""


@dataclass
class ImportReport:
    added: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.added + self.updated + self.skipped

    def summary(self) -> str:
        parts = [
            f"{self.added} added",
            f"{self.updated} updated",
            f"{self.skipped} skipped",
        ]
        text = ", ".join(parts)
        if self.errors:
            text += f"; {len(self.errors)} error(s)"
        return text


def _clean_aliases(aliases: Iterable[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for alias in aliases:
        clean = str(alias).strip()
        key = clean.lower()
        if clean and key not in seen:
            out.append(clean)
            seen.add(key)
    return out


def _parse_bool(value: object, default: bool = True) -> bool:
    text = str(value or "").strip().lower()
    if not text:
        return default
    return text in {"1", "true", "yes", "y", "on", "active"}


class DestinationMatcher:
    """Match free-text trip destinations against active destinations."""

    def __init__(self, destinations: Iterable[Destination]):
        self.destinations = [d for d in destinations if d.active]

    @classmethod
    def from_norms(cls, norms: Iterable[Norm]) -> "DestinationMatcher":
        return cls(
            Destination(
                id=n.id,
                name=n.route,
                norm_litres=n.norm,
                back_load_norm_litres=n.back_load_norm,
                aliases=list(n.aliases),
                active=n.active,
            )
            for n in norms
        )

    def match(self, destination: str) -> RouteMatch | None:
        target = normalise(destination)
        if not target:
            return None

        # 1. exact destination name
        for d in self.destinations:
            if normalise(d.name) == target:
                return RouteMatch(d.name, "exact", 1.0)

        # 2. exact alias
        for d in self.destinations:
            for alias in d.aliases:
                if normalise(alias) == target:
                    return RouteMatch(d.name, "alias", 1.0)

        # 3. fuzzy match; substring containment is a strong hint.
        best_route: str | None = None
        best_score = 0.0
        for d in self.destinations:
            for candidate in [d.name, *d.aliases]:
                c = normalise(candidate)
                if not c:
                    continue
                score = difflib.SequenceMatcher(None, target, c).ratio()
                if c in target or target in c:
                    score = max(score, 0.95)
                if score > best_score:
                    best_route, best_score = d.name, score
        if best_route is not None and best_score >= FUZZY_CUTOFF:
            return RouteMatch(best_route, "fuzzy", best_score)
        return None


class DestinationManager:
    """Business rules around the destination table.

    The UI should call this class rather than writing SQL directly.  It keeps
    validation, duplicate checks and CSV handling out of the UI layer.
    """

    def __init__(self, db: Database):
        self.db = db

    # -- reads -------------------------------------------------------------
    def list(self, search: str = "", *, include_inactive: bool = True) -> list[Destination]:
        return self.db.list_destinations(search, include_inactive=include_inactive)

    def get(self, destination_id: int) -> Destination | None:
        return self.db.get_destination(destination_id)

    def get_by_name(self, name: str) -> Destination | None:
        return self.db.get_destination_by_name(name)

    def matcher(self) -> DestinationMatcher:
        return DestinationMatcher(self.db.list_destinations(include_inactive=False))

    def norms(self) -> list[Norm]:
        return self.db.get_active_norms()

    # -- validation --------------------------------------------------------
    @staticmethod
    def _validate_numbers(norm_litres: float, back_load_norm_litres: float | None) -> None:
        try:
            norm = float(norm_litres)
        except (TypeError, ValueError) as exc:
            raise DestinationError("Norm litres must be a number.") from exc
        if not math.isfinite(norm) or norm < 0:
            raise DestinationError("Norm litres must be zero or a positive number.")
        if back_load_norm_litres is not None:
            try:
                backload = float(back_load_norm_litres)
            except (TypeError, ValueError) as exc:
                raise DestinationError("Back-load norm must be a number or blank.") from exc
            if not math.isfinite(backload) or backload < 0:
                raise DestinationError(
                    "Back-load norm must be zero or a positive number, or blank."
                )

    def _check_name(self, name: str, *, exclude_id: int | None = None) -> str:
        clean = str(name or "").strip()
        if not clean:
            raise DestinationError("Destination name is required.")
        if len(clean) > 120:
            raise DestinationError("Destination name is too long (maximum 120 characters).")
        existing = self.db.get_destination_by_name(clean)
        if existing and existing.id != exclude_id:
            raise DestinationError(f"A destination named '{clean}' already exists.")
        return clean

    def _check_alias_conflicts(
        self, aliases: list[str], *, exclude_id: int | None = None
    ) -> None:
        for other in self.db.list_destinations():
            if other.id == exclude_id:
                continue
            other_keys = {normalise(other.name)} | {normalise(a) for a in other.aliases}
            for alias in aliases:
                if normalise(alias) in other_keys:
                    raise DestinationError(
                        f"Alias '{alias}' is already used by '{other.name}'."
                    )

    # -- writes ------------------------------------------------------------
    def add(
        self,
        name: str,
        norm_litres: float,
        back_load_norm_litres: float | None = None,
        aliases: Iterable[str] = (),
        active: bool = True,
    ) -> Destination:
        clean_name = self._check_name(name)
        self._validate_numbers(norm_litres, back_load_norm_litres)
        clean_aliases = _clean_aliases(aliases)
        self._check_alias_conflicts(clean_aliases)
        try:
            return self.db.add_destination(
                clean_name,
                float(norm_litres),
                float(back_load_norm_litres)
                if back_load_norm_litres is not None
                else None,
                clean_aliases,
                active,
            )
        except sqlite3.IntegrityError as exc:
            raise DestinationError(
                f"A destination named '{clean_name}' already exists."
            ) from exc

    def update(
        self,
        destination_id: int,
        *,
        name: str,
        norm_litres: float,
        back_load_norm_litres: float | None,
        aliases: Iterable[str],
        active: bool,
    ) -> Destination:
        current = self.db.get_destination(destination_id)
        if not current:
            raise DestinationError("That destination no longer exists.")
        clean_name = self._check_name(name, exclude_id=destination_id)
        self._validate_numbers(norm_litres, back_load_norm_litres)
        clean_aliases = _clean_aliases(aliases)
        self._check_alias_conflicts(clean_aliases, exclude_id=destination_id)
        try:
            updated = self.db.update_destination(
                destination_id,
                name=clean_name,
                norm_litres=float(norm_litres),
                back_load_norm_litres=(
                    float(back_load_norm_litres)
                    if back_load_norm_litres is not None
                    else None
                ),
                aliases=clean_aliases,
                active=active,
            )
        except sqlite3.IntegrityError as exc:
            raise DestinationError(
                f"A destination named '{clean_name}' already exists."
            ) from exc
        if not updated:
            raise DestinationError("That destination no longer exists.")
        return updated

    def delete(self, destination_id: int) -> None:
        self.db.delete_destination(destination_id)

    def set_active(self, destination_id: int, active: bool) -> None:
        self.db.set_destination_active(destination_id, active)

    def add_alias(self, route: str, alias: str) -> bool:
        return self.db.add_alias(route, alias)

    # -- CSV ---------------------------------------------------------------
    @staticmethod
    def _normalise_header(value: str) -> str:
        return (
            str(value or "")
            .strip()
            .lower()
            .replace(" ", "_")
            .replace("-", "_")
        )

    def import_csv(self, path: str | Path, *, update_existing: bool = False) -> ImportReport:
        report = ImportReport()
        seen_names: set[str] = set()
        file_path = Path(path)
        if not file_path.exists():
            raise DestinationError(f"CSV file not found: {file_path}")
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise DestinationError("The CSV file has no header row.")
            header_map = {self._normalise_header(h): h for h in reader.fieldnames}
            name_key = header_map.get("name") or header_map.get("route") or header_map.get("destination")
            norm_key = header_map.get("norm_litres") or header_map.get("norm") or header_map.get("litres")
            back_key = (
                header_map.get("back_load_norm_litres")
                or header_map.get("back_load_norm")
                or header_map.get("backload_norm")
            )
            alias_key = header_map.get("aliases") or header_map.get("alias")
            active_key = header_map.get("active") or header_map.get("enabled")
            if not name_key or not norm_key:
                raise DestinationError(
                    "CSV needs at least 'name' and 'norm_litres' columns."
                )
            for row_number, row in enumerate(reader, start=2):
                name = str(row.get(name_key, "") or "").strip()
                if not name:
                    report.skipped += 1
                    report.errors.append(f"Row {row_number}: missing name.")
                    continue
                key = name.lower()
                if key in seen_names:
                    report.skipped += 1
                    report.errors.append(f"Row {row_number}: duplicate name '{name}' in file.")
                    continue
                seen_names.add(key)
                try:
                    norm = float(str(row.get(norm_key, "") or "").strip())
                    back_text = str(row.get(back_key, "") or "").strip() if back_key else ""
                    back = float(back_text) if back_text else None
                    aliases = _clean_aliases(
                        str(row.get(alias_key, "") or "").replace(";", ",").split(",")
                    ) if alias_key else []
                    active = _parse_bool(row.get(active_key, ""), default=True) if active_key else True
                    existing = self.get_by_name(name)
                    if existing:
                        if not update_existing:
                            report.skipped += 1
                            report.errors.append(
                                f"Row {row_number}: '{name}' already exists (skipped)."
                            )
                            continue
                        self.update(
                            existing.id or 0,
                            name=name,
                            norm_litres=norm,
                            back_load_norm_litres=back,
                            aliases=aliases,
                            active=active,
                        )
                        report.updated += 1
                    else:
                        self.add(name, norm, back, aliases, active)
                        report.added += 1
                except (ValueError, DestinationError) as exc:
                    report.skipped += 1
                    report.errors.append(f"Row {row_number}: {exc}")
        return report

    def export_csv(self, path: str | Path) -> int:
        destinations = self.list(include_inactive=True)
        with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["name", "norm_litres", "back_load_norm_litres", "aliases", "active"]
            )
            for d in destinations:
                writer.writerow(
                    [
                        d.name,
                        f"{d.norm_litres:g}",
                        "" if d.back_load_norm_litres is None else f"{d.back_load_norm_litres:g}",
                        ", ".join(d.aliases),
                        1 if d.active else 0,
                    ]
                )
        return len(destinations)
