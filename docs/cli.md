# CLI reference

Every command accepts `--home <dir>` (data folder, default `~/.dreamd` or `$DREAMD_HOME`)
and `--user <id>` (default from config or `$DREAMD_USER`). `dreamd <command> --help` shows
the same information.

## Setup

### `dreamd init`

Creates the home folder, `config.toml`, the memory folder (a git repository) and the
database, and chooses a dreaming model.

| Flag | |
| --- | --- |
| `--model provider:model` | use this model instead of detecting one |
| `--force` | detect again even if a config exists |
| `--no-git` | do not keep git history of the memory folder |

### `dreamd status [--check]`

Shows episodes, memories, the last dream, the model and whether Claude Code is connected.
`--check` sends a tiny test request to the dreaming model.

### `dreamd install <agent>` / `dreamd uninstall <agent>`

`<agent>` is `claude-code`, `codex`, `cursor` or `gemini-cli`. See
[Claude Code](integrations/claude-code.md) and [MCP clients](integrations/mcp-clients.md).

| Flag | |
| --- | --- |
| `--project <dir>` | Claude Code: project settings instead of user settings |
| `--inject` | Claude Code: add relevant memories to every prompt |
| `--no-mcp` | Claude Code: hooks only |
| `--print-mcp` | print an MCP config snippet and exit |
| `--print-instructions` | print memory instructions for an agent rules file and exit |

### `dreamd schedule [--at HH:MM] [--remove] [--dry-run]`

Dream every night at `--at` (default `03:00`) with Task Scheduler (Windows), launchd
(macOS) or cron (Linux). `--dry-run` shows what would be set up.

## Dreaming

### `dreamd dream`

| Flag | |
| --- | --- |
| `--model provider:model` | override the configured model |
| `--dry-run` | show the operations, write nothing |
| `--deep` | also reorganize existing memory (merge, split, dedupe) |
| `--max N` | read at most N new episodes |
| `--json` | print the report as JSON |
| `--quiet` | print nothing (for schedulers) |

Exit code is 1 when the dream failed without applying anything (for example, the model was
unreachable).

### `dreamd journal [-n 3]`

Prints the last `n` journal entries: model, episodes read, every change and the summary.

## Reading memory

| Command | |
| --- | --- |
| `dreamd show` | print `MEMORY.md` |
| `dreamd show projects/my-app` | print one memory file |
| `dreamd show --files` | list memory files with entry counts |
| `dreamd show --raw` | print markdown source, including ids |
| `dreamd context "task" [--project name]` | print what an agent would receive for a task |
| `dreamd search "query" [-n 10]` | search derived memories |
| `dreamd recall "query" [-n 10]` | search past episodes |
| `dreamd log [-n 20]` | the most recent episodes |
| `dreamd stats [--weeks 8]` | sessions, tool calls and tokens per prompt by week |

## Changing memory

| Command | |
| --- | --- |
| `dreamd remember "fact" [--topic preferences]` | save a memory now |
| `dreamd forget <id>` | delete one memory |
| `dreamd record "text" [--kind outcome] [--project p]` | add an episode by hand |
| `dreamd purge <ids...>` / `dreamd purge --query "text"` | permanently delete episodes; add `--yes` to confirm |

## Configuration and models

| Command | |
| --- | --- |
| `dreamd config show` | print the effective configuration |
| `dreamd config path` | print the path of `config.toml` |
| `dreamd config get capture.max_chars` | read one value |
| `dreamd config set llm.model ollama:qwen3:8b` | set the dreaming model (provider and model) |
| `dreamd config set capture.inject_on_prompt true` | set any value |
| `dreamd models [provider]` | list models a provider offers |
| `dreamd providers` | list supported providers |

## Internal

| Command | |
| --- | --- |
| `dreamd mcp` | run the MCP server on stdio |
| `dreamd hook <event>` | handle one Claude Code hook event (reads JSON on stdin) |
