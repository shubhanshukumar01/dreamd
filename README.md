<h1 align="center">dreamd</h1>

<p align="center">
  <b>Memory that dreams.</b><br>
  Your AI agent remembers what it did. While you sleep, it dreams that history into clean
  markdown notes, so tomorrow it works faster, cheaper and with fewer mistakes.
</p>

<p align="center">
  <a href="https://github.com/shubhanshukumar01/dreamd/actions/workflows/ci.yml"><img src="https://github.com/shubhanshukumar01/dreamd/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-blue" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license">
  <img src="https://img.shields.io/badge/works%20with-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20Cursor%20%C2%B7%20LangGraph-8A2BE2" alt="Works with Claude Code, Codex, Cursor, LangGraph">
</p>

---

Every new session, your agent starts from zero. It runs `npm test` in a pnpm repo again,
forgets that you moved from metric A to metric B, and re-learns the deploy steps it
figured out yesterday.

**dreamd** fixes that with two kinds of memory and one background process:

- **Episodic memory**: an append-only log of what the agent saw and did: prompts, tool
  calls, errors and outcomes. Recording is automatic.
- **Derived memory**: a small tree of plain markdown files (`MEMORY.md`, `preferences.md`,
  `projects/`, `workflows/`, `knowledge/`) that the agent reads at the start of every task.
- **Dreaming**: a background pass that reads new episodes and keeps the derived memory
  correct, using five small, logged operations: **add, update, delete, split, merge**.

It works with Claude Code, Codex, Cursor, Gemini CLI, LangGraph, LangChain or your own
Python code. Dreaming can use any LLM: Anthropic, OpenAI, Gemini, Grok, a local Ollama
model, or the Claude Code login you already have.

<p align="center"><img src="docs/assets/architecture.svg" alt="How dreamd works" width="760"></p>

## Why this design

In a talk on agent memory, Databricks researchers described this exact split and measured
it on several thousand real sessions that needed memory to succeed. With no memory, the
agent solved about 20% of them. Adding an episodic log raised that to about 35%. Adding
derived memory on top reached about 70%, close to the roughly 80% they got by hand-feeding
the perfect memory. The agent also got **faster and cheaper** as memory grew, because it
stopped rediscovering things.

Their implementation runs on Databricks. dreamd is an independent, open-source take on the
same idea that runs anywhere, stores everything locally in files you can read, and plugs
into the agents you already use. (dreamd is not affiliated with Databricks.)

## See it work

This is real output from the test runs for this README, dreaming with a small **local**
model (`qwen3:4b` on Ollama) after one simulated coding session:

```console
$ dreamd dream
Dreaming over episodes e1-e8 (1/1)
ADD    `projects/payments-api.md`: The refund endpoint has a test in tests/api/refund.test.ts
ADD    `projects/payments-api.md`: All vitest tests pass when run with pnpm
ADD    `knowledge/vitest.md`: vitest is used for API tests in the payments API, running with pnpm
ADD    `knowledge/pnpm.md`: pnpm is the preferred package manager in this repo, replacing npm
ADD    `knowledge/metrics.md`: Refunds report net_revenue, not gross_revenue

Made 5 added from 8 episodes in 79.6s with ollama:qwen3:4b-instruct-2507-q4_K_M.
```

The next session mentioned that the team had moved from vitest to jest. The next dream
**updated** the old memories instead of piling up contradictions (output abridged):

```console
$ dreamd dream
UPDATE `projects/payments-api.md`: "All vitest tests pass when run with pnpm"
       -> "All jest tests pass when run with pnpm, 91 tests passed in latest run"
UPDATE `knowledge/vitest.md`: "vitest is used for API tests in the payments API ..."
       -> "vitest is no longer used for API tests in the payments API; jest is now used"
```

Every change is written to a journal (`dreamd journal`) and committed to git, so you can
always see what your agent learned and when, and undo it.

## Quick start

```bash
pip install git+https://github.com/shubhanshukumar01/dreamd
dreamd init                      # creates ~/.dreamd and picks a dreaming model
dreamd install claude-code       # or: codex, cursor, gemini-cli
```

Work as usual. Then:

```bash
dreamd dream                     # turn today's sessions into memory
dreamd show                      # read MEMORY.md
dreamd schedule --at 03:00       # or dream every night automatically
```

`dreamd init` picks a model from what it finds: `ANTHROPIC_API_KEY`, your Claude Code
login, other provider keys, or a local Ollama server. To choose yourself:

```bash
dreamd config set llm.model ollama:qwen3:8b            # fully local
dreamd config set llm.model anthropic:claude-sonnet-5-5
dreamd config set llm.model claude-cli                 # your Claude Code login, no API key
```

<details>
<summary>Other ways to install</summary>

```bash
uv tool install git+https://github.com/shubhanshukumar01/dreamd     # isolated, recommended
pipx install git+https://github.com/shubhanshukumar01/dreamd
pip install "dreamd[langgraph] @ git+https://github.com/shubhanshukumar01/dreamd"  # with LangGraph extras
```

As a **Claude Code plugin** (after installing the package):

```
/plugin install dreamd --marketplace shubhanshukumar01/dreamd
```
</details>

## Works with

| Agent or framework | How it connects | What you get |
| --- | --- | --- |
| **Claude Code** | `dreamd install claude-code` (hooks + MCP) or the plugin | Automatic capture of every session, memory loaded at session start, recall tools |
| **Codex CLI** | `dreamd install codex` (MCP + `AGENTS.md`) | Memory tools, and logging through `record_outcome` |
| **Cursor** | `dreamd install cursor` (MCP) | Memory tools |
| **Gemini CLI** | `dreamd install gemini-cli` (MCP + `GEMINI.md`) | Memory tools, and logging through `record_outcome` |
| **LangGraph / LangChain** | `DreamdCallbackHandler`, `DreamdMiddleware`, `dreamd_tools`, `with_memory` | Capture, memory injection and recall in a few lines |
| **Any MCP client** | `dreamd mcp` | Seven memory tools over stdio |
| **Any Python code** | `from dreamd import Memory` | `record()`, `context()`, `dream()` |

## Any LLM for dreaming

| Provider | Spec | Key |
| --- | --- | --- |
| Anthropic Claude | `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| OpenAI | `openai:<model>` | `OPENAI_API_KEY` |
| Google Gemini | `gemini:<model>` | `GEMINI_API_KEY` |
| xAI Grok | `xai:<model>` | `XAI_API_KEY` |
| Ollama (local) | `ollama:qwen3:8b` | none |
| Your Claude Code login | `claude-cli` | none |
| Mistral, Groq, DeepSeek, OpenRouter, Together, Fireworks, Cerebras, Perplexity | `mistral:<model>` ... | `<PROVIDER>_API_KEY` |
| Azure OpenAI, AWS Bedrock | `azure:<deployment>`, `bedrock:<model-id>` | Azure key / AWS credentials |
| LM Studio, vLLM, any OpenAI-compatible server | `openai-compatible:<model>` + `base_url` | optional |
| LiteLLM (100+ providers), any LangChain chat model | `litellm:<provider/model>`, or pass the object | depends |

`dreamd models <provider>` lists the models your account can use. Details: [docs/providers.md](docs/providers.md).

## Use it from Python

```python
from dreamd import Memory

memory = Memory(user_id="alice")          # one memory per end user

memory.record("User asked to export invoices as CSV", kind="prompt")
memory.record("export_invoices(format='csv') -> 412 rows", kind="tool")

prompt = memory.context("export invoices")  # MEMORY.md + relevant memories + past activity
memory.dream("ollama:qwen3:8b")             # later, in the background
```

### LangGraph and LangChain

```python
from dreamd import Memory
from dreamd.integrations.langchain import DreamdCallbackHandler, DreamdMiddleware, dreamd_tools, with_memory

memory = Memory(user_id="alice")

# create_agent: one line
agent = create_agent(model, tools, middleware=[DreamdMiddleware(memory)])

# Any LangGraph graph: inject memory in your node, capture with a callback
def agent_node(state):
    return {"messages": [llm.invoke(with_memory(state["messages"], memory))]}

graph.invoke(inputs, config={"callbacks": [DreamdCallbackHandler(memory)]})
```

Full guide: [docs/integrations/langgraph.md](docs/integrations/langgraph.md).

## Your memory is plain files

```text
~/.dreamd/memory/
├── MEMORY.md                  index, loaded at the start of every session
├── preferences.md             how you like things done
├── projects/payments-api.md   one file per project
├── workflows/release.md       procedures that worked
└── knowledge/docker.md        facts, gotchas, fixes
```

```markdown
---
title: Payments API
description: Stack, commands and conventions of the payments service.
updated: 2026-12-19
---

# Payments API

- Tests run with `pnpm jest tests/api`; 91 tests pass. <!-- m:dc1a9d src:5,10 u:2026-12-19 -->
- Refunds report net_revenue, not gross_revenue. <!-- m:7df336 src:7 u:2026-12-18 -->
```

Open them, edit them, delete lines, commit them to your team's repo. The hidden comment
holds the memory's id, the episodes it came from and when it last changed. Bullets you
add by hand get an id the next time dreamd writes the file.

## Privacy and safety

- **Local by default.** The log is a SQLite file and memory is markdown in `~/.dreamd`.
  Nothing is uploaded except the episodes sent to the dreaming model you choose; pick
  Ollama to keep everything on your machine.
- **Secrets are redacted** before they are stored: API keys, tokens, JWTs, private keys,
  passwords and credentials in URLs.
- **Sensitive files are skipped**: reads of `.env`, `.pem`, `id_rsa` and similar are
  recorded without their content. File contents are never logged.
- **Dreaming can only make the five operations**, each validated before it is applied.
  Preview with `dreamd dream --dry-run`, review with `dreamd journal`, undo with git.
- **Forget anything**: `dreamd forget <id>` for a memory, `dreamd purge` for episodes.

More in [docs/privacy.md](docs/privacy.md).

## Commands

| Command | What it does |
| --- | --- |
| `dreamd init` | Set up `~/.dreamd` and choose a dreaming model |
| `dreamd install <agent>` | Connect Claude Code, Codex, Cursor or Gemini CLI |
| `dreamd dream [--dry-run] [--deep]` | Consolidate new episodes into memory |
| `dreamd journal` | Read what recent dreams changed |
| `dreamd show [file]` | Print `MEMORY.md` or one memory file |
| `dreamd context "task"` | Print what an agent would be given for a task |
| `dreamd search` / `dreamd recall` | Search memories / search past episodes |
| `dreamd remember "fact"` / `dreamd forget <id>` | Add or remove a memory by hand |
| `dreamd stats` | The learning curve: tool calls and tokens per prompt, week by week |
| `dreamd schedule --at 03:00` | Dream every night (Task Scheduler, launchd or cron) |
| `dreamd status --check` | Check setup and test the dreaming model |

All commands and flags: [docs/cli.md](docs/cli.md).

## Documentation

- [Getting started](docs/getting-started.md)
- [How it works](docs/how-it-works.md): episodic memory, derived memory, dreaming
- [LLM providers](docs/providers.md)
- Integrations: [Claude Code](docs/integrations/claude-code.md) ·
  [LangGraph and LangChain](docs/integrations/langgraph.md) ·
  [Codex, Cursor, Gemini CLI and other MCP clients](docs/integrations/mcp-clients.md)
- [Python API](docs/python-api.md)
- [CLI reference](docs/cli.md)
- [Configuration](docs/configuration.md)
- [Privacy and data](docs/privacy.md)
- [Troubleshooting and FAQ](docs/troubleshooting.md)

## FAQ

**Does it cost much?** Recording is free and local. Dreaming makes one LLM call per
~24,000 characters of new episodes, so a busy day of coding is a handful of calls. With
Ollama it costs nothing.

**Which model should dream?** Bigger models write better memory. Small local models work
(the examples above came from a 4B model) but sometimes file things in the wrong place or
delete too eagerly; use `--dry-run` and the journal to check them.

**How is this different from `CLAUDE.md`?** `CLAUDE.md` holds instructions you write.
dreamd learns from what actually happens, keeps itself up to date, and works across
projects and agents. They work well together.

**Can my whole team share memory?** Yes. Point `DREAMD_HOME` at a shared folder or commit
a project's memory file to your repository. For apps with many users, use one
`Memory(user_id=...)` per user and, if you like, the Postgres backend.

## Roadmap

- A LangGraph `BaseStore` adapter
- Capture hooks for Codex and Cursor when their hook APIs settle
- Optional embeddings for recall
- A benchmark you can run on your own sessions

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
