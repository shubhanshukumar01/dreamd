# dreamd plugin for Claude Code

Gives Claude Code memory that improves over time. The plugin records each session
(prompts, tool calls, failures and final answers) into dreamd's episodic log, loads
your derived memory (`MEMORY.md` plus the current project's notes) at the start of
every session, and adds MCP tools so Claude can recall past work and save new facts.
Run `/dreamd:dream` (or let `dreamd schedule` run it nightly) to turn recent sessions
into memory. `/dreamd:memory` shows what is remembered.

## Setup

The plugin calls the `dreamd` command, so install the Python package first:

```bash
pip install git+https://github.com/shubhanshukumar01/dreamd
dreamd init
```

Then, inside Claude Code:

```
/plugin install dreamd --marketplace shubhanshukumar01/dreamd
```

Use either the plugin or `dreamd install claude-code`, not both, or every event is
recorded twice.

Full documentation: https://github.com/shubhanshukumar01/dreamd
