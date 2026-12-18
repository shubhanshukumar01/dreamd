"""The dreaming loop.

1. Read episodes added since the last dream (the watermark).
2. Send them, in batches, with the current derived memory to an LLM.
3. Validate and apply the operations it proposes (add, update, delete, split, merge).
4. Regenerate MEMORY.md, write a journal entry, commit the memory folder to git.
"""

from __future__ import annotations

import os
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..episodes import Episode
from ..gitutil import commit_all
from ..llm import LLM, LLMError, extract_json
from ..memoryfs import format_timestamp
from ..storage import DreamRecord
from . import prompts
from .ops import AppliedOp, OpApplier, parse_ops

if TYPE_CHECKING:  # pragma: no cover
    from ..memory import Memory

WATERMARK_KEY = "dream_watermark"
EPISODE_CHARS = 700
MEMORY_CHARS = 16000
LOCK_STALE_SECONDS = 2 * 60 * 60

Progress = Callable[[str], None]


@dataclass
class DreamReport:
    user_id: str
    model: str
    started: float
    finished: float = 0.0
    episodes: int = 0
    first_episode: int | None = None
    last_episode: int | None = None
    results: list[AppliedOp] = field(default_factory=list)
    summaries: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    dry_run: bool = False
    deep: bool = False
    journal_path: Path | None = None
    committed: bool = False
    message: str = ""

    @property
    def applied(self) -> list[AppliedOp]:
        return [r for r in self.results if r.ok]

    @property
    def skipped(self) -> list[AppliedOp]:
        return [r for r in self.results if not r.ok]

    @property
    def counts(self) -> dict[str, int]:
        return dict(Counter(r.op.op for r in self.applied))

    @property
    def summary(self) -> str:
        return " ".join(s.strip() for s in self.summaries if s and s.strip())

    @property
    def changed(self) -> bool:
        return bool(self.applied)

    def counts_line(self) -> str:
        labels = {"add": "added", "update": "updated", "delete": "deleted", "split": "split", "merge": "merged"}
        counts = self.counts
        parts = [f"{counts[k]} {labels[k]}" for k in labels if counts.get(k)]
        return ", ".join(parts) if parts else "no changes"

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "model": self.model,
            "started": self.started,
            "finished": self.finished,
            "episodes": self.episodes,
            "first_episode": self.first_episode,
            "last_episode": self.last_episode,
            "dry_run": self.dry_run,
            "deep": self.deep,
            "summary": self.summary,
            "counts": self.counts,
            "results": [r.to_dict() for r in self.results],
            "errors": self.errors,
            "journal": str(self.journal_path) if self.journal_path else None,
            "message": self.message,
        }

    def render_markdown(self) -> str:
        when = format_timestamp(self.started)
        lines = [f"# Dream · {when}", ""]
        lines.append(f"- Model: `{self.model}`")
        if self.episodes:
            lines.append(f"- Episodes read: {self.episodes} (e{self.first_episode}–e{self.last_episode})")
        if self.deep:
            lines.append("- Mode: deep consolidation")
        lines.append(f"- Changes: {self.counts_line()}")
        lines.append(f"- Took: {self.finished - self.started:.1f}s")
        lines.append("")
        if self.summary:
            lines += ["## Summary", "", self.summary, ""]
        if self.applied:
            lines += ["## Changes", ""]
            for r in self.applied:
                lines.append(f"- {describe(r)}")
            lines.append("")
        if self.skipped:
            lines += ["## Skipped", ""]
            for r in self.skipped:
                lines.append(f"- {r.op.op.upper()}: {r.message}")
            lines.append("")
        if self.errors:
            lines += ["## Errors", ""] + [f"- {e}" for e in self.errors] + [""]
        return "\n".join(lines).rstrip() + "\n"


def describe(result: AppliedOp) -> str:
    """One readable line per change, used by the journal and the CLI."""
    op = result.op
    kind = op.op.upper()
    if op.op == "add":
        return f"{kind} `{op.file}`: {op.text}"
    if op.op == "update":
        return f"{kind} `{op.file}`: {result.message}"
    if op.op == "delete":
        reason = f" ({op.reason})" if op.reason else ""
        return f"{kind} `{op.file}`: {op.text}{reason}"
    return f"{kind} {result.message}"


class Dreamer:
    def __init__(
        self,
        memory: Memory,
        llm: LLM,
        *,
        batch_chars: int = 24000,
        max_episodes: int = 2000,
        git: bool = True,
    ) -> None:
        self.memory = memory
        self.llm = llm
        self.batch_chars = max(4000, batch_chars)
        self.max_episodes = max_episodes
        self.git = git

    # ------------------------------------------------------------------ public
    def run(
        self,
        *,
        dry_run: bool = False,
        deep: bool = False,
        max_episodes: int | None = None,
        min_new: int = 1,
        progress: Progress | None = None,
    ) -> DreamReport:
        say = progress or (lambda _msg: None)
        mem = self.memory
        report = DreamReport(user_id=mem.user_id, model=self.llm.name, started=time.time(), dry_run=dry_run, deep=deep)

        with _DreamLock(mem.user_root / ".dream.lock") as locked:
            if not locked:
                report.message = "Another dream is already running for this user."
                report.finished = time.time()
                return report

            mem.fs.ensure()
            watermark = int(mem.storage.get_state(mem.user_id, WATERMARK_KEY, "0") or 0)
            episodes = mem.storage.episodes_after(mem.user_id, watermark, max_episodes or self.max_episodes)
            if len(episodes) < max(1, min_new) and not deep:
                report.message = (
                    "Nothing new to dream about." if not episodes
                    else f"Only {len(episodes)} new episodes (minimum is {min_new})."
                )
                report.finished = time.time()
                return report

            applier = OpApplier(mem.fs, dry_run=dry_run)
            batches = self._batches(episodes)
            for index, batch in enumerate(batches, 1):
                say(f"Dreaming over episodes e{batch[0].id}-e{batch[-1].id} ({index}/{len(batches)})")
                try:
                    payload = self._ask(applier, batch)
                except LLMError as exc:
                    report.errors.append(str(exc))
                    say(f"Stopped: {exc}")
                    break
                self._absorb(report, applier, batch, payload)
                if not dry_run:
                    applier.flush()
                    mem.storage.set_state(mem.user_id, WATERMARK_KEY, str(batch[-1].id))

            if deep and not report.errors:
                say("Consolidating memory")
                try:
                    payload = self._ask(applier, None)
                    self._absorb(report, applier, None, payload)
                    applier.flush()
                except LLMError as exc:
                    report.errors.append(str(exc))

            report.finished = time.time()
            if not dry_run and (report.episodes or report.results):
                self._finish(report)
        return report

    # ------------------------------------------------------------------ internals
    def _batches(self, episodes: list[Episode]) -> list[list[Episode]]:
        batches: list[list[Episode]] = []
        current: list[Episode] = []
        size = 0
        for ep in episodes:
            line_len = min(len(ep.content), EPISODE_CHARS) + 80
            if current and size + line_len > self.batch_chars:
                batches.append(current)
                current, size = [], 0
            current.append(ep)
            size += line_len
        if current:
            batches.append(current)
        return batches

    def _ask(self, applier: OpApplier, batch: list[Episode] | None) -> Any:
        files = list(applier.files.values())
        if batch is None:
            memory_text = self.memory.fs.render_for_prompt(MEMORY_CHARS * 2, files=files)
            prompt = prompts.DEEP_PROMPT.format(memory=memory_text)
        else:
            episode_text = "\n".join(ep.one_line(EPISODE_CHARS) for ep in batch)
            memory_text = self.memory.fs.render_for_prompt(MEMORY_CHARS, focus=episode_text, files=files)
            prompt = prompts.EPISODES_PROMPT.format(memory=memory_text, episodes=episode_text)
        reply = self.llm.complete(prompts.SYSTEM, prompt, json_mode=True)
        try:
            return extract_json(reply)
        except ValueError:
            reply = self.llm.complete(prompts.SYSTEM, f"{prompt}\n\n{prompts.RETRY_PROMPT}", json_mode=True)
            try:
                return extract_json(reply)
            except ValueError:
                return {"ops": [], "summary": "", "_error": "the model did not return valid JSON"}

    def _absorb(self, report: DreamReport, applier: OpApplier, batch: list[Episode] | None, payload: Any) -> None:
        if batch:
            report.episodes += len(batch)
            report.first_episode = report.first_episode or batch[0].id
            report.last_episode = batch[-1].id
        if isinstance(payload, dict):
            if payload.get("_error"):
                report.errors.append(f"{payload['_error']} (episodes e{batch[0].id}-e{batch[-1].id})" if batch else payload["_error"])
            if isinstance(payload.get("summary"), str):
                report.summaries.append(payload["summary"])
        valid_ids = {ep.id for ep in batch} if batch else set()
        for op in parse_ops(payload):
            if valid_ids:
                op.sources = [s for s in op.sources if s in valid_ids]
            report.results.append(applier.apply(op))

    def _finish(self, report: DreamReport) -> None:
        mem = self.memory
        stamp = format_timestamp(report.started)
        mem.fs.write_index(last_dream=stamp)
        journal_dir = mem.journal_dir
        journal_dir.mkdir(parents=True, exist_ok=True)
        name = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(report.started))
        path = journal_dir / f"{name}.md"
        path.write_text(report.render_markdown(), encoding="utf-8", newline="\n")
        report.journal_path = path
        mem.storage.add_dream(
            DreamRecord(
                user_id=mem.user_id,
                ts=report.started,
                model=report.model,
                episodes=report.episodes,
                first_episode=report.first_episode,
                last_episode=report.last_episode,
                ops=[r.to_dict() for r in report.results],
                summary=report.summary,
            )
        )
        mem.storage.set_state(mem.user_id, "last_dream", stamp)
        if self.git and report.changed:
            message = f"dream {stamp}: {report.counts_line()}"
            if report.summary:
                message += f"\n\n{report.summary}"
            report.committed = commit_all(mem.fs.root, message)


class _DreamLock:
    """A lock file so a scheduled dream and a manual one never overlap."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.acquired = False

    def __enter__(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
            self.path.unlink(missing_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w") as fh:
            fh.write(str(os.getpid()))
        self.acquired = True
        return True

    def __exit__(self, *exc: object) -> None:
        if self.acquired:
            self.path.unlink(missing_ok=True)
