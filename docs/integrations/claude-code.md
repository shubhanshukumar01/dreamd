# Claude Code

Claude Code gets the full experience: every session is captured automatically, memory is
loaded when a session starts, and Claude can search and update memory with MCP tools.

## Install

```bash
pip install git+https://github.com/shubhanshukumar01/dreamd
dreamd init
dreamd install claude-code
```

Then start a new Claude Code session.

`dreamd install claude-code` does two things:

1. Adds hooks to `~/.claude/settings.json` (a backup is saved as
   `settings.json.dreamd-backup`). Your other hooks and settings are left alone.
2. Registers the MCP server with `claude mcp add --scope user dreamd -- python -m dreamd mcp`.

Options:

| Flag | Effect |
| --- | --- |
| `--project <dir>` | install into `<dir>/.claude/settings.json` and a project-scoped MCP server instead |
| `--inject` | also add relevant memories to every prompt (see below) |
| `--no-mcp` | hooks only, skip the MCP server |

Undo with `dreamd uninstall claude-code`. Your memory stays in `~/.dreamd`.

### Or as a plugin

The repository is also a Claude Code plugin marketplace. After installing the Python
package:

```
/plugin install dreamd --marketplace shubhanshukumar01/dreamd
```

The plugin adds the same hooks and MCP server, plus `/dreamd:dream` (dream now) and
`/dreamd:memory` (show what is remembered). Use the plugin **or** `dreamd install
claude-code`, not both, or every event is recorded twice.

## What the hooks do

| Event | Runs | What dreamd does |
| --- | --- | --- |
| `SessionStart` | before the first prompt | injects `MEMORY.md` and the current project's memory file |
| `UserPromptSubmit` | in the background | records the prompt |
| `PostToolUse` | in the background | records the tool call and a short result |
| `PostToolUseFailure` | in the background | records the failure; failures teach the most |
| `Stop` | in the background | records Claude's final answer for the turn |
| `SessionEnd` | in the background | stores token usage for `dreamd stats` |

Only `SessionStart` runs in the foreground, because its output must reach Claude before
the first prompt. Everything else runs with `async: true`, so capture adds no delay to your
session. Hooks never fail a session: errors go to `~/.dreamd/logs/hooks.log`.

What gets recorded for each tool:

| Tool | Recorded |
| --- | --- |
| Bash, PowerShell | the command and the first 600 characters of output |
| Read | the path only |
| Write | the path and size, never the content |
| Edit | the path and the first 80 characters of the old and new text |
| Grep, Glob | the pattern and the number of matches |
| WebFetch, WebSearch | the URL or query |
| Agent / Task | the task description and the result |
| MCP and other tools | the arguments and a truncated result |

Reads of sensitive files (`.env`, `.pem`, `id_rsa`, `credentials` and others; see
`capture.skip_paths`) are recorded without content. `TodoWrite` and dreamd's own tools are
not recorded. The project name comes from the git root of the working directory.

## Memory in every prompt (optional)

```bash
dreamd install claude-code --inject
```

With this on, the `UserPromptSubmit` hook runs in the foreground, searches memory and past
episodes for the prompt, and adds up to `capture.inject_limit` (3) matches as context. It
costs a little latency per prompt and some tokens; session-start memory plus the MCP tools
is enough for most people.

## MCP tools Claude can use

| Tool | Use |
| --- | --- |
| `memory_context` | everything relevant to a task |
| `search_memory` | search learned memories |
| `recall` | search past sessions |
| `read_memory` | open `MEMORY.md` or one file |
| `remember` | save a lasting fact now ("remember that I prefer...") |
| `record_outcome` | log what was done (mostly for agents without hooks) |
| `forget` | remove a memory by id |

Try: *"Remember that I always want type hints in Python."* Claude calls `remember` and the
preference lands in `preferences.md` immediately.

## Dreaming with your Claude Code login

No API key? Let Claude Code dream:

```bash
dreamd config set llm.model claude-cli
dreamd dream
```

dreamd runs `claude -p` with tools disabled, no session saved, and capture switched off
for that process, so a dream never records itself.

## Check that it works

```bash
dreamd status          # shows Claude Code as "connected"
dreamd log             # episodes from your last session
dreamd context         # what Claude receives at session start
```
