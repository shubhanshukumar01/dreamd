"""Claude Code hooks: capture every session into episodic memory.

``dreamd install claude-code`` registers these in ``~/.claude/settings.json``:

=====================  =====================================================
SessionStart           inject MEMORY.md and the current project's memory
UserPromptSubmit       record the prompt (optionally inject relevant memories)
PostToolUse            record the tool call and a short result
PostToolUseFailure     record the failure (failures teach the most)
Stop                   record the agent's final answer for the turn
SessionEnd             store token usage for the learning curve
=====================  =====================================================

A hook must never break the agent: every error is caught, logged to
``~/.dreamd/logs/hooks.log`` and the hook exits 0.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from ..config import Config, capture_disabled
from ..redact import is_sensitive_path
from ..text import slugify, squash, truncate

SOURCE = "claude-code"
EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "SessionEnd",
)
CONTEXT_HEADER = (
    "dreamd memory: what was learned in earlier sessions. It can be out of date; "
    "trust the code and the user over it."
)


# ---------------------------------------------------------------------- helpers
def detect_project(cwd: str | None) -> str | None:
    """Name the project after the git root (or the folder) of ``cwd``."""
    if not cwd:
        return None
    path = Path(cwd)
    probe = path
    for _ in range(12):
        if (probe / ".git").exists():
            return slugify(probe.name)
        if probe.parent == probe:
            break
        probe = probe.parent
    return slugify(path.name) if path.name else None


def _text_of(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        for keys in (("stdout", "stderr"), ("output",), ("result",), ("content",), ("text",), ("error",)):
            parts = [str(value[k]) for k in keys if value.get(k)]
            if parts:
                return "\n".join(parts)
    if isinstance(value, list):
        return "\n".join(_text_of(v) for v in value)
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def summarize_tool(
    name: str,
    tool_input: Any,
    tool_response: Any,
    *,
    skip_paths: list[str] | None = None,
    max_out: int = 600,
) -> str:
    """One compact line for a tool call: what was run and what came back.

    File contents are deliberately left out: the agent can re-read files, and
    the log stays small and free of source code.
    """
    inp = tool_input if isinstance(tool_input, dict) else {"input": tool_input}
    path = str(inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or "")
    if path and skip_paths and is_sensitive_path(path, skip_paths):
        return f"{name} {path} (sensitive file, content not recorded)"
    out = ""
    if name in ("Bash", "PowerShell"):
        head = f"{name}: {inp.get('command', '')}"
        out = _text_of(tool_response)
    elif name == "Read":
        head = f"Read {path}"
    elif name in ("Write", "NotebookEdit"):
        head = f"{name} {path} ({len(str(inp.get('content') or inp.get('new_source') or ''))} chars)"
    elif name in ("Edit", "MultiEdit"):
        old = squash(str(inp.get("old_string", "")))[:80]
        new = squash(str(inp.get("new_string", "")))[:80]
        head = f"Edit {path}: '{old}' -> '{new}'" if old or new else f"Edit {path}"
    elif name in ("Grep", "Glob"):
        head = f"{name} {inp.get('pattern', '')!r} in {inp.get('path') or '.'}"
        result = _text_of(tool_response)
        out = f"{len([ln for ln in result.splitlines() if ln.strip()])} matches" if result else ""
    elif name == "WebFetch":
        head = f"WebFetch {inp.get('url', '')}"
    elif name == "WebSearch":
        head = f"WebSearch {inp.get('query', '')!r}"
    elif name in ("Agent", "Task"):
        head = f"{name}: {squash(str(inp.get('description') or inp.get('prompt') or ''))[:200]}"
        out = _text_of(tool_response)
    else:
        try:
            args = json.dumps(inp, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            args = str(inp)
        head = f"{name} {truncate(args, 300)}"
        out = _text_of(tool_response)
    head = squash(head)
    if out:
        return f"{head} -> {truncate(out.strip(), max_out)}"
    return head


def transcript_usage(transcript_path: str | None) -> tuple[int, int] | None:
    """Sum token usage from a Claude Code transcript (JSONL).

    Returns ``(input_tokens, output_tokens)`` where input includes cache reads
    and writes, or None if the transcript cannot be read.
    """
    if not transcript_path:
        return None
    path = Path(transcript_path)
    if not path.exists():
        return None
    by_message: dict[str, tuple[int, int]] = {}
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                message = row.get("message") if isinstance(row, dict) else None
                if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
                    continue
                usage = message["usage"]
                tokens_in = sum(
                    int(usage.get(k) or 0)
                    for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
                )
                key = str(message.get("id") or row.get("uuid") or len(by_message))
                by_message[key] = (tokens_in, int(usage.get("output_tokens") or 0))
    except OSError:
        return None
    if not by_message:
        return None
    return sum(v[0] for v in by_message.values()), sum(v[1] for v in by_message.values())


def _log_error(config: Config, event: str) -> None:
    try:
        log_dir = config.home / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log = log_dir / "hooks.log"
        if log.exists() and log.stat().st_size > 1_000_000:
            log.unlink()
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {event}\n{traceback.format_exc()}\n")
    except OSError:
        pass


def _context_output(event: str, text: str) -> str:
    return json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


# ---------------------------------------------------------------------- events
def handle(event: str, payload: dict[str, Any], memory: Any) -> str | None:
    """Process one event. Returns what the hook should print, if anything."""
    config = memory.config
    session_id = payload.get("session_id")
    project = detect_project(payload.get("cwd"))
    capture = bool(config.get("capture.enabled", True))

    if event == "SessionStart":
        memory.storage.bump_session(session_id or "unknown", memory.user_id, source=SOURCE, project=project)
        files = memory.files()
        if not any(f.entries for f in files):
            return None
        text = memory.context(project=project, include_profile=True)
        return _context_output(event, f"{CONTEXT_HEADER}\n\n{text}")

    if event == "UserPromptSubmit":
        prompt = str(payload.get("prompt") or "")
        if capture and prompt.strip():
            memory.record(prompt, kind="prompt", session_id=session_id, source=SOURCE, project=project)
        if config.get("capture.inject_on_prompt", False) and prompt.strip():
            limit = int(config.get("capture.inject_limit", 3))
            lines = [f"- {e.text} ({e.file})" for e in memory.search(prompt, limit)]
            past = [
                ep for ep in memory.recall(prompt, limit + 3)
                if ep.session_id != session_id
            ][:limit]
            lines += [f"- earlier ({ep.when}): {squash(truncate(ep.content, 200))}" for ep in past]
            if lines:
                return _context_output(event, "Possibly relevant, from dreamd memory:\n" + "\n".join(lines))
        return None

    if event in ("PostToolUse", "PostToolUseFailure"):
        if not capture:
            return None
        name = str(payload.get("tool_name") or "tool")
        skip = set(config.get("capture.skip_tools", []) or [])
        if name in skip or name.startswith("mcp__dreamd"):
            return None
        failed = event == "PostToolUseFailure"
        response = payload.get("error") if failed else payload.get("tool_response")
        if failed and response is None:
            response = payload.get("tool_response")
        content = summarize_tool(
            name, payload.get("tool_input"), response,
            skip_paths=list(config.get("capture.skip_paths", []) or []),
        )
        memory.record(
            content, kind="error" if failed else "tool", session_id=session_id, source=SOURCE,
            project=project, tool=name, duration_ms=payload.get("duration_ms"),
        )
        return None

    if event == "Stop":
        if not capture or payload.get("stop_hook_active"):
            return None
        message = str(payload.get("last_assistant_message") or "")
        if message.strip():
            memory.record(message, kind="response", session_id=session_id, source=SOURCE, project=project, max_chars=1500)
        return None

    if event == "SessionEnd":
        usage = transcript_usage(payload.get("transcript_path"))
        memory.track_usage(
            session_id or "unknown",
            input_tokens=usage[0] if usage else None,
            output_tokens=usage[1] if usage else None,
            source=SOURCE, project=project, ended=time.time(),
        )
        _maybe_auto_dream(memory)
        return None

    return None


def _maybe_auto_dream(memory: Any) -> None:
    """Start a background dream when enough episodes piled up (opt-in)."""
    config = memory.config
    if not config.get("dream.auto_on_session_end", False):
        return
    if memory.pending() < int(config.get("dream.auto_min_episodes", 40)):
        return
    env = {**os.environ, "DREAMD_DISABLE": "1"}
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([sys.executable, "-m", "dreamd", "dream", "--quiet", "--user", memory.user_id], **kwargs)


def main(event: str, raw: bytes | str | None = None) -> int:
    """Entry point for ``dreamd hook <event>``. Always returns 0."""
    if capture_disabled():
        return 0
    try:
        config = Config.load()
    except Exception:  # a broken config.toml must not break the agent
        return 0
    try:
        if raw is None:
            raw = sys.stdin.buffer.read()
        text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
        payload = json.loads(text) if text.strip() else {}
        if not isinstance(payload, dict):
            return 0
        from ..memory import Memory

        with Memory(config=config) as memory:
            output = handle(event, payload, memory)
        if output:
            sys.stdout.buffer.write(output.encode("utf-8"))
            sys.stdout.buffer.flush()
    except Exception:
        _log_error(config, event)
    return 0
