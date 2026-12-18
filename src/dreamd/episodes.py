"""The unit of episodic memory: one thing the agent saw or did."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

#: Kinds of episode dreamd understands. Any string works; these are the
#: ones the built-in integrations write.
KINDS = (
    "prompt",    # what the user asked
    "response",  # what the agent answered
    "tool",      # a tool call and its (truncated) result
    "error",     # a tool call that failed
    "outcome",   # a summary the agent wrote at the end of a task
    "note",      # something explicitly remembered
    "event",     # session start/end and other lifecycle markers
)


@dataclass
class Episode:
    content: str
    kind: str = "note"
    user_id: str = "default"
    session_id: str | None = None
    source: str = "api"
    project: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    id: int | None = None
    ts: float = field(default_factory=time.time)

    @property
    def when(self) -> str:
        return datetime.fromtimestamp(self.ts).strftime("%Y-%m-%d %H:%M")

    def one_line(self, max_chars: int = 400) -> str:
        """Compact rendering used in prompts and recall results."""
        text = " ".join(self.content.split())
        if len(text) > max_chars:
            text = text[: max_chars - 1] + "…"
        where = f", {self.project}" if self.project else ""
        return f"[e{self.id}] {self.when} ({self.source}{where}) {self.kind}: {text}"
