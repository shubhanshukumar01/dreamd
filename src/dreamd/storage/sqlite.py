"""SQLite storage with FTS5 full-text search (falls back to LIKE if FTS5 is missing)."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from ..episodes import Episode
from ..text import tokenize
from .base import DreamRecord, SessionStats, Storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    user_id     TEXT    NOT NULL,
    session_id  TEXT,
    source      TEXT    NOT NULL DEFAULT 'api',
    kind        TEXT    NOT NULL DEFAULT 'note',
    project     TEXT,
    content     TEXT    NOT NULL,
    metadata    TEXT    NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_episodes_user ON episodes(user_id, id);

CREATE TABLE IF NOT EXISTS sessions (
    session_id    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'api',
    project       TEXT,
    started       REAL NOT NULL,
    ended         REAL,
    prompts       INTEGER NOT NULL DEFAULT 0,
    tool_calls    INTEGER NOT NULL DEFAULT 0,
    errors        INTEGER NOT NULL DEFAULT 0,
    input_tokens  INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, started);

CREATE TABLE IF NOT EXISTS dreams (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       TEXT NOT NULL,
    ts            REAL NOT NULL,
    model         TEXT NOT NULL,
    episodes      INTEGER NOT NULL,
    first_episode INTEGER,
    last_episode  INTEGER,
    ops           TEXT NOT NULL,
    summary       TEXT NOT NULL,
    dry_run       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS state (
    user_id TEXT NOT NULL,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
"""

FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    content, project, content='episodes', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS episodes_ai AFTER INSERT ON episodes BEGIN
    INSERT INTO episodes_fts(rowid, content, project) VALUES (new.id, new.content, coalesce(new.project, ''));
END;
CREATE TRIGGER IF NOT EXISTS episodes_ad AFTER DELETE ON episodes BEGIN
    INSERT INTO episodes_fts(episodes_fts, rowid, content, project)
    VALUES ('delete', old.id, old.content, coalesce(old.project, ''));
END;
"""


class SQLiteStorage(Storage):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), timeout=10, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA busy_timeout = 10000")
            try:
                self._conn.execute("PRAGMA journal_mode = WAL")
            except sqlite3.OperationalError:  # pragma: no cover - read-only FS etc.
                pass
            self._conn.executescript(SCHEMA)
            self.has_fts = self._init_fts()
            self._conn.commit()

    def _init_fts(self) -> bool:
        try:
            self._conn.executescript(FTS_SCHEMA)
            return True
        except sqlite3.OperationalError:
            return False

    # ------------------------------------------------------------------ helpers
    def _execute(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._conn.execute(sql, params))

    @staticmethod
    def _row_to_episode(row: sqlite3.Row) -> Episode:
        try:
            metadata = json.loads(row["metadata"] or "{}")
        except json.JSONDecodeError:
            metadata = {}
        return Episode(
            id=row["id"],
            ts=row["ts"],
            user_id=row["user_id"],
            session_id=row["session_id"],
            source=row["source"],
            kind=row["kind"],
            project=row["project"],
            content=row["content"],
            metadata=metadata,
        )

    # ------------------------------------------------------------------ episodes
    def add_episode(self, episode: Episode) -> int:
        cur = self._execute(
            "INSERT INTO episodes (ts, user_id, session_id, source, kind, project, content, metadata)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                episode.ts,
                episode.user_id,
                episode.session_id,
                episode.source,
                episode.kind,
                episode.project,
                episode.content,
                json.dumps(episode.metadata, ensure_ascii=False, default=str),
            ),
        )
        episode.id = int(cur.lastrowid or 0)
        return episode.id

    def get_episode(self, episode_id: int) -> Episode | None:
        rows = self._query("SELECT * FROM episodes WHERE id = ?", (episode_id,))
        return self._row_to_episode(rows[0]) if rows else None

    def episodes_after(self, user_id: str, after_id: int, limit: int) -> list[Episode]:
        rows = self._query(
            "SELECT * FROM episodes WHERE user_id = ? AND id > ? ORDER BY id LIMIT ?",
            (user_id, after_id, limit),
        )
        return [self._row_to_episode(r) for r in rows]

    def recent_episodes(self, user_id: str, limit: int) -> list[Episode]:
        rows = self._query(
            "SELECT * FROM episodes WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit)
        )
        return [self._row_to_episode(r) for r in reversed(rows)]

    def search_episodes(
        self, user_id: str, query: str, limit: int, project: str | None = None
    ) -> list[Episode]:
        terms = list(dict.fromkeys(tokenize(query)))[:12]
        if not terms:
            return []
        project_sql = " AND e.project = ?" if project else ""
        if self.has_fts:
            match = " OR ".join('"' + t.replace('"', "") + '"' for t in terms)
            params: tuple[Any, ...] = (match, user_id) + ((project,) if project else ()) + (limit,)
            try:
                rows = self._query(
                    "SELECT e.* FROM episodes_fts f JOIN episodes e ON e.id = f.rowid"
                    " WHERE episodes_fts MATCH ? AND e.user_id = ?" + project_sql +
                    " ORDER BY bm25(episodes_fts), e.id DESC LIMIT ?",
                    params,
                )
                return [self._row_to_episode(r) for r in rows]
            except sqlite3.OperationalError:
                pass  # fall through to LIKE
        clauses = " OR ".join("lower(e.content) LIKE ?" for _ in terms)
        params = (user_id,) + ((project,) if project else ()) + tuple(f"%{t}%" for t in terms) + (limit,)
        rows = self._query(
            "SELECT e.* FROM episodes e WHERE e.user_id = ?" + project_sql +
            f" AND ({clauses}) ORDER BY e.id DESC LIMIT ?",
            params,
        )
        return [self._row_to_episode(r) for r in rows]

    def count_episodes(self, user_id: str, after_id: int = 0) -> int:
        rows = self._query(
            "SELECT count(*) AS n FROM episodes WHERE user_id = ? AND id > ?", (user_id, after_id)
        )
        return int(rows[0]["n"])

    def delete_episodes(self, user_id: str, episode_ids: list[int]) -> int:
        if not episode_ids:
            return 0
        marks = ",".join("?" for _ in episode_ids)
        cur = self._execute(
            f"DELETE FROM episodes WHERE user_id = ? AND id IN ({marks})",
            (user_id, *episode_ids),
        )
        return cur.rowcount

    # ------------------------------------------------------------------ sessions
    def bump_session(
        self,
        session_id: str,
        user_id: str,
        *,
        source: str = "api",
        project: str | None = None,
        prompts: int = 0,
        tool_calls: int = 0,
        errors: int = 0,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        ended: float | None = None,
    ) -> None:
        import time

        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (session_id, user_id, source, project, started)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(session_id) DO NOTHING",
                (session_id, user_id, source, project, time.time()),
            )
            self._conn.execute(
                "UPDATE sessions SET prompts = prompts + ?, tool_calls = tool_calls + ?,"
                " errors = errors + ?,"
                " input_tokens = coalesce(?, input_tokens), output_tokens = coalesce(?, output_tokens),"
                " ended = coalesce(?, ended), project = coalesce(project, ?)"
                " WHERE session_id = ?",
                (prompts, tool_calls, errors, input_tokens, output_tokens, ended, project, session_id),
            )
            self._conn.commit()

    def sessions(self, user_id: str, since: float = 0) -> list[SessionStats]:
        rows = self._query(
            "SELECT * FROM sessions WHERE user_id = ? AND started >= ? ORDER BY started",
            (user_id, since),
        )
        return [
            SessionStats(
                session_id=r["session_id"],
                user_id=r["user_id"],
                source=r["source"],
                project=r["project"],
                started=r["started"],
                ended=r["ended"],
                prompts=r["prompts"],
                tool_calls=r["tool_calls"],
                errors=r["errors"],
                input_tokens=r["input_tokens"],
                output_tokens=r["output_tokens"],
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ dreams
    def add_dream(self, record: DreamRecord) -> int:
        cur = self._execute(
            "INSERT INTO dreams (user_id, ts, model, episodes, first_episode, last_episode, ops, summary, dry_run)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                record.user_id,
                record.ts,
                record.model,
                record.episodes,
                record.first_episode,
                record.last_episode,
                json.dumps(record.ops, ensure_ascii=False),
                record.summary,
                int(record.dry_run),
            ),
        )
        record.id = int(cur.lastrowid or 0)
        return record.id

    def dreams(self, user_id: str, limit: int = 10) -> list[DreamRecord]:
        rows = self._query(
            "SELECT * FROM dreams WHERE user_id = ? AND dry_run = 0 ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )
        return [
            DreamRecord(
                id=r["id"],
                user_id=r["user_id"],
                ts=r["ts"],
                model=r["model"],
                episodes=r["episodes"],
                first_episode=r["first_episode"],
                last_episode=r["last_episode"],
                ops=json.loads(r["ops"] or "[]"),
                summary=r["summary"],
                dry_run=bool(r["dry_run"]),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ state
    def get_state(self, user_id: str, key: str, default: str | None = None) -> str | None:
        rows = self._query("SELECT value FROM state WHERE user_id = ? AND key = ?", (user_id, key))
        return rows[0]["value"] if rows else default

    def set_state(self, user_id: str, key: str, value: str) -> None:
        self._execute(
            "INSERT INTO state (user_id, key, value) VALUES (?, ?, ?)"
            " ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
            (user_id, key, value),
        )

    def users(self) -> list[str]:
        rows = self._query(
            "SELECT user_id FROM episodes UNION SELECT user_id FROM state ORDER BY 1"
        )
        return [r[0] for r in rows]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
