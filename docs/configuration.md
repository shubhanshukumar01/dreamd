# Configuration

dreamd reads `~/.dreamd/config.toml` (or `$DREAMD_HOME/config.toml`). `dreamd init`
writes it; edit it by hand or with `dreamd config set <key> <value>`. Missing keys use the
defaults below.

```toml
user_id = "default"

[llm]
provider = "anthropic"          # see providers.md
model = "claude-sonnet-5-5"
base_url = ""                   # self-hosted or proxied endpoints
api_key_env = ""                # read the API key from this variable instead
max_tokens = 4096
timeout = 180
# temperature = 0.2             # unset: the provider's default

[dream]
batch_chars = 24000             # episode characters per LLM call
max_episodes = 2000             # most episodes read by one dream
min_new_episodes = 1            # skip dreaming below this
git = true                      # commit the memory folder after each dream
auto_on_session_end = false     # dream in the background when a Claude Code session ends...
auto_min_episodes = 40          # ...if at least this many episodes are waiting

[capture]
enabled = true                  # false: keep injecting memory, stop recording
max_chars = 2000                # longest episode stored
redact = true                   # strip secrets before storing
skip_tools = ["TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"]
skip_paths = [".env", ".pem", ".key", "id_rsa", "id_ed25519", "credentials", "secrets"]
inject_on_prompt = false        # Claude Code: add relevant memories to every prompt
inject_limit = 3

[recall]
max_chars = 6000                # size of memory.context()
episodes = 5                    # past episodes in context and recall
entries = 8                     # derived memories in context and search

[storage]
backend = "sqlite"              # or "postgres"
url = ""                        # postgresql://user:pass@host:5432/db
```

## Environment variables

| Variable | Effect |
| --- | --- |
| `DREAMD_HOME` | data folder (default `~/.dreamd`) |
| `DREAMD_USER` | user id |
| `DREAMD_MODEL` | dreaming model as `provider:model`, overrides `[llm]` |
| `DREAMD_DISABLE=1` | hooks exit immediately; nothing is recorded |
| provider keys | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, ... |
| `OLLAMA_HOST` | Ollama address (default `http://localhost:11434`) |

## Where data lives

```text
~/.dreamd/
├── config.toml
├── dreamd.db            episodic log, sessions, dream history (SQLite)
├── memory/              derived memory for the default user (git repository)
├── journal/             one markdown file per dream
├── logs/hooks.log       hook errors, if any
└── users/<id>/          memory/ and journal/ for every other user
```

## Multiple users

Each `user_id` has its own derived memory folder and its own slice of the log; users never
see each other's memory. In code, pass `Memory(user_id=...)`. From the CLI, pass
`--user <id>`. For the MCP server, set `DREAMD_USER`.

## Postgres

```bash
pip install "dreamd[postgres] @ git+https://github.com/shubhanshukumar01/dreamd"
dreamd config set storage.backend postgres
dreamd config set storage.url postgresql://user:pass@host:5432/dreamd
```

dreamd creates its tables (`dreamd_episodes`, `dreamd_sessions`, `dreamd_dreams`,
`dreamd_state`) on first use and searches episodes with Postgres full-text search. Derived
memory stays as markdown files under the home folder.

## Sharing memory with a team

- Point `DREAMD_HOME` at a shared folder, or
- commit `~/.dreamd/memory/projects/<project>.md` to your repository and copy it into
  teammates' memory folders, or
- run one Postgres database for the episodic log and dream centrally.
