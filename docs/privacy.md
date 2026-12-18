# Privacy and data

dreamd records what your agent does, so it is built to store as little as it can and to
keep it on your machine.

## What is stored, and where

Everything lives in `~/.dreamd` (or `$DREAMD_HOME`), unless you configure Postgres.

| Data | Stored | Not stored |
| --- | --- | --- |
| Prompts | the text, redacted, up to 2,000 characters | |
| Tool calls | tool name, a short summary of arguments, the first 600 characters of output | file contents (Read, Write), contents of sensitive files |
| Final answers | up to 1,500 characters | |
| Sessions | counts of prompts, tool calls, errors; token totals | |
| Derived memory | short facts in markdown | anything the dreaming model is told not to keep: secrets, personal data, raw code |

## Redaction

Before anything is written, `capture.redact = true` (the default) replaces with
`[REDACTED]`:

- API keys from Anthropic, OpenAI, xAI, Groq, Google, Hugging Face, Replicate, Stripe, npm
- AWS access key ids, GitHub and GitLab tokens, Slack tokens
- JSON Web Tokens and private key blocks
- values after names like `password`, `secret`, `token`, `api_key`, `access_key`,
  `credential`, `authorization`
- `Bearer` / `Basic` credentials and passwords inside URLs

Redaction is pattern-based. It catches the common cases, not every possible secret. If you
work with unusual secrets, add their file names to `capture.skip_paths` or turn capture off
for that project with `DREAMD_DISABLE=1`.

## Sensitive files

Reads and writes of files matching `capture.skip_paths` (`.env`, `.pem`, `.key`, `id_rsa`,
`id_ed25519`, `credentials`, `secrets`) are recorded as "sensitive file, content not
recorded".

## What leaves your machine

Only dreaming sends data anywhere: the new episodes and the current derived memory go to
the dreaming model you configured. Choose:

- `ollama:<model>`, `lmstudio:<model>` or `vllm:<model>` to keep everything local,
- `claude-cli` to use the same account Claude Code already sends your sessions to,
- any hosted provider, under that provider's data policy.

Recording, recall, the MCP server and `dreamd stats` never make network calls.

## Deleting data

| To delete | Run |
| --- | --- |
| one memory | `dreamd forget <id>` (ids are shown by `dreamd search` and `dreamd show --raw`) |
| episodes | `dreamd purge <id> <id>` or `dreamd purge --query "text" --yes` |
| everything | `dreamd uninstall claude-code` (etc.), then delete `~/.dreamd` |
| one memory's history | the memory folder is a git repository; rewrite or delete `.git` as you see fit |

## Pausing capture

- For one shell or project: `export DREAMD_DISABLE=1` (PowerShell: `$env:DREAMD_DISABLE=1`).
- Everywhere, keeping memory injection on: `dreamd config set capture.enabled false`.
