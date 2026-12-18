from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

from dreamd import Memory
from dreamd.hooks import claude_code as cc


def payload(event: str, tmp_path: Path, **extra) -> dict:
    project_dir = tmp_path / "Payments API"
    (project_dir / ".git").mkdir(parents=True, exist_ok=True)
    return {"session_id": "sess-1", "cwd": str(project_dir / "src"), "hook_event_name": event, **extra}


def test_detect_project_uses_git_root(tmp_path: Path) -> None:
    (tmp_path / "My App" / ".git").mkdir(parents=True)
    (tmp_path / "My App" / "src" / "deep").mkdir(parents=True)
    assert cc.detect_project(str(tmp_path / "My App" / "src" / "deep")) == "my-app"
    assert cc.detect_project(None) is None


def test_prompt_tool_failure_stop_are_recorded(memory: Memory, tmp_path: Path) -> None:
    cc.handle("UserPromptSubmit", payload("UserPromptSubmit", tmp_path, prompt="run the tests"), memory)
    cc.handle("PostToolUse", payload("PostToolUse", tmp_path, tool_name="Bash",
              tool_input={"command": "pnpm test"}, tool_response={"stdout": "42 passed", "stderr": ""}), memory)
    cc.handle("PostToolUseFailure", payload("PostToolUseFailure", tmp_path, tool_name="Bash",
              tool_input={"command": "npm test"}, error="npm: command not found"), memory)
    cc.handle("PostToolUse", payload("PostToolUse", tmp_path, tool_name="TodoWrite", tool_input={}), memory)
    cc.handle("PostToolUse", payload("PostToolUse", tmp_path, tool_name="mcp__dreamd__recall", tool_input={}), memory)
    cc.handle("Stop", payload("Stop", tmp_path, last_assistant_message="All 42 tests pass."), memory)
    episodes = memory.storage.recent_episodes(memory.user_id, 10)
    assert [(e.kind, e.project) for e in episodes] == [
        ("prompt", "payments-api"), ("tool", "payments-api"), ("error", "payments-api"), ("response", "payments-api"),
    ]
    assert episodes[1].content == "Bash: pnpm test -> 42 passed"
    assert "command not found" in episodes[2].content
    (session,) = memory.sessions()
    assert (session.prompts, session.tool_calls, session.errors) == (1, 2, 1)


def test_session_start_injects_memory_only_when_there_is_some(memory: Memory, tmp_path: Path) -> None:
    assert cc.handle("SessionStart", payload("SessionStart", tmp_path, source="startup"), memory) is None
    memory.remember("Tests run with pnpm test.", "projects/payments-api")
    out = json.loads(cc.handle("SessionStart", payload("SessionStart", tmp_path, source="startup"), memory))
    ctx = out["hookSpecificOutput"]["additionalContext"]
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "Tests run with pnpm test." in ctx and "Current project" in ctx


def test_inject_on_prompt(memory: Memory, tmp_path: Path) -> None:
    memory.config.set("capture.inject_on_prompt", True)
    memory.remember("Deploys go through `make release`.", "workflows/release")
    out = cc.handle("UserPromptSubmit", payload("UserPromptSubmit", tmp_path, prompt="how do I release?"), memory)
    assert "make release" in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_capture_disabled_in_config(memory: Memory, tmp_path: Path) -> None:
    memory.config.set("capture.enabled", False)
    cc.handle("UserPromptSubmit", payload("UserPromptSubmit", tmp_path, prompt="secret plans"), memory)
    assert memory.storage.count_episodes(memory.user_id) == 0


def test_summarize_tool_skips_contents_and_sensitive_files() -> None:
    skip = [".env"]
    assert cc.summarize_tool("Read", {"file_path": "/r/a.py"}, {"content": "code"}, skip_paths=skip) == "Read /r/a.py"
    assert "sensitive" in cc.summarize_tool("Read", {"file_path": "/r/.env"}, "SECRET=1", skip_paths=skip)
    assert cc.summarize_tool("Write", {"file_path": "x.py", "content": "abc"}, None) == "Write x.py (3 chars)"
    assert cc.summarize_tool("Edit", {"file_path": "x.py", "old_string": "a", "new_string": "b"}, None) == "Edit x.py: 'a' -> 'b'"
    assert cc.summarize_tool("Grep", {"pattern": "TODO"}, "a.py\nb.py\n") == "Grep 'TODO' in . -> 2 matches"
    assert cc.summarize_tool("mcp__x__y", {"q": 1}, "result").startswith('mcp__x__y {"q": 1} -> result')


def test_transcript_usage_dedupes_messages(tmp_path: Path) -> None:
    lines = [
        {"type": "user", "message": {"role": "user", "content": "hi"}},
        {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 5}}},
        {"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 10, "cache_read_input_tokens": 90, "output_tokens": 7}}},
        {"type": "assistant", "message": {"id": "m2", "usage": {"input_tokens": 20, "output_tokens": 3}}},
    ]
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")
    assert cc.transcript_usage(str(path)) == (120, 10)
    assert cc.transcript_usage(str(tmp_path / "missing.jsonl")) is None


def test_session_end_stores_usage(memory: Memory, tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({"message": {"id": "m", "usage": {"input_tokens": 5, "output_tokens": 2}}}), encoding="utf-8")
    cc.handle("SessionEnd", payload("SessionEnd", tmp_path, transcript_path=str(path), reason="other"), memory)
    (s,) = memory.sessions()
    assert (s.input_tokens, s.output_tokens) == (5, 2) and s.ended


def test_main_never_raises_and_respects_disable(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    out = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", type("S", (), {"buffer": out})())
    assert cc.main("UserPromptSubmit", b"{not json") == 0
    assert (home / "logs" / "hooks.log").exists()
    assert cc.main("UserPromptSubmit", json.dumps({"session_id": "s", "prompt": "hello"}).encode()) == 0
    with Memory(home=home) as mem:
        assert mem.storage.count_episodes(mem.user_id) == 1
    monkeypatch.setenv("DREAMD_DISABLE", "1")
    assert cc.main("UserPromptSubmit", json.dumps({"session_id": "s", "prompt": "again"}).encode()) == 0
    with Memory(home=home) as mem:
        assert mem.storage.count_episodes(mem.user_id) == 1
