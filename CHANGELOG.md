# Changelog

All notable changes to dreamd are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [0.1.0] - 2026-12-19

First public release.

### Added

- Episodic memory: an append-only log in SQLite (full-text search) or Postgres.
- Derived memory: plain markdown files (`MEMORY.md`, `preferences.md`, `projects/`,
  `workflows/`, `knowledge/`) with hidden ids, editable by hand, versioned with git.
- Dreaming with five audited operations: add, update, delete, split, merge.
  Dry runs, deep consolidation, a journal entry per dream, and a lock so dreams never overlap.
- LLM providers: Anthropic, OpenAI, Google Gemini, xAI Grok, Ollama, Mistral, Groq,
  DeepSeek, OpenRouter, Together, Fireworks, Cerebras, Perplexity, Azure OpenAI,
  AWS Bedrock, LM Studio, vLLM, any OpenAI-compatible server, LiteLLM, LangChain
  chat models, and your Claude Code login (`claude -p`).
- Claude Code integration: capture hooks, memory injected at session start, MCP tools,
  and a Claude Code plugin.
- Codex, Cursor and Gemini CLI integration through MCP.
- LangChain and LangGraph integration: callback handler, tools, `with_memory()` and
  `DreamdMiddleware` for `create_agent`.
- MCP server with seven tools.
- CLI: `init`, `install`, `dream`, `journal`, `show`, `context`, `recall`, `search`,
  `remember`, `forget`, `purge`, `stats`, `schedule`, `config`, `models`, `providers`.
- Secret redaction and sensitive-file skipping before anything is stored.
- Nightly dreaming with Task Scheduler, launchd or cron.
