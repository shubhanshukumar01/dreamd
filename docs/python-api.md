# Python API

Everything goes through one class, `dreamd.Memory`.

```python
from dreamd import Memory

memory = Memory()                        # ~/.dreamd, user from config ("default")
memory = Memory(user_id="alice")         # one memory per end user
memory = Memory(home="./.memory")        # keep data next to your project
```

`Memory` is a context manager (`with Memory() as memory: ...`) and is safe to use from
several processes at once.

## Recording

### `record(content, kind="note", *, session_id=None, source="api", project=None, max_chars=None, **metadata) -> int`

Appends one episode and returns its id. The content is redacted and truncated to
`capture.max_chars` (2,000). Empty content is ignored and returns `0`.

```python
memory.record("Summarize the Q3 churn report", kind="prompt", session_id="s1")
memory.record("query_db(sql=...) -> 1,204 rows", kind="tool", session_id="s1", tool="query_db")
memory.record("Churn rose 2% in Q3, driven by the EU region.", kind="response", session_id="s1")
memory.record("Done. The user wanted region-level detail.", kind="outcome", session_id="s1")
```

`kind` is any string; dreamd's integrations use `prompt`, `response`, `tool`, `error`,
`outcome`, `note` and `event`. Passing a `session_id` also updates the per-session counters
behind `dreamd stats`. Extra keyword arguments are stored as metadata.

### `track_usage(session_id, *, input_tokens=None, output_tokens=None, ended=None, ...)`

Stores running token totals for a session (they replace earlier totals).

### `remember(fact, topic=None) -> MemoryEntry`

Saves a derived memory immediately, without waiting for a dream. `topic` is a memory file:
`"preferences"`, `"projects/<name>"`, `"workflows/<name>"`, `"knowledge/<name>"`
(default `knowledge/general`). Saving the same fact twice returns the existing entry.

### `forget(entry_id) -> MemoryEntry | None`

Deletes one derived memory by id.

### `purge_episodes(ids) -> int`

Permanently deletes episodes from the log.

## Recalling

### `context(query=None, *, project=None, max_chars=None, include_profile=True) -> str`

The text to give an agent before it starts. Markdown with: the `MEMORY.md` index, the
project's memory file (if `project` is given and exists), derived memories relevant to the
query, and related past episodes. Trimmed to `recall.max_chars` (6,000).

```python
system_prompt = f"You are a data analyst.\n\n{memory.context(user_question)}"
```

### `search(query, limit=8) -> list[MemoryEntry]`

Ranks derived memories against the query (BM25). A `MemoryEntry` has `id`, `text`, `file`,
`sources` (episode ids) and `updated`.

### `recall(query, limit=5, *, project=None) -> list[Episode]`

Full-text search over past episodes. An `Episode` has `id`, `ts`, `when`, `kind`,
`content`, `project`, `session_id`, `source` and `metadata`.

### `profile() -> str`, `read(path="MEMORY.md") -> str`, `files() -> list[MemoryFile]`

Read the index, one memory file, or all files.

## Dreaming

### `dream(model=None, *, dry_run=False, deep=False, max_episodes=None, progress=None) -> DreamReport`

Consolidates new episodes into derived memory. `model` can be:

- a spec string: `"anthropic:claude-sonnet-5-5"`, `"ollama:qwen3:8b"`, `"claude-cli"` ...
- a LangChain chat model,
- a `dreamd.llm.LLM` instance,
- a function `fn(system: str, prompt: str) -> str`,
- `None` to use `[llm]` from the config.

```python
report = memory.dream("ollama:qwen3:8b")
print(report.counts_line())        # "3 added, 1 updated"
print(report.summary)              # the model's summary of what it learned
for change in report.applied:
    print(change.op.op, change.op.file, change.message)
print(report.journal_path)
```

`DreamReport` fields: `episodes`, `first_episode`, `last_episode`, `results` (all
operations), `applied`, `skipped`, `counts`, `summary`, `errors`, `dry_run`, `deep`,
`journal_path`, `committed`, `message`, plus `to_dict()` and `render_markdown()`.

`progress` is an optional callable that receives status strings.

### `pending() -> int`

Episodes recorded since the last dream. Useful to decide when to dream:

```python
if memory.pending() > 50:
    memory.dream()
```

## Stats

### `weekly_stats(weeks=8) -> list[WeekStats]`

Per ISO week: `sessions`, `prompts`, `tool_calls`, `errors`, `tokens`, `tools_per_prompt`,
`tokens_per_prompt`. This is the data behind `dreamd stats`.

## LLMs

```python
from dreamd import get_llm

llm = get_llm("gemini:<model>", max_tokens=2000)
print(llm.complete("You are terse.", "Say hi"))
print(llm.list_models())
```

`get_llm(spec, **options)` accepts `api_key`, `api_key_env`, `base_url`, `max_tokens`,
`timeout` and `temperature`. See [providers](providers.md).

## Storage

```python
from dreamd import Memory
from dreamd.storage.postgres import PostgresStorage

memory = Memory(user_id="alice", storage=PostgresStorage("postgresql://..."))
```

Implement `dreamd.storage.Storage` to use another database.
