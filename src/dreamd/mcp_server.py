"""MCP server: memory tools for any MCP client (Claude Code, Codex, Cursor, Gemini CLI,
LangGraph via langchain-mcp-adapters, the OpenAI Agents SDK, CrewAI, ...).

Run it with ``dreamd mcp`` (stdio). Tools:

==================  ===========================================================
memory_context      MEMORY.md + memories and past activity relevant to a task
search_memory       search derived memories (what was learned)
recall              search the episodic log (what happened before)
read_memory         read MEMORY.md or one memory file
remember            save a lasting fact or preference right now
record_outcome      log what was done in a task (for agents without hooks)
forget              delete one memory by id
==================  ===========================================================
"""

from __future__ import annotations

import os
from typing import Any

from .config import Config
from .memory import Memory
from .text import squash, truncate

INSTRUCTIONS = (
    "dreamd is long-term memory that persists across sessions. Call memory_context at the "
    "start of a task. Call remember when the user states a lasting preference or you learn a "
    "durable fact. Call record_outcome at the end of a task with what worked and what failed."
)


def _server_class() -> Any:
    try:  # MCP Python SDK 2.x
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:  # MCP Python SDK 1.x
        from mcp.server.fastmcp import FastMCP

        return FastMCP


def build_server(memory: Memory | None = None) -> Any:
    from . import __version__

    mem = memory or Memory(config=Config.load(), user_id=os.environ.get("DREAMD_USER") or None)
    Server = _server_class()
    try:
        server = Server("dreamd", instructions=INSTRUCTIONS, version=__version__)
    except TypeError:
        server = Server("dreamd", instructions=INSTRUCTIONS)

    @server.tool()
    def memory_context(task: str = "", project: str = "") -> str:
        """Everything remembered that matters for a task: the MEMORY.md index, the project's
        memory, relevant memories and related past activity. Call this first."""
        return mem.context(task or None, project=project or None) or "Memory is empty so far."

    @server.tool()
    def search_memory(query: str, limit: int = 8) -> str:
        """Search learned memories (preferences, project facts, workflows, knowledge)."""
        entries = mem.search(query, max(1, min(limit, 30)))
        if not entries:
            return "No matching memories."
        return "\n".join(f"- [{e.id}] {e.text} ({e.file})" for e in entries)

    @server.tool()
    def recall(query: str, limit: int = 5) -> str:
        """Search past episodes: earlier prompts, tool calls, errors and outcomes."""
        episodes = mem.recall(query, max(1, min(limit, 20)))
        if not episodes:
            return "Nothing found in past activity."
        return "\n".join(
            f"- e{ep.id} {ep.when} [{ep.kind}{', ' + ep.project if ep.project else ''}] "
            f"{squash(truncate(ep.content, 400))}"
            for ep in episodes
        )

    @server.tool()
    def read_memory(path: str = "MEMORY.md") -> str:
        """Read MEMORY.md (the index) or one memory file such as 'projects/my-app.md'."""
        try:
            return mem.read(path)
        except FileNotFoundError:
            files = ", ".join(f.path for f in mem.files()) or "none yet"
            return f"No memory file {path!r}. Files: MEMORY.md, {files}"

    @server.tool()
    def remember(fact: str, topic: str = "") -> str:
        """Save a lasting fact or preference now. topic is a memory file such as
        'preferences', 'projects/<name>', 'workflows/<name>' or 'knowledge/<name>'."""
        try:
            entry = mem.remember(fact, topic or None, source="mcp")
        except ValueError as exc:
            return f"Not saved: {exc}"
        return f"Saved [{entry.id}] to {entry.file}."

    @server.tool()
    def record_outcome(summary: str, project: str = "", success: bool = True) -> str:
        """Log what you did in a task: the goal, what worked, what failed and why.
        dreamd learns from these logs when it dreams."""
        episode_id = mem.record(
            summary, kind="outcome", source="mcp", project=project or None, success=success,
        )
        return f"Recorded as episode e{episode_id}." if episode_id else "Nothing to record."

    @server.tool()
    def forget(entry_id: str) -> str:
        """Delete one memory by its id (the [abc123] shown by search_memory)."""
        removed = mem.forget(entry_id)
        return f"Forgot: {removed.text}" if removed else f"No memory with id {entry_id!r}."

    return server


def run() -> None:
    build_server().run("stdio")
