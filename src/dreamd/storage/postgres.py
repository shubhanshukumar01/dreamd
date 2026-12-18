"""Postgres storage for apps that serve many users from a server.

Install with ``pip install "dreamd[postgres]"`` and set::

    [storage]
    backend = "postgres"
    url = "postgresql://user:pass@host:5432/dbname"

or pass ``storage=PostgresStorage(url)`` to :class:`dreamd.Memory`.
"""

from __future__ import annotations

import json
import time
from typing import Any

from ..episodes import Episode
from ..text import tokenize
from .base import DreamRecord, SessionStats, Storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS dreamd_episodes (
    id          BIGSERIAL PRIMARY KEY,
    ts          DOUBLE PRECISION NOT NULL,
    user_id     TEXT NOT NULL,
    session_id  TEXT,
    source      TEXT NOT NULL DEFAULT 'api',
    kind        TEXT NOT NULL DEFAULT 'note',
    project     TEXT,
    content     TEXT NOT NULL,
    metadata    JSONB NOT NULL DEFAULT '{}'::jsonb,
    tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
);
CREATE INDEX IF NOT EXISTS dreamd_episodes_user ON dreamd_episodes(user_id, id);
CREATE INDEX IF NOT EXISTS dreamd_episodes_tsv ON dreamd_episodes USING GIN (tsv);

CREATE TABLE IF NOT EXISTS dreamd_sessions (
    session_id    TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    source        TEXT NOT NULL DEFAULT 'api',
    project       TEXT,
    started       DOUBLE PRECISION NOT NULL,
    ended         DOUBLE PRECISION,
    prompts       INTEGER NOT NULL DEFAULT 0,
    tool_calls    INTEGER NOT NULL DEFAULT 0,
    errors        INTEGER NOT NULL DEFAULT 0,
    input_tokens  BIGINT NOT NULL DEFAULT 0,
    output_tokens BIGINT NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS dreamd_dreams (
    id            BIGSERIAL PRIMARY KEY,
    user_id       TEXT NOT NULL,
    ts            DOUBLE PRECISION NOT NULL,
    model         TEXT NOT NULL,
    episodes      INTEGER NOT NULL,
    first_episode BIGINT,
    last_episode  BIGINT,
    ops           JSONB NOT NULL,
    summary       TEXT NOT NULL,
    dry_run       BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS dreamd_state (
    user_id TEXT NOT NULL,
    key     TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
"""


class PostgresStorage(Storage):
    def __init__(self, url: str) -> None:
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:  # pragma: no cover - depends on extras
            raise ImportError(
                'Postgres storage needs psycopg. Install it with: pip install "dreamd[postgres]"'
            ) from exc
        self._conn = psycopg.connect(url, autocommit=True, row_factory=dict_row)
        with self._conn.cursor() as cur:
            cur.execute(SCHEMA)

    def _query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall()) if cur.description else []

    @staticmethod
    def _row_to_episode(row: dict[str, Any]) -> Episode:
        metadata = row.get("metadata") or {}
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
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
        rows = self._query(
            "INSERT INTO dreamd_episodes (ts, user_id, session_id, source, kind, project, content, metadata)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb) RETURNING id",
            (
                episode.ts, episode.user_id, episode.session_id, episode.source, episode.kind,
                episode.project, episode.content, json.dumps(episode.metadata, default=str),
            ),
        )
        episode.id = int(rows[0]["id"])
        return episode.id

    def get_episode(self, episode_id: int) -> Episode | None:
        rows = self._query("SELECT * FROM dreamd_episodes WHERE id = %s", (episode_id,))
        return self._row_to_episode(rows[0]) if rows else None

    def episodes_after(self, user_id: str, after_id: int, limit: int) -> list[Episode]:
        rows = self._query(
            "SELECT * FROM dreamd_episodes WHERE user_id = %s AND id > %s ORDER BY id LIMIT %s",
            (user_id, after_id, limit),
        )
        return [self._row_to_episode(r) for r in rows]

    def recent_episodes(self, user_id: str, limit: int) -> list[Episode]:
        rows = self._query(
            "SELECT * FROM dreamd_episodes WHERE user_id = %s ORDER BY id DESC LIMIT %s",
            (user_id, limit),
        )
        return [self._row_to_episode(r) for r in reversed(rows)]

    def search_episodes(
        self, user_id: str, query: str, limit: int, project: str | None = None
    ) -> list[Episode]:
        terms = [t for t in dict.fromkeys(tokenize(query)) if t.isalnum()][:12]
        if not terms:
            return []
        tsquery = " | ".join(terms)
        project_sql = " AND project = %s" if project else ""
        params: tuple[Any, ...] = (tsquery, user_id) + ((project,) if project else ()) + (tsquery, limit)
        rows = self._query(
            "SELECT * FROM dreamd_episodes WHERE tsv @@ to_tsquery('english', %s) AND user_id = %s"
            + project_sql
            + " ORDER BY ts_rank(tsv, to_tsquery('english', %s)) DESC, id DESC LIMIT %s",
            params,
        )
        return [self._row_to_episode(r) for r in rows]

    def count_episodes(self, user_id: str, after_id: int = 0) -> int:
        rows = self._query(
            "SELECT count(*) AS n FROM dreamd_episodes WHERE user_id = %s AND id > %s",
            (user_id, after_id),
        )
        return int(rows[0]["n"])

    def delete_episodes(self, user_id: str, episode_ids: list[int]) -> int:
        if not episode_ids:
            return 0
        with self._conn.cursor() as cur:
            cur.execute(
                "DELETE FROM dreamd_episodes WHERE user_id = %s AND id = ANY(%s)",
                (user_id, list(episode_ids)),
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
        self._query(
            "INSERT INTO dreamd_sessions (session_id, user_id, source, project, started)"
            " VALUES (%s, %s, %s, %s, %s) ON CONFLICT (session_id) DO NOTHING",
            (session_id, user_id, source, project, time.time()),
        )
        self._query(
            "UPDATE dreamd_sessions SET prompts = prompts + %s, tool_calls = tool_calls + %s,"
            " errors = errors + %s,"
            " input_tokens = coalesce(%s, input_tokens), output_tokens = coalesce(%s, output_tokens),"
            " ended = coalesce(%s, ended), project = coalesce(project, %s) WHERE session_id = %s",
            (prompts, tool_calls, errors, input_tokens, output_tokens, ended, project, session_id),
        )

    def sessions(self, user_id: str, since: float = 0) -> list[SessionStats]:
        rows = self._query(
            "SELECT * FROM dreamd_sessions WHERE user_id = %s AND started >= %s ORDER BY started",
            (user_id, since),
        )
        return [SessionStats(**{k: r[k] for k in SessionStats.__dataclass_fields__}) for r in rows]

    # ------------------------------------------------------------------ dreams
    def add_dream(self, record: DreamRecord) -> int:
        rows = self._query(
            "INSERT INTO dreamd_dreams (user_id, ts, model, episodes, first_episode, last_episode, ops, summary, dry_run)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s) RETURNING id",
            (
                record.user_id, record.ts, record.model, record.episodes, record.first_episode,
                record.last_episode, json.dumps(record.ops), record.summary, record.dry_run,
            ),
        )
        record.id = int(rows[0]["id"])
        return record.id

    def dreams(self, user_id: str, limit: int = 10) -> list[DreamRecord]:
        rows = self._query(
            "SELECT * FROM dreamd_dreams WHERE user_id = %s AND NOT dry_run ORDER BY id DESC LIMIT %s",
            (user_id, limit),
        )
        out = []
        for r in rows:
            ops = r["ops"]
            if isinstance(ops, str):
                ops = json.loads(ops)
            out.append(
                DreamRecord(
                    id=r["id"], user_id=r["user_id"], ts=r["ts"], model=r["model"],
                    episodes=r["episodes"], first_episode=r["first_episode"],
                    last_episode=r["last_episode"], ops=ops, summary=r["summary"],
                    dry_run=bool(r["dry_run"]),
                )
            )
        return out

    # ------------------------------------------------------------------ state
    def get_state(self, user_id: str, key: str, default: str | None = None) -> str | None:
        rows = self._query(
            "SELECT value FROM dreamd_state WHERE user_id = %s AND key = %s", (user_id, key)
        )
        return rows[0]["value"] if rows else default

    def set_state(self, user_id: str, key: str, value: str) -> None:
        self._query(
            "INSERT INTO dreamd_state (user_id, key, value) VALUES (%s, %s, %s)"
            " ON CONFLICT (user_id, key) DO UPDATE SET value = excluded.value",
            (user_id, key, value),
        )

    def users(self) -> list[str]:
        rows = self._query(
            "SELECT user_id FROM dreamd_episodes UNION SELECT user_id FROM dreamd_state ORDER BY 1"
        )
        return [r["user_id"] for r in rows]

    def close(self) -> None:
        self._conn.close()
