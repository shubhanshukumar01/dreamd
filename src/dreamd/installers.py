"""Connect dreamd to coding agents: Claude Code, Codex, Cursor and Gemini CLI.

Every installer backs up the file it edits (``<file>.dreamd-backup``), only
touches entries it owns, and can be undone with ``dreamd uninstall <target>``.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TARGETS = ("claude-code", "codex", "cursor", "gemini-cli")
SERVER_NAME = "dreamd"

AGENT_INSTRUCTIONS = """<!-- dreamd:start -->
## Long-term memory (dreamd)

The `dreamd` MCP server gives you memory that persists across sessions.
- At the start of a task, call `memory_context` with a one-line description of the task.
- When the user states a lasting preference or you learn a durable fact, call `remember`.
- At the end of a task, call `record_outcome` with what you did, what worked and what failed.
<!-- dreamd:end -->"""
_INSTRUCTIONS_RE = re.compile(r"\n?<!-- dreamd:start -->.*?<!-- dreamd:end -->\n?", re.DOTALL)


@dataclass
class InstallResult:
    target: str
    changed: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)


def python_exe() -> str:
    return sys.executable


def mcp_server_spec() -> dict[str, Any]:
    return {"command": python_exe(), "args": ["-m", "dreamd", "mcp"]}


# ---------------------------------------------------------------------- json io
def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{path} is not valid JSON ({exc}); fix it or edit it by hand.") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"{path} does not contain a JSON object")
    return data


def _backup(path: Path) -> None:
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".dreamd-backup"))


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _add_instructions(path: Path) -> bool:
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    cleaned = _INSTRUCTIONS_RE.sub("\n", existing).rstrip()
    updated = (cleaned + "\n\n" if cleaned else "") + AGENT_INSTRUCTIONS + "\n"
    if updated == existing:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    path.write_text(updated, encoding="utf-8")
    return True


def _remove_instructions(path: Path) -> bool:
    if not path.exists():
        return False
    existing = path.read_text(encoding="utf-8")
    cleaned = _INSTRUCTIONS_RE.sub("\n", existing)
    if cleaned == existing:
        return False
    path.write_text(cleaned.strip() + ("\n" if cleaned.strip() else ""), encoding="utf-8")
    return True


# ---------------------------------------------------------------------- claude code
def claude_hooks(inject_on_prompt: bool = False) -> dict[str, list[dict[str, Any]]]:
    """The hooks block dreamd adds to Claude Code settings."""

    def handler(event: str, background: bool, timeout: int = 30) -> dict[str, Any]:
        h: dict[str, Any] = {
            "type": "command",
            "command": python_exe(),
            "args": ["-m", "dreamd", "hook", event],
            "timeout": timeout,
        }
        if background:
            h["async"] = True
        return h

    return {
        "SessionStart": [{"hooks": [handler("SessionStart", False, 15)]}],
        "UserPromptSubmit": [{"hooks": [handler("UserPromptSubmit", not inject_on_prompt, 10)]}],
        "PostToolUse": [{"hooks": [handler("PostToolUse", True)]}],
        "PostToolUseFailure": [{"hooks": [handler("PostToolUseFailure", True)]}],
        "Stop": [{"hooks": [handler("Stop", True)]}],
        "SessionEnd": [{"hooks": [handler("SessionEnd", True)]}],
    }


def _is_dreamd_handler(handler: Any) -> bool:
    if not isinstance(handler, dict):
        return False
    args = [str(a) for a in handler.get("args") or []]
    command = str(handler.get("command") or "")
    return ("dreamd" in args and "hook" in args) or "dreamd hook" in command


def remove_dreamd_hooks(settings: dict[str, Any]) -> bool:
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return False
    changed = False
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept_groups = []
        for group in groups:
            if not isinstance(group, dict):
                kept_groups.append(group)
                continue
            handlers = group.get("hooks") or []
            kept = [h for h in handlers if not _is_dreamd_handler(h)]
            if len(kept) != len(handlers):
                changed = True
            if kept:
                kept_groups.append({**group, "hooks": kept})
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    if not hooks:
        settings.pop("hooks", None)
    return changed


def claude_settings_path(home: Path | None = None, project: Path | None = None) -> Path:
    if project:
        return project / ".claude" / "settings.json"
    return (home or Path.home()) / ".claude" / "settings.json"


def claude_code_installed(home: Path | None = None) -> bool:
    try:
        settings = _read_json(claude_settings_path(home))
    except RuntimeError:
        return False
    for groups in (settings.get("hooks") or {}).values():
        for group in groups if isinstance(groups, list) else []:
            if any(_is_dreamd_handler(h) for h in (group.get("hooks") or []) if isinstance(group, dict)):
                return True
    return False


def install_claude_code(
    *,
    home: Path | None = None,
    project: Path | None = None,
    inject_on_prompt: bool = False,
    register_mcp: bool = True,
) -> InstallResult:
    result = InstallResult("claude-code")
    path = claude_settings_path(home, project)
    settings = _read_json(path)
    remove_dreamd_hooks(settings)
    hooks = settings.setdefault("hooks", {})
    for event, groups in claude_hooks(inject_on_prompt).items():
        hooks.setdefault(event, []).extend(groups)
    _write_json(path, settings)
    result.changed.append(str(path))

    spec = mcp_server_spec()
    scope = "project" if project else "user"
    add_cmd = ["claude", "mcp", "add", "--scope", scope, SERVER_NAME, "--", spec["command"], *spec["args"]]
    claude = shutil.which("claude")
    if register_mcp and claude:
        subprocess.run([claude, "mcp", "remove", "--scope", scope, SERVER_NAME],
                       capture_output=True, text=True, cwd=project or None)
        done = subprocess.run([claude, *add_cmd[1:]], capture_output=True, text=True, cwd=project or None)
        if done.returncode == 0:
            result.commands.append(" ".join(add_cmd))
        else:
            result.notes.append(f"Could not register the MCP server automatically: {done.stderr.strip()[:200]}")
            result.notes.append("Run this yourself: " + _quote(add_cmd))
    else:
        result.notes.append("To give Claude the recall tools, run: " + _quote(add_cmd))
    result.notes.append("Restart Claude Code (or start a new session) to load the hooks.")
    return result


def uninstall_claude_code(
    *, home: Path | None = None, project: Path | None = None, unregister_mcp: bool = True
) -> InstallResult:
    result = InstallResult("claude-code")
    path = claude_settings_path(home, project)
    settings = _read_json(path)
    if remove_dreamd_hooks(settings):
        _write_json(path, settings)
        result.changed.append(str(path))
    claude = shutil.which("claude")
    scope = "project" if project else "user"
    if claude and unregister_mcp:
        done = subprocess.run([claude, "mcp", "remove", "--scope", scope, SERVER_NAME],
                              capture_output=True, text=True, cwd=project or None)
        if done.returncode == 0:
            result.commands.append(f"claude mcp remove --scope {scope} {SERVER_NAME}")
    return result


# ---------------------------------------------------------------------- codex
def _toml_literal(text: str) -> str:
    if "'" in text:
        return json.dumps(text)
    return f"'{text}'"


_CODEX_BLOCK_RE = re.compile(r"(?ms)^\[mcp_servers\.dreamd\]\n.*?(?=^\[|\Z)")


def codex_dir(home: Path | None = None) -> Path:
    env = os.environ.get("CODEX_HOME")
    if env and home is None:
        return Path(env)
    return (home or Path.home()) / ".codex"


def install_codex(*, home: Path | None = None, instructions: bool = True) -> InstallResult:
    result = InstallResult("codex")
    path = codex_dir(home) / "config.toml"
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    spec = mcp_server_spec()
    args = ", ".join(_toml_literal(a) for a in spec["args"])
    block = f"[mcp_servers.dreamd]\ncommand = {_toml_literal(spec['command'])}\nargs = [{args}]\n"
    cleaned = _CODEX_BLOCK_RE.sub("", existing).rstrip()
    updated = (cleaned + "\n\n" if cleaned else "") + block
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    path.write_text(updated, encoding="utf-8")
    result.changed.append(str(path))
    if instructions and _add_instructions(codex_dir(home) / "AGENTS.md"):
        result.changed.append(str(codex_dir(home) / "AGENTS.md"))
    result.notes.append("Codex has no capture hooks, so it logs work through the record_outcome tool.")
    return result


def uninstall_codex(*, home: Path | None = None) -> InstallResult:
    result = InstallResult("codex")
    path = codex_dir(home) / "config.toml"
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        cleaned = _CODEX_BLOCK_RE.sub("", existing)
        if cleaned != existing:
            path.write_text(cleaned.rstrip() + "\n", encoding="utf-8")
            result.changed.append(str(path))
    if _remove_instructions(codex_dir(home) / "AGENTS.md"):
        result.changed.append(str(codex_dir(home) / "AGENTS.md"))
    return result


# ---------------------------------------------------------------------- cursor / gemini cli
def _install_mcp_json(target: str, path: Path, instructions_file: Path | None) -> InstallResult:
    result = InstallResult(target)
    data = _read_json(path)
    servers = data.setdefault("mcpServers", {})
    servers[SERVER_NAME] = mcp_server_spec()
    _write_json(path, data)
    result.changed.append(str(path))
    if instructions_file and _add_instructions(instructions_file):
        result.changed.append(str(instructions_file))
    return result


def _uninstall_mcp_json(target: str, path: Path, instructions_file: Path | None) -> InstallResult:
    result = InstallResult(target)
    data = _read_json(path)
    servers = data.get("mcpServers") or {}
    if SERVER_NAME in servers:
        del servers[SERVER_NAME]
        _write_json(path, data)
        result.changed.append(str(path))
    if instructions_file and _remove_instructions(instructions_file):
        result.changed.append(str(instructions_file))
    return result


def install_cursor(*, home: Path | None = None) -> InstallResult:
    result = _install_mcp_json("cursor", (home or Path.home()) / ".cursor" / "mcp.json", None)
    result.notes.append(
        "Add the memory instructions from `dreamd install --print-instructions` to Cursor's User Rules."
    )
    return result


def uninstall_cursor(*, home: Path | None = None) -> InstallResult:
    return _uninstall_mcp_json("cursor", (home or Path.home()) / ".cursor" / "mcp.json", None)


def install_gemini_cli(*, home: Path | None = None) -> InstallResult:
    base = (home or Path.home()) / ".gemini"
    return _install_mcp_json("gemini-cli", base / "settings.json", base / "GEMINI.md")


def uninstall_gemini_cli(*, home: Path | None = None) -> InstallResult:
    base = (home or Path.home()) / ".gemini"
    return _uninstall_mcp_json("gemini-cli", base / "settings.json", base / "GEMINI.md")


# ---------------------------------------------------------------------- dispatch
def install(target: str, **kwargs: Any) -> InstallResult:
    target = target.lower()
    if target in ("claude", "claude-code"):
        return install_claude_code(**kwargs)
    if target == "codex":
        return install_codex(**_only(kwargs, "home"))
    if target == "cursor":
        return install_cursor(**_only(kwargs, "home"))
    if target in ("gemini", "gemini-cli"):
        return install_gemini_cli(**_only(kwargs, "home"))
    raise ValueError(f"unknown target {target!r}. Choose one of: {', '.join(TARGETS)}")


def uninstall(target: str, **kwargs: Any) -> InstallResult:
    target = target.lower()
    if target in ("claude", "claude-code"):
        return uninstall_claude_code(**_only(kwargs, "home", "project", "unregister_mcp"))
    if target == "codex":
        return uninstall_codex(**_only(kwargs, "home"))
    if target == "cursor":
        return uninstall_cursor(**_only(kwargs, "home"))
    if target in ("gemini", "gemini-cli"):
        return uninstall_gemini_cli(**_only(kwargs, "home"))
    raise ValueError(f"unknown target {target!r}. Choose one of: {', '.join(TARGETS)}")


def mcp_config_snippet() -> str:
    return json.dumps({"mcpServers": {SERVER_NAME: mcp_server_spec()}}, indent=2)


def _only(kwargs: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: v for k, v in kwargs.items() if k in keys}


def _quote(cmd: list[str]) -> str:
    return " ".join(f'"{c}"' if " " in c else c for c in cmd)
