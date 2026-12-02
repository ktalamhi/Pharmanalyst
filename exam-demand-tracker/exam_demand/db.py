"""SQLite storage. Every collection run is kept, so history accumulates."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,          -- trends | autocomplete | analytics
    started_at TEXT NOT NULL,
    meta       TEXT NOT NULL           -- JSON
);
CREATE TABLE IF NOT EXISTS trends_points (
    run_id  INTEGER NOT NULL REFERENCES runs(id),
    grp     TEXT NOT NULL,
    term    TEXT NOT NULL,
    date    TEXT NOT NULL,             -- ISO date of period start
    value   REAL NOT NULL,             -- 0-100, comparable across the group
    partial INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_tp_run ON trends_points(run_id, term);
CREATE TABLE IF NOT EXISTS autocomplete (
    run_id     INTEGER NOT NULL REFERENCES runs(id),
    grp        TEXT NOT NULL,
    exam       TEXT NOT NULL,
    query      TEXT NOT NULL,
    suggestion TEXT NOT NULL,
    rank       INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_ac_run ON autocomplete(run_id, exam);
CREATE TABLE IF NOT EXISTS yt_search_terms (
    run_id     INTEGER NOT NULL REFERENCES runs(id),
    channel    TEXT NOT NULL,
    period     TEXT NOT NULL,          -- current | previous
    start_date TEXT NOT NULL,
    end_date   TEXT NOT NULL,
    video_id   TEXT NOT NULL,          -- '' = channel-wide
    term       TEXT NOT NULL,
    views      INTEGER NOT NULL,
    minutes    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_yt_run ON yt_search_terms(run_id, channel);
"""


def connect(path: str | Path) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def new_run(conn: sqlite3.Connection, kind: str, meta: dict) -> int:
    cur = conn.execute(
        "INSERT INTO runs(kind, started_at, meta) VALUES (?, ?, ?)",
        (kind, datetime.now(timezone.utc).isoformat(timespec="seconds"), json.dumps(meta)),
    )
    return cur.lastrowid


def latest_runs(conn: sqlite3.Connection, kind: str, limit: int = 1, **meta_filter) -> list[sqlite3.Row]:
    """Most recent runs of a kind whose meta matches every key in meta_filter."""
    out = []
    for row in conn.execute("SELECT * FROM runs WHERE kind = ? ORDER BY id DESC", (kind,)):
        meta = json.loads(row["meta"])
        if all(meta.get(k) == v for k, v in meta_filter.items()):
            out.append(row)
            if len(out) >= limit:
                break
    return out
