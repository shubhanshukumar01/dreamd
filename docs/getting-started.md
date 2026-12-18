# Getting started

This takes about five minutes. You need Python 3.11 or newer.

## 1. Install

```bash
pip install git+https://github.com/shubhanshukumar01/dreamd
```

If you prefer isolated tools, use `uv tool install git+https://github.com/shubhanshukumar01/dreamd`
or `pipx install git+https://github.com/shubhanshukumar01/dreamd`. Check it worked:

```bash
dreamd --version
```

## 2. Set up

```bash
dreamd init
```

This creates `~/.dreamd` (the log, your memory folder and `config.toml`) and picks a
**dreaming model**, the LLM that turns sessions into memory. It looks, in order, for:

1. `ANTHROPIC_API_KEY` → `anthropic:claude-sonnet-5-5`
2. Claude Code on your PATH → `claude-cli` (uses your Claude Code login, no key)
3. `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY` and other provider keys
4. A local Ollama server → its first chat model

Pick a specific one at any time:

```bash
dreamd init --model ollama:qwen3:8b
# or later
dreamd config set llm.model gemini:<model>
dreamd models gemini        # lists what your key can use
```

Then check the model answers:

```bash
dreamd status --check
```

## 3. Connect your agent

```bash
dreamd install claude-code     # automatic capture + memory at session start + MCP tools
dreamd install codex           # MCP tools + instructions in ~/.codex/AGENTS.md
dreamd install cursor          # MCP tools
dreamd install gemini-cli      # MCP tools + instructions in ~/.gemini/GEMINI.md
```

Restart the agent so it loads the new configuration. Building your own agent with
LangGraph or plain Python? See [LangGraph and LangChain](integrations/langgraph.md) or the
[Python API](python-api.md) instead.

## 4. Work, then dream

Use your agent as usual. dreamd records each prompt, tool call, failure and final answer.
See what it captured:

```bash
dreamd log
```

When you have done some work, dream:

```bash
dreamd dream --dry-run     # preview
dreamd dream               # apply
dreamd show                # read MEMORY.md
dreamd journal             # what changed and why
```

From the next session on, Claude Code starts with that memory. Other agents fetch it with
the `memory_context` tool.

## 5. Dream every night

```bash
dreamd schedule --at 03:00
```

This uses Task Scheduler on Windows, launchd on macOS and cron on Linux. Remove it with
`dreamd schedule --remove`. If your computer is asleep at that time, the dream simply runs
the next night with everything that piled up.

Prefer dreaming right after work? Set `dream.auto_on_session_end = true` and dreamd starts a
background dream when a Claude Code session ends with at least `dream.auto_min_episodes`
new episodes.

## 6. Watch it learn

```bash
dreamd stats
```

shows sessions, tool calls per prompt and tokens per prompt, week by week. As memory grows
you should see fewer tool calls and fewer tokens for the same kind of work. Tasks differ from
week to week, so read it as a trend.
