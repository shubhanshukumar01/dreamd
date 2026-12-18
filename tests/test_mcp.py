from __future__ import annotations

import asyncio
from typing import Any

from dreamd import Memory
from dreamd.mcp_server import build_server

EXPECTED_TOOLS = {
    "memory_context", "search_memory", "recall", "read_memory", "remember", "record_outcome", "forget",
}


def _text(result: Any) -> str:
    """Flatten whatever call_tool returns across MCP SDK versions."""
    if isinstance(result, str):
        return result
    if isinstance(result, tuple):
        return " ".join(_text(r) for r in result)
    if isinstance(result, dict):
        return " ".join(_text(v) for v in result.values())
    if isinstance(result, list):
        return " ".join(_text(r) for r in result)
    for attr in ("text", "content", "structured_content", "structuredContent"):
        if hasattr(result, attr):
            return _text(getattr(result, attr))
    return str(result)


def test_server_exposes_tools(memory: Memory) -> None:
    server = build_server(memory)
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in (tools.tools if hasattr(tools, "tools") else tools)}
    assert EXPECTED_TOOLS <= names


def test_tools_round_trip(memory: Memory) -> None:
    server = build_server(memory)

    def call(name: str, **args: Any) -> str:
        return _text(asyncio.run(server.call_tool(name, args)))

    assert "Saved" in call("remember", fact="The staging URL is staging.example.com.", topic="knowledge/env")
    assert "staging.example.com" in call("search_memory", query="staging url")
    assert "staging.example.com" in call("memory_context", task="deploy to staging")
    assert "staging.example.com" in call("read_memory", path="knowledge/env")
    assert "No memory file" in call("read_memory", path="projects/nope")
    assert "Recorded" in call("record_outcome", summary="Deployed v2 to staging; smoke tests passed.", project="web")
    assert "smoke tests" in call("recall", query="deployed staging smoke")
    entry_id = memory.search("staging")[0].id
    assert "Forgot" in call("forget", entry_id=entry_id)
