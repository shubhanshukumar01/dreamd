# Troubleshooting and FAQ

## Something is not working

**`dreamd: command not found`**
The Python scripts folder is not on your PATH. Use `python -m dreamd ...`, or install with
`uv tool install` / `pipx install`, which put `dreamd` on the PATH for you.

**`dreamd log` is empty after a Claude Code session**
1. `dreamd status` should show Claude Code as "connected". If not, run `dreamd install claude-code`.
2. Start a *new* Claude Code session; hooks load at startup.
3. Check `~/.dreamd/logs/hooks.log` for errors.
4. Make sure `DREAMD_DISABLE` is not set and `capture.enabled` is `true`.
5. If you moved or deleted the Python environment dreamd was installed in, run
   `dreamd install claude-code` again: hooks call that environment's Python by full path.

**Everything is recorded twice**
You have both the plugin and `dreamd install claude-code`. Keep one:
`dreamd uninstall claude-code`, or remove the plugin with `/plugin`.

**`No API key for ...`**
Set the provider's variable (see [providers](providers.md)), or point `llm.api_key_env` at
the variable you use. Scheduled dreams run outside your shell: set keys as user
environment variables, not only in a shell profile.

**`No model set for ...`**
Run `dreamd models <provider>` and then `dreamd config set llm.model <provider>:<model>`.

**`HTTP 404` from the provider**
The model name is wrong or not available to your key. `dreamd models <provider>` lists the
right names.

**The model did not return valid JSON**
dreamd retries once and otherwise skips that batch (the journal lists it under Errors).
This happens mostly with very small models; try a larger one.

**Ollama is slow on the first dream**
The model is loading into memory. Later dreams are faster. `llm.timeout` controls how long
dreamd waits (at least 300 seconds for Ollama).

**"Another dream is already running"**
A dream is in progress, or one crashed and left `~/.dreamd/.dream.lock`. Locks older than
two hours are ignored; delete the file if you are sure nothing is running.

**A dream made a bad change**
`dreamd forget <id>` removes a memory; editing the markdown file fixes wording. To undo a
whole dream: `git -C ~/.dreamd/memory log`, then `git -C ~/.dreamd/memory revert <commit>`.

## FAQ

**Does dreamd slow my agent down?**
No. In Claude Code, only the `SessionStart` hook runs in the foreground (a few hundred
milliseconds, once per session); capture hooks run in the background. Dreaming happens
when you are not working.

**How big does memory get?**
Derived memory stays small because dreaming merges, updates and deletes instead of only
appending; `MEMORY.md` lists files rather than every fact. The episodic log grows forever
by design, at a few hundred bytes per episode; purge old episodes if you need to.

**Can I edit memory by hand?**
Yes, that is the point of plain files. Edit any file except `MEMORY.md` (it is regenerated).

**Will it learn wrong things?**
Sometimes. That is why every change is logged, reversible and limited to five validated
operations. The context Claude receives says memory can be out of date and that the code
and the user win.

**Does it work offline?**
Yes, with Ollama, LM Studio or vLLM as the dreaming model.

**Is this the Databricks product?**
No. dreamd is an independent open-source project inspired by the episodic + derived
memory design Databricks researchers described. It is not affiliated with Databricks.
