from __future__ import annotations

import json
import sys
from pathlib import Path

from dreamd import installers


def test_claude_code_install_preserves_other_hooks_and_is_reversible(tmp_path: Path) -> None:
    settings_path = tmp_path / ".claude" / "settings.json"
    settings_path.parent.mkdir(parents=True)
    existing = {
        "model": "opus",
        "hooks": {"PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "prettier --write"}]}]},
    }
    settings_path.write_text(json.dumps(existing), encoding="utf-8")

    installers.install_claude_code(home=tmp_path, register_mcp=False)
    installers.install_claude_code(home=tmp_path, register_mcp=False)  # idempotent
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert settings["model"] == "opus"
    post = settings["hooks"]["PostToolUse"]
    assert post[0]["hooks"][0]["command"] == "prettier --write"
    ours = [h for g in post for h in g["hooks"] if installers._is_dreamd_handler(h)]
    assert len(ours) == 1
    assert ours[0]["command"] == sys.executable and ours[0]["args"][-1] == "PostToolUse" and ours[0]["async"]
    start = settings["hooks"]["SessionStart"][0]["hooks"][0]
    assert "async" not in start  # must finish before the first prompt to inject context
    assert set(installers.claude_hooks()) <= set(settings["hooks"])
    assert installers.claude_code_installed(tmp_path)
    assert (settings_path.parent / "settings.json.dreamd-backup").exists()

    installers.uninstall_claude_code(home=tmp_path, unregister_mcp=False)
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    assert settings == existing
    assert not installers.claude_code_installed(tmp_path)


def test_inject_mode_makes_prompt_hook_synchronous() -> None:
    hooks = installers.claude_hooks(inject_on_prompt=True)
    assert "async" not in hooks["UserPromptSubmit"][0]["hooks"][0]
    assert installers.claude_hooks()["UserPromptSubmit"][0]["hooks"][0]["async"] is True


def test_codex_install_and_uninstall(tmp_path: Path) -> None:
    config = tmp_path / ".codex" / "config.toml"
    config.parent.mkdir()
    config.write_text('model = "x"\n\n[mcp_servers.other]\ncommand = "other"\n', encoding="utf-8")
    installers.install_codex(home=tmp_path)
    installers.install_codex(home=tmp_path)
    text = config.read_text(encoding="utf-8")
    assert text.count("[mcp_servers.dreamd]") == 1 and "[mcp_servers.other]" in text
    import tomllib

    parsed = tomllib.loads(text)
    assert parsed["mcp_servers"]["dreamd"]["args"] == ["-m", "dreamd", "mcp"]
    assert parsed["mcp_servers"]["dreamd"]["command"] == sys.executable
    agents = (tmp_path / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert agents.count("dreamd:start") == 1 and "record_outcome" in agents

    installers.uninstall_codex(home=tmp_path)
    text = config.read_text(encoding="utf-8")
    assert "dreamd" not in text and "[mcp_servers.other]" in text
    assert "dreamd" not in (tmp_path / ".codex" / "AGENTS.md").read_text(encoding="utf-8")


def test_cursor_and_gemini(tmp_path: Path) -> None:
    installers.install("cursor", home=tmp_path)
    data = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert data["mcpServers"]["dreamd"]["args"] == ["-m", "dreamd", "mcp"]
    installers.uninstall("cursor", home=tmp_path)
    assert "dreamd" not in json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]

    installers.install("gemini-cli", home=tmp_path)
    assert "dreamd" in json.loads((tmp_path / ".gemini" / "settings.json").read_text(encoding="utf-8"))["mcpServers"]
    assert "memory_context" in (tmp_path / ".gemini" / "GEMINI.md").read_text(encoding="utf-8")


def test_invalid_settings_json_is_not_overwritten(tmp_path: Path) -> None:
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir(parents=True)
    path.write_text("{ this is not json", encoding="utf-8")
    try:
        installers.install_claude_code(home=tmp_path, register_mcp=False)
    except RuntimeError as exc:
        assert "not valid JSON" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected RuntimeError")
    assert path.read_text(encoding="utf-8") == "{ this is not json"
