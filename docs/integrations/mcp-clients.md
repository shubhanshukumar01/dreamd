# Codex, Cursor, Gemini CLI and other MCP clients

Any agent that speaks [MCP](https://modelcontextprotocol.io) can use dreamd through its
MCP server, `dreamd mcp` (stdio).

## One-command setup

| Agent | Command | What it changes |
| --- | --- | --- |
| Codex CLI | `dreamd install codex` | adds `[mcp_servers.dreamd]` to `~/.codex/config.toml` and memory instructions to `~/.codex/AGENTS.md` |
| Cursor | `dreamd install cursor` | adds `dreamd` to `~/.cursor/mcp.json` |
| Gemini CLI | `dreamd install gemini-cli` | adds `dreamd` to `~/.gemini/settings.json` and memory instructions to `~/.gemini/GEMINI.md` |

Each edited file is backed up as `<file>.dreamd-backup`. Undo with `dreamd uninstall <agent>`.

For Cursor, also paste the instructions printed by `dreamd install --print-instructions`
into **Settings → Rules → User Rules**, so the agent knows when to use its memory.

## How these agents feed memory

These agents have no capture hooks dreamd can use yet, so they build episodic memory with
the `record_outcome` tool. The instructions dreamd installs tell the agent to:

1. call `memory_context` at the start of a task,
2. call `remember` when you state a preference or it learns a lasting fact,
3. call `record_outcome` at the end of a task with what worked and what failed.

Dreaming then works exactly as it does for Claude Code.

## Any other MCP client

Print a config snippet:

```bash
dreamd install --print-mcp
```

```json
{
  "mcpServers": {
    "dreamd": {
      "command": "/path/to/python",
      "args": ["-m", "dreamd", "mcp"]
    }
  }
}
```

Using the full Python path means the server works even when `dreamd` is not on the client's
PATH. If it is, `"command": "dreamd", "args": ["mcp"]` works too.

Environment variables the server reads: `DREAMD_HOME` (data folder) and `DREAMD_USER`
(which user's memory to serve).

## Tools

| Tool | Arguments | Returns |
| --- | --- | --- |
| `memory_context` | `task`, `project` (both optional) | `MEMORY.md`, the project's memory, relevant memories and past activity |
| `search_memory` | `query`, `limit=8` | matching memories with ids and files |
| `recall` | `query`, `limit=5` | matching past episodes |
| `read_memory` | `path="MEMORY.md"` | one memory file |
| `remember` | `fact`, `topic` (optional) | saves a memory now |
| `record_outcome` | `summary`, `project`, `success` | logs an episode for the next dream |
| `forget` | `entry_id` | deletes a memory |

## Agent frameworks with MCP support

Frameworks such as the OpenAI Agents SDK, CrewAI, Pydantic AI and LangGraph (through
`langchain-mcp-adapters`) can load MCP servers over stdio. Give them the command
`dreamd` with arguments `["mcp"]`, then tell the agent in its instructions to call
`memory_context` first and `record_outcome` last. For deeper integration, such as
automatic capture of every step, use the [Python API](../python-api.md) from your agent
loop.
