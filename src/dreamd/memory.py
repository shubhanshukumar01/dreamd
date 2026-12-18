"""The main entry point: one object per user's memory."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .config import Config, safe_user_id
from .episodes import Episode
from .memoryfs import (
    INDEX,
    PREFERENCES,
    MemoryEntry,
    MemoryFile,
    MemoryFS,
    clean_entry_text,
    normalize_path,
)
from .redact import redact
from .storage import SessionStats, Storage, open_storage
from .text import squash, truncate

if TYPE_CHECKING:  # pragma: no cover
    from .dream.engine import DreamReport
    from .llm import LLM


@dataclass
class WeekStats:
    week: str            # ISO week label, e.g. "2026-W51"
    sessions: int
    prompts: int
    tool_calls: int
    errors: int
    tokens: int

    @property
    def tools_per_prompt(self) -> float:
        return self.tool_calls / self.prompts if self.prompts else 0.0

    @property
    def tokens_per_prompt(self) -> float:
        return self.tokens / self.prompts if self.prompts else 0.0


class Memory:
    """Episodic + derived memory for one user.

    >>> memory = Memory()                      # ~/.dreamd, user "default"
    >>> memory = Memory(user_id="alice")       # one memory per end user
    >>> memory = Memory(home="./.memory")      # keep it next to your project

    Recording is cheap and synchronous. Dreaming calls an LLM and is meant to
    run in the background: nightly (``dreamd schedule``), from a cron job, or
    by calling :meth:`dream` yourself.
    """

    def __init__(
        self,
        user_id: str | None = None,
        *,
        home: str | Path | None = None,
        config: Config | None = None,
        storage: Storage | None = None,
        llm: LLM | str | Any | None = None,
    ) -> None:
        self.config = config or Config.load(home)
        if home and config:
            self.config.home = Path(home)
        self.user_id = safe_user_id(user_id or self.config.user_id)
        self.storage = storage or open_storage(self.config)
        self.fs = MemoryFS(self.config.memory_dir(self.user_id))
        self._llm = llm

    # ------------------------------------------------------------------ paths
    @property
    def home(self) -> Path:
        return self.config.home

    @property
    def user_root(self) -> Path:
        return self.config.user_root(self.user_id)

    @property
    def memory_dir(self) -> Path:
        return self.fs.root

    @property
    def journal_dir(self) -> Path:
        return self.config.journal_dir(self.user_id)

    # ------------------------------------------------------------------ capture
    def record(
        self,
        content: str,
        kind: str = "note",
        *,
        session_id: str | None = None,
        source: str = "api",
        project: str | None = None,
        max_chars: int | None = None,
        **metadata: Any,
    ) -> int:
        """Append one episode to the log. Returns its id.

        Content is redacted (API keys, tokens, passwords) and truncated to
        ``capture.max_chars`` unless you pass ``max_chars``.
        """
        text = str(content or "").strip()
        if not text:
            return 0
        if self.config.get("capture.redact", True):
            text = redact(text)
        limit = max_chars if max_chars is not None else int(self.config.get("capture.max_chars", 2000))
        text = truncate(text, limit)
        episode = Episode(
            content=text,
            kind=kind,
            user_id=self.user_id,
            session_id=session_id,
            source=source,
            project=project,
            metadata=metadata,
        )
        episode_id = self.storage.add_episode(episode)
        if session_id:
            self.storage.bump_session(
                session_id, self.user_id, source=source, project=project,
                prompts=1 if kind == "prompt" else 0,
                tool_calls=1 if kind in ("tool", "error") else 0,
                errors=1 if kind == "error" else 0,
            )
        return episode_id

    def track_usage(
        self,
        session_id: str,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        source: str = "api",
        project: str | None = None,
        ended: float | None = None,
    ) -> None:
        """Store running token totals for a session (feeds ``dreamd stats``)."""
        self.storage.bump_session(
            session_id, self.user_id, source=source, project=project,
            input_tokens=input_tokens, output_tokens=output_tokens, ended=ended,
        )

    def remember(self, fact: str, topic: str | None = None, *, source: str = "api") -> MemoryEntry:
        """Store a durable fact right away, without waiting for a dream.

        ``topic`` is a memory file such as ``"preferences"``,
        ``"projects/payments-api"`` or ``"knowledge/docker"``. Defaults to
        ``knowledge/general.md``.
        """
        from .dream.ops import DreamOp, OpApplier

        text = clean_entry_text(redact(fact) if self.config.get("capture.redact", True) else fact)
        if not text:
            raise ValueError("nothing to remember")
        episode_id = self.record(text, kind="note", source=source, explicit=True)
        path = normalize_path(topic or "knowledge/general") or "knowledge/general.md"
        self.fs.ensure()
        applier = OpApplier(self.fs)
        result = applier.apply(DreamOp(op="add", file=path, text=text, sources=[episode_id] if episode_id else []))
        if not result.ok:
            existing = next((e for e in self.fs.entries() if e.text.lower() == text.lower()), None)
            if existing:
                return existing
            raise ValueError(result.message)
        applier.flush()
        self.fs.write_index()
        found = self.fs.find_entry(result.op.id or "")
        assert found is not None
        return found[1]

    def forget(self, entry_id: str) -> MemoryEntry | None:
        """Delete one derived memory by id. Returns what was removed."""
        from .dream.ops import DreamOp, OpApplier

        applier = OpApplier(self.fs)
        found = applier._locate(entry_id.strip().removeprefix("m:"))
        if not found:
            return None
        applier.apply(DreamOp(op="delete", id=found[1].id, reason="forgotten on request"))
        applier.flush()
        self.fs.write_index()
        return found[1]

    def purge_episodes(self, episode_ids: list[int]) -> int:
        """Permanently delete episodes from the log (for privacy)."""
        return self.storage.delete_episodes(self.user_id, episode_ids)

    # ------------------------------------------------------------------ recall
    def recall(self, query: str, limit: int | None = None, *, project: str | None = None) -> list[Episode]:
        """Search past episodes (what happened before)."""
        limit = limit or int(self.config.get("recall.episodes", 5))
        return self.storage.search_episodes(self.user_id, query, limit, project=project)

    def search(self, query: str, limit: int | None = None) -> list[MemoryEntry]:
        """Search derived memories (what was learned)."""
        limit = limit or int(self.config.get("recall.entries", 8))
        return self.fs.search(query, limit)

    def profile(self) -> str:
        """The MEMORY.md index: what an agent should read at the start of a task."""
        self.fs.ensure()
        return self.fs.read(INDEX)

    def read(self, path: str = INDEX) -> str:
        return self.fs.read(path)

    def files(self) -> list[MemoryFile]:
        return self.fs.load_all()

    def project_file(self, project: str | None) -> MemoryFile | None:
        if not project:
            return None
        path = normalize_path(f"projects/{project}")
        return self.fs.load(path) if path else None

    def context(
        self,
        query: str | None = None,
        *,
        project: str | None = None,
        max_chars: int | None = None,
        include_profile: bool = True,
    ) -> str:
        """Everything an agent should know before working on ``query``.

        Returns markdown made of: the MEMORY.md index, the current project's
        memory file, derived memories relevant to the query, and related past
        episodes. Fits in ``max_chars`` (``recall.max_chars``, default 6000).
        """
        budget = max_chars or int(self.config.get("recall.max_chars", 6000))
        sections: list[str] = []
        if include_profile:
            sections.append(self.profile().strip())
        project_file = self.project_file(project)
        shown: set[str] = set()
        if project_file and project_file.entries:
            lines = [f"## Current project: {project_file.title}", ""]
            for entry in project_file.entries:
                lines.append(f"- {entry.text}")
                shown.add(entry.id)
            sections.append("\n".join(lines))
        if query and query.strip():
            entries = [e for e in self.search(query) if e.id not in shown and e.file != PREFERENCES]
            if entries:
                lines = ["## Relevant memories", ""]
                lines += [f"- {e.text} ({e.file})" for e in entries]
                sections.append("\n".join(lines))
            episodes = self.recall(query, project=None)
            if episodes:
                lines = ["## Related past activity", ""]
                lines += [f"- {ep.when} [{ep.kind}] {squash(truncate(ep.content, 280))}" for ep in episodes]
                sections.append("\n".join(lines))
        text = "\n\n".join(s for s in sections if s)
        return truncate(text, budget)

    # ------------------------------------------------------------------ dreaming
    def get_llm(self, model: str | LLM | Any | None = None) -> LLM:
        from .llm import get_llm, llm_from_config

        chosen = model if model is not None else self._llm
        if chosen is None:
            return llm_from_config(self.config)
        if isinstance(chosen, str):
            return llm_from_config(self.config, chosen)
        return get_llm(chosen)

    def dream(
        self,
        model: str | LLM | Any | None = None,
        *,
        dry_run: bool = False,
        deep: bool = False,
        max_episodes: int | None = None,
        progress: Any = None,
    ) -> DreamReport:
        """Consolidate new episodes into derived memory.

        ``model`` is a ``"provider:model"`` string, an :class:`dreamd.llm.LLM`,
        a LangChain chat model or a function; default comes from config.
        ``dry_run=True`` shows what would change without writing anything.
        ``deep=True`` also runs a consolidation pass over existing memory.
        """
        from .dream.engine import Dreamer

        dreamer = Dreamer(
            self,
            self.get_llm(model),
            batch_chars=int(self.config.get("dream.batch_chars", 24000)),
            max_episodes=int(self.config.get("dream.max_episodes", 2000)),
            git=bool(self.config.get("dream.git", True)),
        )
        return dreamer.run(
            dry_run=dry_run,
            deep=deep,
            max_episodes=max_episodes,
            min_new=int(self.config.get("dream.min_new_episodes", 1)),
            progress=progress,
        )

    def pending(self) -> int:
        """Episodes recorded since the last dream."""
        from .dream.engine import WATERMARK_KEY

        watermark = int(self.storage.get_state(self.user_id, WATERMARK_KEY, "0") or 0)
        return self.storage.count_episodes(self.user_id, watermark)

    def journal(self, limit: int = 5) -> list[Path]:
        if not self.journal_dir.exists():
            return []
        return sorted(self.journal_dir.glob("*.md"), reverse=True)[:limit]

    # ------------------------------------------------------------------ stats
    def sessions(self, since: float = 0) -> list[SessionStats]:
        return self.storage.sessions(self.user_id, since)

    def weekly_stats(self, weeks: int = 8) -> list[WeekStats]:
        """Prompts, tool calls and tokens per ISO week: the learning curve."""
        import time
        from datetime import datetime

        since = time.time() - weeks * 7 * 86400
        buckets: dict[str, WeekStats] = {}
        for s in self.sessions(since):
            year, week, _ = datetime.fromtimestamp(s.started).isocalendar()
            label = f"{year}-W{week:02d}"
            b = buckets.setdefault(label, WeekStats(label, 0, 0, 0, 0, 0))
            b.sessions += 1
            b.prompts += s.prompts
            b.tool_calls += s.tool_calls
            b.errors += s.errors
            b.tokens += s.input_tokens + s.output_tokens
        return [buckets[k] for k in sorted(buckets)]

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self.storage.close()

    def __enter__(self) -> Memory:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"<dreamd.Memory user={self.user_id!r} home={str(self.home)!r}>"
