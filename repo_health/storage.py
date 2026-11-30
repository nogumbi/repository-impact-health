"""SQLite storage: harvested records, cached API responses and reuse evidence.

Caching every external response means harvesting and reuse searching run
once. Re-running a search replays cached answers, so an interrupted or
quota-limited run resumes where it stopped.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import Evidence, Record

SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    handle TEXT PRIMARY KEY,
    data   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS query_cache (
    source     TEXT NOT NULL,
    query      TEXT NOT NULL,
    response   TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, query)
);
CREATE TABLE IF NOT EXISTS evidence (
    handle     TEXT NOT NULL,
    source     TEXT NOT NULL,
    work_id    TEXT NOT NULL,
    matched_on TEXT NOT NULL,
    data       TEXT NOT NULL,
    PRIMARY KEY (handle, source, work_id, matched_on)
);
CREATE TABLE IF NOT EXISTS search_status (
    source TEXT NOT NULL,
    pass   TEXT NOT NULL,
    handle TEXT NOT NULL,
    PRIMARY KEY (source, pass, handle)
);
"""


def now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class Storage:
    def __init__(self, path: Path | str) -> None:
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    # Records ---------------------------------------------------------------

    def replace_records(self, records: Iterable[Record], source: str) -> int:
        rows = [(r.handle, r.model_dump_json()) for r in records]
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM records")
            self._conn.executemany("INSERT INTO records VALUES (?, ?)", rows)
        self.set_meta("records_source", source)
        self.set_meta("harvested_at", now())
        return len(rows)

    def records(self) -> list[Record]:
        with self._lock:
            rows = self._conn.execute("SELECT data FROM records ORDER BY handle").fetchall()
        return [Record.model_validate_json(data) for (data,) in rows]

    # Meta ------------------------------------------------------------------

    def set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def meta(self) -> dict[str, str]:
        with self._lock:
            return dict(self._conn.execute("SELECT key, value FROM meta").fetchall())

    # Query cache -----------------------------------------------------------

    def cached_response(self, source: str, query: str) -> Any | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT response FROM query_cache WHERE source = ? AND query = ?", (source, query)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def cache_response(self, source: str, query: str, response: Any) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO query_cache VALUES (?, ?, ?, ?)",
                (source, query, json.dumps(response), now()),
            )

    # Evidence and progress -------------------------------------------------

    def add_evidence(self, items: Iterable[Evidence]) -> None:
        rows = [(e.handle, e.source, e.work_id, e.matched_on, e.model_dump_json()) for e in items]
        with self._lock, self._conn:
            self._conn.executemany("INSERT OR REPLACE INTO evidence VALUES (?, ?, ?, ?, ?)", rows)

    def evidence(self, handle: str | None = None) -> list[Evidence]:
        sql, args = "SELECT data FROM evidence", ()
        if handle is not None:
            sql, args = sql + " WHERE handle = ?", (handle,)
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [Evidence.model_validate_json(data) for (data,) in rows]

    def clear_evidence(self, sources: Iterable[str]) -> None:
        names = [(s,) for s in sources]
        with self._lock, self._conn:
            self._conn.executemany("DELETE FROM evidence WHERE source = ?", names)
            self._conn.executemany("DELETE FROM search_status WHERE source = ?", names)

    def mark_searched(self, source: str, pass_name: str, handles: Iterable[str]) -> None:
        with self._lock, self._conn:
            self._conn.executemany(
                "INSERT OR IGNORE INTO search_status VALUES (?, ?, ?)",
                [(source, pass_name, h) for h in handles],
            )

    def searched(self) -> dict[tuple[str, str], set[str]]:
        with self._lock:
            rows = self._conn.execute("SELECT source, pass, handle FROM search_status").fetchall()
        result: dict[tuple[str, str], set[str]] = {}
        for source, pass_name, handle in rows:
            result.setdefault((source, pass_name), set()).add(handle)
        return result

    def close(self) -> None:
        self._conn.close()
