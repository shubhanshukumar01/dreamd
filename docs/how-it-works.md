# How it works

dreamd gives an agent two memories and a process that connects them.

<p align="center"><img src="assets/architecture.svg" alt="How dreamd works" width="760"></p>

## Episodic memory: what happened

The episodic log is a diary. Every time the agent receives a prompt, calls a tool, hits an
error or finishes a turn, one **episode** is appended:

| Field | Example |
| --- | --- |
| `kind` | `prompt`, `response`, `tool`, `error`, `outcome`, `note`, `event` |
| `content` | `Bash: pnpm jest tests/api -> Tests: 91 passed` |
| `project` | `payments-api` (from the git root of the working directory) |
| `session_id`, `source`, `ts` | which session, which agent, when |

Rules:

- **Append-only.** Dreaming never edits the log. You can delete episodes yourself with
  `dreamd purge` (for privacy), but nothing else removes them.
- **Small.** Tool results are truncated, file contents are never stored, and secrets are
  redacted before writing (see [privacy](privacy.md)).
- **Searchable.** SQLite full-text search (BM25 ranking) powers `dreamd recall` and the
  `recall` MCP tool, so the agent can look up "what happened last time I deployed".

Storage is a SQLite file by default (`~/.dreamd/dreamd.db`) or Postgres for servers.

## Derived memory: what was learned

Derived memory is a set of markdown files, organized like a person's notes:

```text
memory/
├── MEMORY.md              the index: loaded at the start of every session
├── preferences.md         preferences that hold across all your work
├── projects/<name>.md     stack, commands, conventions and decisions per project
├── workflows/<name>.md    multi-step procedures that worked
└── knowledge/<name>.md    facts about tools and environments, errors and their fixes
```

`MEMORY.md` is generated after each dream. It lists your preferences in full and links
every other file with a one-line description, so the agent always gets a cheap overview
and can open details when it needs them. When an agent works inside a project, dreamd also
injects that project's file.

Each memory is one bullet with a hidden id:

```markdown
- Refunds report net_revenue, not gross_revenue. <!-- m:7df336 src:7 u:2026-12-18 -->
```

`m:` is the memory id, `src:` lists the episodes it was learned from, `u:` is the date it
last changed. The files are meant to be read and edited by people: text you add above the
bullets is kept, and bullets you add without an id get one.

## Dreaming: turning episodes into memory

A dream:

1. reads the episodes added since the last dream (dreamd keeps a watermark),
2. sends them, in batches of about 24,000 characters, together with the current derived
   memory, to the dreaming model,
3. asks for a list of **operations**, validates each one and applies the valid ones,
4. regenerates `MEMORY.md`, writes a journal entry and commits the memory folder to git.

### The five operations

| Operation | When | Example |
| --- | --- | --- |
| `add` | a new durable fact appeared | "The payments API deploys with `pnpm deploy:prod`." |
| `update` | a fact changed | "Reports use metric A" → "Reports use metric B" |
| `delete` | a fact is contradicted, stale or duplicated | the team dropped a tool |
| `split` | one file mixes separate topics or grew too long | `projects/app.md` → `app-web.md` + `app-mobile.md` |
| `merge` | several files cover one topic | `auth-v1.md` + `auth-v2.md` → `auth.md` |

The model never rewrites files directly. dreamd checks every operation: ids must exist,
paths must stay inside the memory folder and map to a known section, text must be one
non-empty line, duplicates are skipped. Anything invalid is reported under "Skipped" in the
journal and not applied.

### Safety nets

- `dreamd dream --dry-run` shows the operations without writing anything.
- `dreamd journal` shows what each dream changed, with the model's summary.
- The memory folder is a git repository: `git -C ~/.dreamd/memory log -p` shows every
  change, and `git revert` undoes a dream.
- A lock file makes sure a scheduled dream and a manual one never run at the same time.
- If the model is unreachable, the watermark does not move, so the next dream retries the
  same episodes.

### Deep dreams

`dreamd dream --deep` adds a consolidation pass over the whole memory, with no new
episodes: merge overlapping files, split long ones, remove duplicates and reword vague
memories. Run it occasionally, for example weekly.

## Recall: getting memory back to the agent

| Path | How |
| --- | --- |
| Session start | Claude Code's `SessionStart` hook injects `MEMORY.md` and the current project's file |
| Every prompt (optional) | with `capture.inject_on_prompt = true`, relevant memories are added to each prompt |
| On demand | MCP tools `memory_context`, `search_memory`, `recall`, `read_memory` |
| In code | `memory.context(task)`, `memory.search(query)`, `memory.recall(query)` |

`memory.context(task)` combines the index, the project file, the derived memories most
relevant to the task (BM25 over memory text) and related past episodes, trimmed to
`recall.max_chars` (6,000 by default).

## Why it gets faster

Without memory an agent spends tool calls rediscovering things: which package manager,
where the tests live, which command deploys, what failed last time. With derived memory
those answers are in the first message. That is why the research this design comes from
saw agents become cheaper as memory grew, not more expensive. `dreamd stats` tracks tool
calls and tokens per prompt so you can watch the trend on your own work.
