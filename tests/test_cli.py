from __future__ import annotations

import json
from pathlib import Path

import pytest

from dreamd import Memory, cli, scheduler
from dreamd.config import Config, dump_toml


def run(*args: str) -> int:
    return cli.main(list(args))


def test_init_writes_config_and_memory(home: Path, capsys) -> None:
    assert run("init", "--model", "ollama:qwen3:8b", "--no-git") == 0
    config = Config.load(home)
    assert config.model_spec == "ollama:qwen3:8b"
    assert (home / "memory" / "MEMORY.md").exists()
    assert "ready" in capsys.readouterr().out


def test_remember_show_search_forget(home: Path, capsys) -> None:
    run("init", "--model", "anthropic:claude-sonnet-5-5", "--no-git")
    assert run("remember", "Prefers", "dark", "mode", "--topic", "preferences") == 0
    capsys.readouterr()
    assert run("show", "--raw") == 0
    assert "Prefers dark mode" in capsys.readouterr().out
    assert run("search", "dark") == 0
    entry_id = capsys.readouterr().out.split()[0]
    assert run("forget", entry_id) == 0
    assert run("forget", entry_id) == 1


def test_record_recall_log_and_context(home: Path, capsys) -> None:
    run("record", "Fixed", "the", "flaky", "login", "test", "--kind", "outcome", "--project", "web")
    capsys.readouterr()
    run("recall", "flaky login")
    assert "flaky login" in capsys.readouterr().out
    run("log")
    assert "outcome" in capsys.readouterr().out
    run("context", "login test")
    assert "Related past activity" in capsys.readouterr().out


def test_dream_command_uses_model(monkeypatch: pytest.MonkeyPatch, home: Path, capsys, fake_llm) -> None:
    run("record", "User prefers pnpm")
    llm = fake_llm([{"ops": [{"op": "add", "file": "preferences", "text": "Uses pnpm."}], "summary": "pnpm"}])
    monkeypatch.setattr(Memory, "get_llm", lambda self, model=None: llm)
    capsys.readouterr()
    assert run("dream", "--json") == 0
    report = json.loads(capsys.readouterr().out)
    assert report["counts"] == {"add": 1} and report["summary"] == "pnpm"
    assert run("journal") == 0
    assert "Uses pnpm." in capsys.readouterr().out


def test_config_set_get(home: Path, capsys) -> None:
    run("config", "set", "llm.model", "gemini:some-model")
    run("config", "set", "capture.max_chars", "500")
    run("config", "set", "capture.inject_on_prompt", "true")
    config = Config.load(home)
    assert config.model_spec == "gemini:some-model"
    assert config.get("capture.max_chars") == 500 and config.get("capture.inject_on_prompt") is True
    capsys.readouterr()
    run("config", "get", "capture.max_chars")
    assert capsys.readouterr().out.strip() == "500"
    assert run("config", "set", "x") == 1
    run("config", "set", "llm.model", "claude-cli")
    assert Config.load(home).model_spec == "claude-cli"
    run("config", "set", "llm.model", "ollama:qwen3:8b")
    assert Config.load(home).model_spec == "ollama:qwen3:8b"


def test_dreamd_model_env(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DREAMD_MODEL", "claude-cli")
    assert Config.load(home).model_spec == "claude-cli"
    monkeypatch.setenv("DREAMD_MODEL", "Ollama:qwen3:8b")
    assert Config.load(home).model_spec == "ollama:qwen3:8b"


def test_toml_round_trip(tmp_path: Path) -> None:
    import tomllib

    config = Config.load(tmp_path)
    config.set("llm.base_url", 'C:\\path with "quotes"')
    config.set("capture.skip_tools", ["A", "B"])
    parsed = tomllib.loads(dump_toml(config.data))
    assert parsed["llm"]["base_url"] == 'C:\\path with "quotes"'
    assert parsed["capture"]["skip_tools"] == ["A", "B"]


def test_status_stats_providers(home: Path, capsys) -> None:
    run("init", "--model", "anthropic:claude-sonnet-5-5", "--no-git")
    assert run("status") == 0
    assert run("stats") == 0
    assert "No sessions" in capsys.readouterr().out
    with Memory(home=home) as mem:
        mem.record("q", kind="prompt", session_id="s")
        mem.track_usage("s", input_tokens=900, output_tokens=100)
    assert run("stats") == 0
    assert "Tokens / prompt" in capsys.readouterr().out
    assert run("providers") == 0
    out = capsys.readouterr().out
    assert "ollama" in out and "gemini" in out and "xai" in out


@pytest.mark.parametrize("system", ["Windows", "Darwin", "Linux"])
def test_schedule_plans(system: str) -> None:
    action = scheduler.plan_install("03:30", "alice", system=system)
    flat = json.dumps([action.commands, action.files])
    assert "dreamd" in flat and "alice" in flat
    if system == "Windows":
        assert "schtasks" in flat and "03:30" in flat
    elif system == "Linux":
        assert action.files["crontab"].startswith("30 3 * * *")
    with pytest.raises(ValueError):
        scheduler.parse_time("25:00")


def test_hook_fast_path(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    import sys

    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(b'{"session_id":"s","prompt":"hi"}')})())
    assert run("hook", "UserPromptSubmit") == 0
    with Memory(home=home) as mem:
        assert mem.storage.count_episodes(mem.user_id) == 1
