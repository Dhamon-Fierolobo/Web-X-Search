"""Local SQLite storage for Web-X Search results (see docs/SDD.md §8).

Stores normalized results with provenance metadata — never secrets.
Single file at data/webx.db, gitignored. No external services.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "webx.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_hash TEXT UNIQUE NOT NULL,
    query TEXT NOT NULL,
    engine TEXT NOT NULL,
    include_x INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_hash TEXT NOT NULL REFERENCES queries(query_hash) ON DELETE CASCADE,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    snippet TEXT NOT NULL DEFAULT '',
    score REAL,
    source_type TEXT NOT NULL DEFAULT 'web',  -- 'web' | 'x'
    engine TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS monitoring (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_hash TEXT NOT NULL REFERENCES queries(query_hash) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'active',   -- active | paused
    interval_hours REAL NOT NULL DEFAULT 24.0,
    created_at TEXT NOT NULL,
    last_run_at TEXT,
    next_run_at TEXT,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS monitoring_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    monitoring_id INTEGER NOT NULL REFERENCES monitoring(id) ON DELETE CASCADE,
    ran_at TEXT NOT NULL,
    query TEXT NOT NULL,
    web_results INTEGER NOT NULL DEFAULT 0,
    distinct_domains INTEGER NOT NULL DEFAULT 0,
    avg_diversity REAL,
    note TEXT NOT NULL DEFAULT '',
    new_urls TEXT NOT NULL DEFAULT '[]',     -- JSON list of URLs not seen in the previous run
    removed_urls TEXT NOT NULL DEFAULT '[]', -- JSON list of URLs gone since the previous run
    urls TEXT NOT NULL DEFAULT '[]'          -- JSON snapshot of current web result URLs (capped)
);
CREATE INDEX IF NOT EXISTS idx_results_query_hash ON results(query_hash);
CREATE INDEX IF NOT EXISTS idx_monitoring_runs_id ON monitoring_runs(monitoring_id);
"""


def hash_query(query: str, engine: str, include_x: bool = False) -> str:
    return hashlib.sha256(f"{engine}|{include_x}|{query.strip().lower()}".encode()).hexdigest()[:16]


class Storage:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or DEFAULT_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add Phase 3 columns to a pre-existing monitoring table (idempotent)."""
        cols = {r[1] for r in conn.execute("PRAGMA table_info(monitoring)").fetchall()}
        if "interval_hours" not in cols:
            conn.execute("ALTER TABLE monitoring ADD COLUMN interval_hours REAL NOT NULL DEFAULT 24.0")
        if "last_run_at" not in cols:
            conn.execute("ALTER TABLE monitoring ADD COLUMN last_run_at TEXT")
        if "next_run_at" not in cols:
            conn.execute("ALTER TABLE monitoring ADD COLUMN next_run_at TEXT")
        # 'pending' rows from the pre-Phase-3 seam become active checks now that
        # execution is real; they were never run, so leave last/next unset (due immediately).
        conn.execute("UPDATE monitoring SET status='active' WHERE status='pending'")

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    # -- queries / results ---------------------------------------------------
    def get_cached(self, query_hash: str, ttl_hours: float = 6.0) -> Optional[dict]:
        """Return cached {query, engine, fetched_at, results} if fresh, else None."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT query, engine, include_x, created_at, fetched_at FROM queries WHERE query_hash=?",
                (query_hash,),
            ).fetchone()
            if not row:
                return None
            _, _, _, created_at, fetched_at = row
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(fetched_at)
            except ValueError:
                return None
            if age > timedelta(hours=ttl_hours):
                return None
            rows = conn.execute(
                "SELECT title, url, snippet, score, source_type, engine, fetched_at, meta FROM results WHERE query_hash=? ORDER BY id",
                (query_hash,),
            ).fetchall()
        return {
            "query": row[0],
            "engine": row[1],
            "include_x": bool(row[2]),
            "fetched_at": fetched_at,
            "results": [
                {"title": r[0], "url": r[1], "snippet": r[2], "score": r[3],
                 "source_type": r[4], "engine": r[5], "fetched_at": r[6], **json.loads(r[7] or '{}')}
                for r in rows
            ],
        }

    def save(self, query: str, engine: str, include_x: bool, results: list[dict]) -> dict:
        """Persist a search run. Returns the stored record (with query_hash)."""
        qhash = hash_query(query, engine, include_x)
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO queries (query_hash, query, engine, include_x, created_at, fetched_at) VALUES (?, ?, ?, ?, COALESCE((SELECT created_at FROM queries WHERE query_hash=?), ?), ?)",
                (qhash, query, engine, 1 if include_x else 0, qhash, now, now),
            )
            conn.execute("DELETE FROM results WHERE query_hash=?", (qhash,))
            for r in results:
                meta = {k: r[k] for k in ("corroborations", "engines", "single_source", "tier", "diversity_score") if k in r}
                conn.execute(
                    "INSERT INTO results (query_hash, title, url, snippet, score, source_type, engine, fetched_at, meta) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (qhash, r.get("title", ""), r.get("url", ""), r.get("snippet", ""),
                     r.get("score"), r.get("source_type", "web"), engine, now, json.dumps(meta)),
                )
        return {"query_hash": qhash, "query": query, "engine": engine,
                "include_x": include_x, "fetched_at": now}

    # -- history / retrieval ───────────────────────────────────────────────
    def list_queries(self, limit: int = 20) -> list[dict]:
        """Recent stored searches (newest first) with result counts."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT q.query_hash, q.query, q.engine, q.include_x, q.created_at, q.fetched_at, COUNT(r.id) AS n FROM queries q LEFT JOIN results r ON r.query_hash=q.query_hash GROUP BY q.query_hash ORDER BY q.id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"query_hash": r[0], "query": r[1], "engine": r[2], "include_x": bool(r[3]),
                 "created_at": r[4], "fetched_at": r[5], "result_count": r[6]} for r in rows]

    def get_results_for(self, query: str) -> Optional[dict]:
        """Latest stored search whose query text contains `query` (case-insensitive)."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT query_hash, query, engine, include_x, fetched_at FROM queries WHERE lower(query) LIKE ? ORDER BY id DESC LIMIT 1",
                (f"%{query.strip().lower()}%",),
            ).fetchone()
            if not row:
                return None
            qhash = row[0]
            rows = conn.execute(
                "SELECT title, url, snippet, score, source_type, engine, fetched_at, meta FROM results WHERE query_hash=? ORDER BY id",
                (qhash,),
            ).fetchall()
        return {
            "query": row[1], "engine": row[2], "include_x": bool(row[3]), "fetched_at": row[4],
            "results": [{"title": r[0], "url": r[1], "snippet": r[2], "score": r[3],
                         "source_type": r[4], "engine": r[5], "fetched_at": r[6], **json.loads(r[7] or '{}')}
                        for r in rows],
        }

    # -- monitoring (Phase 3) -----------------------------------------------
    def add_monitoring(self, query: str, engine: str, note: str = "",
                       interval_hours: float = 24.0, status: str = "active") -> dict:
        qhash = hash_query(query, engine, False)
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as conn:
            exists = conn.execute("SELECT 1 FROM queries WHERE query_hash=?", (qhash,)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO queries (query_hash, query, engine, include_x, created_at, fetched_at) VALUES (?, ?, ?, 0, ?, ?)",
                    (qhash, query, engine, now, now),
                )
            cur = conn.execute(
                "INSERT INTO monitoring (query_hash, status, interval_hours, created_at, next_run_at, note) VALUES (?, ?, ?, ?, ?, ?)",
                (qhash, status, float(interval_hours), now, now, note),  # due immediately on first run
            )
            mid = cur.lastrowid
        return {"id": mid, "query": query, "query_hash": qhash, "status": status,
                "interval_hours": float(interval_hours), "next_run_at": now}

    def list_monitoring(self) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT m.id, q.query, q.engine, m.status, m.interval_hours, m.created_at, m.last_run_at, m.next_run_at, m.note FROM monitoring m JOIN queries q ON q.query_hash=m.query_hash ORDER BY m.id DESC"
            ).fetchall()
        return [{"id": r[0], "query": r[1], "engine": r[2], "status": r[3],
                 "interval_hours": r[4], "created_at": r[5], "last_run_at": r[6],
                 "next_run_at": r[7], "note": r[8]} for r in rows]

    def get_monitoring(self, monitoring_id: int) -> Optional[dict]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT m.id, q.query, q.engine, m.status, m.interval_hours, m.created_at, m.last_run_at, m.next_run_at, m.note FROM monitoring m JOIN queries q ON q.query_hash=m.query_hash WHERE m.id=?",
                (monitoring_id,),
            ).fetchone()
        if not row:
            return None
        return {"id": row[0], "query": row[1], "engine": row[2], "status": row[3],
                "interval_hours": row[4], "created_at": row[5], "last_run_at": row[6],
                "next_run_at": row[7], "note": row[8]}

    def get_due(self, now: Optional[datetime] = None) -> list[dict]:
        """Active monitoring records whose next_run_at is at/before `now`."""
        now = (now or datetime.now(timezone.utc)).isoformat()
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT m.id, q.query, q.engine, m.status, m.interval_hours, m.created_at, m.last_run_at, m.next_run_at, m.note FROM monitoring m JOIN queries q ON q.query_hash=m.query_hash WHERE m.status='active' AND (m.next_run_at IS NULL OR m.next_run_at <= ?) ORDER BY m.id",
                (now,),
            ).fetchall()
        return [{"id": r[0], "query": r[1], "engine": r[2], "status": r[3],
                 "interval_hours": r[4], "created_at": r[5], "last_run_at": r[6],
                 "next_run_at": r[7], "note": r[8]} for r in rows]

    def set_monitoring_status(self, monitoring_id: int, status: str, due_now: bool = False) -> bool:
        if status not in ("active", "paused"):
            raise ValueError(f"invalid monitoring status: {status}")
        with self._conn() as conn:
            if due_now and status == "active":
                cur = conn.execute("UPDATE monitoring SET status=?, next_run_at=? WHERE id=?",
                                   (status, datetime.now(timezone.utc).isoformat(), monitoring_id))
            else:
                cur = conn.execute("UPDATE monitoring SET status=? WHERE id=?", (status, monitoring_id))
            return cur.rowcount > 0

    def record_run(self, monitoring_id: int, ran_at: str, query: str, web_results: int,
                   distinct_domains: int, avg_diversity: Optional[float], note: str,
                   new_urls: list[str], removed_urls: list[str], urls: list[str]) -> dict:
        """Persist one monitoring run and advance last/next_run_at on the record."""
        with self._conn() as conn:
            row = conn.execute("SELECT interval_hours FROM monitoring WHERE id=?", (monitoring_id,)).fetchone()
            if not row:
                raise ValueError(f"unknown monitoring id {monitoring_id}")
            interval = float(row[0] or 24.0)
            cur = conn.execute(
                "INSERT INTO monitoring_runs (monitoring_id, ran_at, query, web_results, distinct_domains, avg_diversity, note, new_urls, removed_urls, urls) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (monitoring_id, ran_at, query, web_results, distinct_domains, avg_diversity, note,
                 json.dumps(new_urls), json.dumps(removed_urls), json.dumps(urls[:20])),
            )
            next_run = (datetime.fromisoformat(ran_at) + timedelta(hours=interval)).isoformat()
            conn.execute("UPDATE monitoring SET last_run_at=?, next_run_at=? WHERE id=?",
                        (ran_at, next_run, monitoring_id))
        return {"id": cur.lastrowid, "monitoring_id": monitoring_id, "ran_at": ran_at,
                "next_run_at": next_run}

    def list_runs(self, monitoring_id: int, limit: int = 10) -> list[dict]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT id, ran_at, query, web_results, distinct_domains, avg_diversity, note, new_urls, removed_urls FROM monitoring_runs WHERE monitoring_id=? ORDER BY id DESC LIMIT ?",
                (monitoring_id, limit),
            ).fetchall()
        return [{"id": r[0], "ran_at": r[1], "query": r[2], "web_results": r[3],
                 "distinct_domains": r[4], "avg_diversity": r[5], "note": r[6],
                 "new_urls": json.loads(r[7] or '[]'), "removed_urls": json.loads(r[8] or '[]')} for r in rows]

    def latest_run_urls(self, monitoring_id: int) -> list[str]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT urls FROM monitoring_runs WHERE monitoring_id=? ORDER BY id DESC LIMIT 1",
                (monitoring_id,),
            ).fetchone()
        return json.loads(row[0] or '[]') if row else []
