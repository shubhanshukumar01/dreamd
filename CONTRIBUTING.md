# Contributing to dreamd

Thanks for helping. Bug reports, new provider presets, new agent integrations and
documentation fixes are all welcome.

## Set up

```bash
git clone https://github.com/shubhanshukumar01/dreamd
cd dreamd
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check src tests
```

The tests never call a real LLM or touch your real `~/.dreamd`, `~/.claude` or
`~/.codex`. Every test runs in a temporary home directory.

## Where things live

| Path | What it does |
| --- | --- |
| `src/dreamd/memory.py` | `Memory`, the public Python API |
| `src/dreamd/storage/` | episodic log backends (SQLite, Postgres) |
| `src/dreamd/memoryfs.py` | derived memory: markdown files, `MEMORY.md` |
| `src/dreamd/dream/` | dreaming: prompts, the five operations, the engine |
| `src/dreamd/llm/` | LLM providers |
| `src/dreamd/hooks/claude_code.py` | Claude Code capture hooks |
| `src/dreamd/installers.py` | `dreamd install <agent>` |
| `src/dreamd/mcp_server.py` | MCP server |
| `src/dreamd/integrations/langchain.py` | LangChain / LangGraph |
| `src/dreamd/cli.py` | the `dreamd` command |

## Common contributions

**A new OpenAI-compatible provider.** Add a `Preset` to `PRESETS` in
`src/dreamd/llm/openai_compat.py`, add it to `PROVIDERS` in `src/dreamd/llm/__init__.py`,
add a row to `docs/providers.md`, and add a case to `test_openai_compatible_requests`.

**A new agent integration.** If the agent speaks MCP, add an installer in
`src/dreamd/installers.py`. If it has hooks, capture events the way
`src/dreamd/hooks/claude_code.py` does: record prompts, tool calls, errors and final answers.

**Better dreaming.** Prompt changes live in `src/dreamd/dream/prompts.py`. Please
include a before/after example from a real run in your pull request.

## Guidelines

- Hooks run on every tool call: keep the hook path free of heavy imports and never let
  an exception escape.
- Anything written to the episodic log goes through `redact()`.
- Keep memory files human-readable. If you change the file format, old files must still load.
- Add a test for every behaviour change.
