"""dreamd: memory that dreams.

Agents record what they do in an append-only *episodic* log. A background
*dreaming* pass turns that log into *derived* memory: a small tree of plain
markdown files (``MEMORY.md`` plus preferences, projects, workflows and
knowledge) that the agent reads at the start of every task.

Quick start::

    from dreamd import Memory

    memory = Memory()
    memory.record("User asked to switch the test runner to Vitest", kind="prompt")
    memory.dream(model="anthropic:claude-sonnet-5-5")
    print(memory.context("set up tests"))
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

__version__ = "0.1.0"

__all__ = ["Memory", "Episode", "MemoryEntry", "DreamReport", "get_llm", "__version__"]

if TYPE_CHECKING:  # pragma: no cover
    from .dream.engine import DreamReport
    from .episodes import Episode
    from .llm import get_llm
    from .memory import Memory
    from .memoryfs import MemoryEntry


def __getattr__(name: str) -> Any:
    # Imports are lazy so that hook commands, which run on every tool call,
    # start fast and never load modules they do not need.
    if name == "Memory":
        from .memory import Memory

        return Memory
    if name == "Episode":
        from .episodes import Episode

        return Episode
    if name == "MemoryEntry":
        from .memoryfs import MemoryEntry

        return MemoryEntry
    if name == "DreamReport":
        from .dream.engine import DreamReport

        return DreamReport
    if name == "get_llm":
        from .llm import get_llm

        return get_llm
    raise AttributeError(f"module 'dreamd' has no attribute {name!r}")
