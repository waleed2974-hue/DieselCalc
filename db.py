"""SQLite storage and additive schema migrations.

The database file lives in ``%APPDATA%\\DriverDieselAnalyzer`` in the packaged
app.  Every migration is additive and a backup is written before the first
schema change.  The legacy tables (``norms``, ``settings``, ``ai_cache`` and
``history``) are kept so old data and older app builds still work.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Iterable

from models import Analysis, Destination, Norm

SCHEMA_VERSION = 3

# SHA-256 of the key that older builds embedded and seeded into settings.  The
# key itself is deliberately not present in this repository.  It is used only
# to find and delete that known leaked value during migration.
LEGACY_KEY_SHA256 = "991bc1f6fe36076abd649a8b9410a357954e0ac87ecb9b74f7e73cb271ec3745"

# Default norm scale: (route, norm in litres, aliases)
DEFAULT_NORMS = [
    ("UAQ", 220, ["umq", "uaq"]),
    ("Dubai DCC", 180, [
        "dcc", "dip", "dubai", "dip tecno park", "dip techno park",
        "tecno park", "techno park", "dubai investments park", "dic", "aghtia",
    ]),
    ("Ras Al Khaimah", 260, ["rak", "ras al khaimah"]),
    ("Oman", 300, ["oman", "muscat", "muscat sur"]),
    ("Abu Dhabi", 150, ["abu dhabi", "mussafa", "musafa", "al ain"]),
    ("Fujairah", 280, ["fujairah"]),
    ("Bedazayed", 220, ["bed zayed", "bedazayed"]),
]

DEFAULT_SETTINGS = {
    "tolerance": "5",
    "watch_margin_pct": "3",
    "theme": "light",
    "backload_norm_min": "190",
    "backload_norm_max": "200",
    "wait_allowance_liters": "32",
    "wait_per_hours": "12",
    "trend_window_days": "14",
    "min_trend_days": "3",
    "window_width": "1280",
    "window_height": "860",
    "groq_model": "openai/gpt-oss-120b",
}

CACHE_KEY_RE = re.compile(r"\s+")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _split_aliases(value: str) -> list[str]:
    return [a.strip() for a in str(value or "").split(",") if a.strip()]


def _is_leaked_key(value: str) -> bool:
    value = str(value or "").strip()
    if not value:
        return False
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return digest == LEGACY_KEY_SHA256


class Database:
    """Small wrapper around sqlite3. Everything is stored in one local file."""

    def __init__(
        self,
        path: str | Path = "diesel_analyzer.db",
        *,
        migrate: bool = True,
        seed: bool = True,
    ):
        self.path = str(path)
        self._is_memory = self.path == ":memory:" or self.path.startswith("file::memory:")
        if not self._is_memory:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=10.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 5000")
        if not self._is_memory:
            try:
                self.conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.DatabaseError:
                pass
        self.backup_file: Path | None = None
        if migrate:
            self._create_base_tables()
            self._migrate()
        if seed:
            self._seed_defaults()

    # -- connection / migrations ------------------------------------------
    def close(self) -> None:
        self.conn.close()

    def _table_exists(self, name: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        return row is not None

    def _column_exists(self, table: str, column: str) -> bool:
        if not self._table_exists(table):
            return False
        rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        return any(r["name"] == column for r in rows)

    def _create_base_tables(self) -> None:
        with self.conn:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS norms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    route TEXT NOT NULL UNIQUE,
                    norm REAL NOT NULL,
                    aliases TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_cache (
                    line_text TEXT PRIMARY KEY,
                    route TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day TEXT NOT NULL,
                    raw_text TEXT NOT NULL,
                    analysis_json TEXT NOT NULL,
                    saved_at TEXT NOT NULL
                );
                """
            )

    def _current_version(self) -> int:
        if not self._table_exists("schema_version"):
            return 0
        row = self.conn.execute("SELECT version FROM schema_version WHERE id = 1").fetchone()
        return int(row["version"]) if row else 0

    def _backup(self, version: int) -> None:
        """Copy the live DB before a migration and remove the leaked key."""
        if self._is_memory:
            return
        source = Path(self.path)
        if not source.exists():
            return
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = source.with_name(f"{source.stem}.backup-v{version}-{stamp}{source.suffix}")
        dest_conn = sqlite3.connect(str(backup))
        try:
            with dest_conn:
                self.conn.backup(dest_conn)
        finally:
            dest_conn.close()
        self.backup_file = backup
        # A backup is meant to preserve data, but not a known compromised key.
        self._sanitize_settings_in_file(backup)

    @staticmethod
    def _sanitize_settings_in_file(path: Path) -> None:
        try:
            conn = sqlite3.connect(str(path))
            conn.row_factory = sqlite3.Row
            try:
                with conn:
                    removed = Database._sanitize_settings(conn)
                if removed:
                    # Rebuild the file so deleted key bytes do not survive in
                    # free pages.  VACUUM must run outside a transaction.
                    conn.execute("VACUUM")
            finally:
                conn.close()
        except sqlite3.DatabaseError:
            pass

    @staticmethod
    def _sanitize_settings(conn: sqlite3.Connection) -> bool:
        """Delete the known leaked key and empty legacy key rows.

        Returns True when a row was deleted so callers can purge free pages.
        """
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone():
            return False
        removed = False
        for key in ("groq_api_key", "api_key"):
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if not row:
                continue
            value = str(row["value"] or "")
            if _is_leaked_key(value) or (key == "api_key" and not value.strip()):
                conn.execute("DELETE FROM settings WHERE key = ?", (key,))
                removed = True
        return removed

    def _migrate(self) -> None:
        current = self._current_version()
        if current >= SCHEMA_VERSION:
            return
        self._backup(current)
        with self.conn:
            self.conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "id INTEGER PRIMARY KEY CHECK (id = 1), "
                "version INTEGER NOT NULL)"
            )
            if current < 1:
                self._migrate_v1()
            if current < 2:
                self._migrate_v2()
            if current < 3:
                self._migrate_v3()
            self.conn.execute(
                "INSERT INTO schema_version (id, version) VALUES (1, ?) "
                "ON CONFLICT(id) DO UPDATE SET version = excluded.version",
                (SCHEMA_VERSION,),
            )
        if current < 3:
            # v3 deletes the leaked key.  Rebuild once so its bytes are not
            # left behind in free pages of the live database.
            self.conn.execute("VACUUM")

    def _migrate_v1(self) -> None:
        """Create destinations and copy the legacy norm scale into it."""
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS destinations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                norm_litres REAL NOT NULL DEFAULT 0,
                back_load_norm_litres REAL,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(name COLLATE NOCASE)
            );
            CREATE TABLE IF NOT EXISTS destination_aliases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                destination_id INTEGER NOT NULL
                    REFERENCES destinations(id) ON DELETE CASCADE,
                alias TEXT NOT NULL COLLATE NOCASE,
                UNIQUE(destination_id, alias)
            );
            CREATE INDEX IF NOT EXISTS idx_destination_aliases_alias
                ON destination_aliases(alias COLLATE NOCASE);
            """
        )
        now = _now()
        rows = self.conn.execute(
            "SELECT route, norm, aliases FROM norms ORDER BY id"
        ).fetchall()
        for row in rows:
            existing = self.conn.execute(
                "SELECT id FROM destinations WHERE name = ? COLLATE NOCASE",
                (row["route"],),
            ).fetchone()
            if existing:
                dest_id = int(existing["id"])
            else:
                cur = self.conn.execute(
                    "INSERT INTO destinations "
                    "(name, norm_litres, back_load_norm_litres, active, created_at, updated_at) "
                    "VALUES (?, ?, NULL, 1, ?, ?)",
                    (row["route"], float(row["norm"]), now, now),
                )
                dest_id = int(cur.lastrowid)
            for alias in _split_aliases(row["aliases"]):
                self.conn.execute(
                    "INSERT OR IGNORE INTO destination_aliases (destination_id, alias) "
                    "VALUES (?, ?)",
                    (dest_id, alias),
                )

    def _migrate_v2(self) -> None:
        """Additive history/settings fields for the upgraded app."""
        if not self._column_exists("history", "reanalyzed_at"):
            self.conn.execute("ALTER TABLE history ADD COLUMN reanalyzed_at TEXT")
        for key, value in DEFAULT_SETTINGS.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

    def _migrate_v3(self) -> None:
        """Security cleanup: remove the key that older builds seeded."""
        self._sanitize_settings(self.conn)
        for key, value in DEFAULT_SETTINGS.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

    def _seed_defaults(self) -> None:
        """Insert the default scale/settings on first run only."""
        with self.conn:
            norm_count = self.conn.execute("SELECT COUNT(*) FROM norms").fetchone()[0]
            dest_count = 0
            if self._table_exists("destinations"):
                dest_count = self.conn.execute(
                    "SELECT COUNT(*) FROM destinations"
                ).fetchone()[0]
            if norm_count == 0 and dest_count == 0:
                now = _now()
                for route, norm, aliases in DEFAULT_NORMS:
                    self.conn.execute(
                        "INSERT INTO norms (route, norm, aliases) VALUES (?, ?, ?)",
                        (route, norm, ", ".join(aliases)),
                    )
                    cur = self.conn.execute(
                        "INSERT INTO destinations "
                        "(name, norm_litres, back_load_norm_litres, active, created_at, updated_at) "
                        "VALUES (?, ?, NULL, 1, ?, ?)",
                        (route, float(norm), now, now),
                    )
                    for alias in aliases:
                        self.conn.execute(
                            "INSERT OR IGNORE INTO destination_aliases "
                            "(destination_id, alias) VALUES (?, ?)",
                            (int(cur.lastrowid), alias),
                        )
            for key, value in DEFAULT_SETTINGS.items():
                self.conn.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                    (key, value),
                )
            # Never seed an API key.  The key comes from Settings or GROQ_API_KEY.
            self._sanitize_settings(self.conn)

    # -- destinations ------------------------------------------------------
    def _aliases_for(self, destination_id: int) -> list[str]:
        rows = self.conn.execute(
            "SELECT alias FROM destination_aliases WHERE destination_id = ? "
            "ORDER BY id",
            (destination_id,),
        ).fetchall()
        return [r["alias"] for r in rows]

    def _destination_from_row(self, row: sqlite3.Row) -> Destination:
        return Destination(
            id=int(row["id"]),
            name=row["name"],
            norm_litres=float(row["norm_litres"]),
            back_load_norm_litres=(
                float(row["back_load_norm_litres"])
                if row["back_load_norm_litres"] is not None
                else None
            ),
            aliases=self._aliases_for(int(row["id"])),
            active=bool(row["active"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def list_destinations(
        self, search: str = "", *, include_inactive: bool = True
    ) -> list[Destination]:
        clauses: list[str] = []
        params: list[object] = []
        if not include_inactive:
            clauses.append("d.active = 1")
        if search.strip():
            clauses.append("(d.name LIKE ? OR a.alias LIKE ?)")
            like = f"%{search.strip()}%"
            params.extend([like, like])
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self.conn.execute(
            f"""
            SELECT DISTINCT d.*
            FROM destinations d
            LEFT JOIN destination_aliases a ON a.destination_id = d.id
            {where}
            ORDER BY d.name COLLATE NOCASE
            """,
            params,
        ).fetchall()
        return [self._destination_from_row(r) for r in rows]

    def get_destination(self, destination_id: int) -> Destination | None:
        row = self.conn.execute(
            "SELECT * FROM destinations WHERE id = ?", (destination_id,)
        ).fetchone()
        return self._destination_from_row(row) if row else None

    def get_destination_by_name(self, name: str) -> Destination | None:
        row = self.conn.execute(
            "SELECT * FROM destinations WHERE name = ? COLLATE NOCASE", (name.strip(),)
        ).fetchone()
        return self._destination_from_row(row) if row else None

    def add_destination(
        self,
        name: str,
        norm_litres: float,
        back_load_norm_litres: float | None = None,
        aliases: Iterable[str] = (),
        active: bool = True,
    ) -> Destination:
        now = _now()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO destinations "
                "(name, norm_litres, back_load_norm_litres, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    name.strip(),
                    float(norm_litres),
                    float(back_load_norm_litres)
                    if back_load_norm_litres is not None
                    else None,
                    1 if active else 0,
                    now,
                    now,
                ),
            )
            dest_id = int(cur.lastrowid)
            self._insert_aliases(dest_id, aliases)
        dest = self.get_destination(dest_id)
        assert dest is not None
        return dest

    def update_destination(
        self,
        destination_id: int,
        *,
        name: str,
        norm_litres: float,
        back_load_norm_litres: float | None,
        aliases: Iterable[str],
        active: bool,
    ) -> Destination | None:
        with self.conn:
            self.conn.execute(
                "UPDATE destinations SET name = ?, norm_litres = ?, "
                "back_load_norm_litres = ?, active = ?, updated_at = ? WHERE id = ?",
                (
                    name.strip(),
                    float(norm_litres),
                    float(back_load_norm_litres)
                    if back_load_norm_litres is not None
                    else None,
                    1 if active else 0,
                    _now(),
                    destination_id,
                ),
            )
            self.conn.execute(
                "DELETE FROM destination_aliases WHERE destination_id = ?",
                (destination_id,),
            )
            self._insert_aliases(destination_id, aliases)
        return self.get_destination(destination_id)

    def _insert_aliases(self, destination_id: int, aliases: Iterable[str]) -> None:
        seen: set[str] = set()
        for alias in aliases:
            clean = str(alias).strip()
            key = clean.lower()
            if not clean or key in seen:
                continue
            seen.add(key)
            self.conn.execute(
                "INSERT OR IGNORE INTO destination_aliases (destination_id, alias) "
                "VALUES (?, ?)",
                (destination_id, clean),
            )

    def delete_destination(self, destination_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM destinations WHERE id = ?", (destination_id,))

    def set_destination_active(self, destination_id: int, active: bool) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE destinations SET active = ?, updated_at = ? WHERE id = ?",
                (1 if active else 0, _now(), destination_id),
            )

    # -- legacy norms API (kept for older callers/tests) -------------------
    def get_norms(self, *, active_only: bool = False) -> list[Norm]:
        if not self._table_exists("destinations"):
            rows = self.conn.execute(
                "SELECT route, norm, aliases FROM norms ORDER BY id"
            ).fetchall()
            return [
                Norm(
                    route=r["route"],
                    norm=float(r["norm"]),
                    aliases=_split_aliases(r["aliases"]),
                )
                for r in rows
            ]
        destinations = self.list_destinations(include_inactive=not active_only)
        # Preserve the legacy insertion order (by id) rather than alphabetical.
        destinations.sort(key=lambda d: d.id or 0)
        return [
            Norm(
                route=d.name,
                norm=d.norm_litres,
                aliases=list(d.aliases),
                back_load_norm=d.back_load_norm_litres,
                active=d.active,
                id=d.id,
            )
            for d in destinations
        ]

    def get_active_norms(self) -> list[Norm]:
        return self.get_norms(active_only=True)

    def save_norms(self, norms: list[Norm]) -> None:
        """Compatibility replacement used by the old Settings screen.

        Existing destination ids are kept where the name still exists so
        aliases/back-load norms are not lost unnecessarily.
        """
        with self.conn:
            keep_ids: list[int] = []
            for n in norms:
                row = self.conn.execute(
                    "SELECT id FROM destinations WHERE name = ? COLLATE NOCASE",
                    (n.route.strip(),),
                ).fetchone()
                if row:
                    dest_id = int(row["id"])
                    self.conn.execute(
                        "UPDATE destinations SET norm_litres = ?, back_load_norm_litres = ?, "
                        "active = ?, updated_at = ? WHERE id = ?",
                        (
                            float(n.norm),
                            float(n.back_load_norm)
                            if n.back_load_norm is not None
                            else None,
                            1 if n.active else 0,
                            _now(),
                            dest_id,
                        ),
                    )
                    self.conn.execute(
                        "DELETE FROM destination_aliases WHERE destination_id = ?",
                        (dest_id,),
                    )
                else:
                    cur = self.conn.execute(
                        "INSERT INTO destinations "
                        "(name, norm_litres, back_load_norm_litres, active, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            n.route.strip(),
                            float(n.norm),
                            float(n.back_load_norm)
                            if n.back_load_norm is not None
                            else None,
                            1 if n.active else 0,
                            _now(),
                            _now(),
                        ),
                    )
                    dest_id = int(cur.lastrowid)
                keep_ids.append(dest_id)
                self._insert_aliases(dest_id, n.aliases)
            if keep_ids:
                placeholders = ",".join("?" for _ in keep_ids)
                self.conn.execute(
                    f"DELETE FROM destinations WHERE id NOT IN ({placeholders})",
                    keep_ids,
                )
            else:
                self.conn.execute("DELETE FROM destinations")
            # Mirror the legacy table so an older build can still read it.
            self.conn.execute("DELETE FROM norms")
            for n in norms:
                self.conn.execute(
                    "INSERT INTO norms (route, norm, aliases) VALUES (?, ?, ?)",
                    (n.route.strip(), float(n.norm), ", ".join(n.aliases)),
                )

    def add_alias(self, route: str, alias: str) -> bool:
        """Save a manual route choice as a new alias for that route."""
        alias = alias.strip().lower()
        if not alias:
            return False
        row = self.conn.execute(
            "SELECT id FROM destinations WHERE name = ? COLLATE NOCASE", (route.strip(),)
        ).fetchone()
        if not row:
            return False
        dest_id = int(row["id"])
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO destination_aliases (destination_id, alias) "
                "VALUES (?, ?)",
                (dest_id, alias),
            )
            existing = self._aliases_for(dest_id)
            self.conn.execute(
                "UPDATE norms SET aliases = ? WHERE route = ? COLLATE NOCASE",
                (", ".join(existing), route),
            )
        return True

    # -- settings ----------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )

    def delete_setting(self, key: str) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))

    def get_float_setting(self, key: str, default: float) -> float:
        try:
            return float(self.get_setting(key, str(default)))
        except (TypeError, ValueError):
            return default

    def get_int_setting(self, key: str, default: int) -> int:
        try:
            return int(float(self.get_setting(key, str(default))))
        except (TypeError, ValueError):
            return default

    def get_tolerance(self) -> float:
        return self.get_float_setting("tolerance", 5.0)

    def get_watch_margin(self) -> float:
        return self.get_float_setting("watch_margin_pct", 3.0)

    def get_trend_window(self) -> int:
        return self.get_int_setting("trend_window_days", 14)

    def get_min_trend_days(self) -> int:
        return self.get_int_setting("min_trend_days", 3)

    # -- AI cache ----------------------------------------------------------
    @staticmethod
    def _cache_key(line: str) -> str:
        return CACHE_KEY_RE.sub(" ", line.strip().lower())

    def get_cached_route(self, line: str) -> str | None:
        row = self.conn.execute(
            "SELECT route FROM ai_cache WHERE line_text = ?",
            (self._cache_key(line),),
        ).fetchone()
        return row["route"] if row else None

    def save_cached_route(self, line: str, route: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO ai_cache (line_text, route, created_at) "
                "VALUES (?, ?, ?) ON CONFLICT(line_text) DO UPDATE SET route = excluded.route",
                (self._cache_key(line), route, _now()),
            )

    def delete_cached_route(self, line: str) -> None:
        with self.conn:
            self.conn.execute(
                "DELETE FROM ai_cache WHERE line_text = ?", (self._cache_key(line),)
            )

    # -- history -----------------------------------------------------------
    def save_day(self, analysis: Analysis) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO history (day, raw_text, analysis_json, saved_at) "
                "VALUES (?, ?, ?, ?)",
                (
                    analysis.day,
                    analysis.raw_text,
                    json.dumps(analysis.to_dict()),
                    _now(),
                ),
            )
            return int(cur.lastrowid)

    def update_day(self, history_id: int, analysis: Analysis) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE history SET raw_text = ?, analysis_json = ?, reanalyzed_at = ? "
                "WHERE id = ?",
                (analysis.raw_text, json.dumps(analysis.to_dict()), _now(), history_id),
            )

    def delete_day(self, history_id: int) -> None:
        with self.conn:
            self.conn.execute("DELETE FROM history WHERE id = ?", (history_id,))

    def get_history_entry(self, history_id: int) -> dict | None:
        row = self.conn.execute(
            "SELECT * FROM history WHERE id = ?", (history_id,)
        ).fetchone()
        if not row:
            return None
        return self._history_row(row)

    def _history_row(self, row: sqlite3.Row) -> dict:
        try:
            data = json.loads(row["analysis_json"])
        except (ValueError, TypeError):
            data = {}
        results = data.get("results", [])
        keys = set(row.keys())
        return {
            "id": row["id"],
            "day": row["day"],
            "saved_at": row["saved_at"],
            "reanalyzed_at": row["reanalyzed_at"] if "reanalyzed_at" in keys else "",
            "drivers": len(results),
            "actual": sum(float(x.get("actual", 0)) for x in results),
            "data": data,
        }

    def get_history(self) -> list[dict]:
        columns = "id, day, raw_text, analysis_json, saved_at"
        if self._column_exists("history", "reanalyzed_at"):
            columns += ", reanalyzed_at"
        rows = self.conn.execute(
            f"SELECT {columns} FROM history ORDER BY day DESC, id DESC"
        ).fetchall()
        return [self._history_row(r) for r in rows]
