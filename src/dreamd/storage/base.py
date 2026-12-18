"""The storage interface. SQLite is the default; Postgres is optional."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..episodes import Episode


@dataclass
class SessionStats:
    """Per-session counters used by ``dreamd stats`` to draw the learning curve."""

    session_id: str
    user_id: str
    source: str = "api"
    project: str | None = None
    started: float = field(default_factory=time.time)
    ended: float | None = None
    prompts: int = 0
    tool_calls: int = 0
    errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class DreamRecord:
    user_id: str
    ts: float
    model: str
    episodes: int
    first_episode: int | None
    last_episode: int | None
    ops: list[dict[str, Any]]
    summary: str
    dry_run: bool = False
    id: int | None = None


class Storage(ABC):
    """Append-only episodic log plus a little bookkeeping.

    Implementations must be safe to open from several processes at once:
    hooks run concurrently with the MCP server and with dreaming.
    """

    # -- episodes -------------------------------------------------------------
    @abstractmethod
    def add_episode(self, episode: Episode) -> int: ...

    @abstractmethod
    def get_episode(self, episode_id: int) -> Episode | None: ...

    @abstractmethod
    def episodes_after(self, user_id: str, after_id: int, limit: int) -> list[Episode]: ...

    @abstractmethod
    def recent_episodes(self, user_id: str, limit: int) -> list[Episode]: ...

    @abstractmethod
    def search_episodes(
        self, user_id: str, query: str, limit: int, project: str | None = None
    ) -> list[Episode]: ...

    @abstractmethod
    def count_episodes(self, user_id: str, after_id: int = 0) -> int: ...

    @abstractmethod
    def delete_episodes(self, user_id: str, episode_ids: list[int]) -> int: ...

    # -- sessions -------------------------------------------------------------
    @abstractmethod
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
        """Create the session if needed and add to its counters.

        ``input_tokens`` and ``output_tokens`` *replace* the stored totals when
        given (token counts arrive as running totals), the rest are increments.
        """

    @abstractmethod
    def sessions(self, user_id: str, since: float = 0) -> list[SessionStats]: ...

    # -- dreams ---------------------------------------------------------------
    @abstractmethod
    def add_dream(self, record: DreamRecord) -> int: ...

    @abstractmethod
    def dreams(self, user_id: str, limit: int = 10) -> list[DreamRecord]: ...

    # -- key/value state ------------------------------------------------------
    @abstractmethod
    def get_state(self, user_id: str, key: str, default: str | None = None) -> str | None: ...

    @abstractmethod
    def set_state(self, user_id: str, key: str, value: str) -> None: ...

    @abstractmethod
    def users(self) -> list[str]: ...

    def close(self) -> None:  # noqa: B027 - optional hook for subclasses
        """Release resources. The default does nothing."""

    def __enter__(self) -> Storage:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
