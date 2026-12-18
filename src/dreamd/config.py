"""Configuration: where dreamd keeps its data and how it behaves.

Everything lives under one home directory (``~/.dreamd`` by default, or
``$DREAMD_HOME``)::

    ~/.dreamd/
        config.toml      settings (this module)
        dreamd.db        episodic log, sessions and dream history (SQLite)
        memory/          derived memory for the default user (markdown, git)
        journal/         one markdown file per dream
        users/<id>/      the same memory/ and journal/ for other users

Environment variables override the file:

    DREAMD_HOME      home directory
    DREAMD_USER      user id (default: "default")
    DREAMD_MODEL     dreaming model as "provider:model"
    DREAMD_DISABLE   set to 1 to turn capture off (hooks exit immediately)
"""

from __future__ import annotations

import copy
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_USER = "default"

DEFAULTS: dict[str, Any] = {
    "user_id": DEFAULT_USER,
    "llm": {
        "provider": "anthropic",
        "model": "claude-sonnet-5-5",
        "base_url": "",
        "api_key_env": "",
        "max_tokens": 4096,
        "timeout": 180,
    },
    "dream": {
        "batch_chars": 24000,
        "max_episodes": 2000,
        "min_new_episodes": 1,
        "git": True,
        "auto_on_session_end": False,
        "auto_min_episodes": 40,
    },
    "capture": {
        "enabled": True,
        "max_chars": 2000,
        "redact": True,
        "skip_tools": ["TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"],
        "skip_paths": [".env", ".pem", ".key", "id_rsa", "id_ed25519", "credentials", "secrets"],
        "inject_on_prompt": False,
        "inject_limit": 3,
    },
    "recall": {
        "max_chars": 6000,
        "episodes": 5,
        "entries": 8,
    },
    "storage": {
        "backend": "sqlite",
        "url": "",
    },
}


def default_home() -> Path:
    env = os.environ.get("DREAMD_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".dreamd"


def capture_disabled() -> bool:
    return os.environ.get("DREAMD_DISABLE", "").strip().lower() in {"1", "true", "yes", "on"}


_USER_ID_RE = re.compile(r"[^A-Za-z0-9_.@-]+")


def safe_user_id(user_id: str) -> str:
    """User ids become folder names, so keep them to a safe character set."""
    cleaned = _USER_ID_RE.sub("-", user_id.strip()).strip(".-")
    if not cleaned:
        raise ValueError(f"invalid user id: {user_id!r}")
    return cleaned[:80]


@dataclass
class Config:
    home: Path
    data: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, home: str | Path | None = None) -> Config:
        home_path = Path(home).expanduser() if home else default_home()
        data = copy.deepcopy(DEFAULTS)
        path = home_path / "config.toml"
        if path.exists():
            with path.open("rb") as fh:
                _deep_merge(data, tomllib.load(fh))
        cfg = cls(home=home_path, data=data)
        cfg._apply_env()
        return cfg

    def _apply_env(self) -> None:
        if os.environ.get("DREAMD_USER"):
            self.data["user_id"] = os.environ["DREAMD_USER"]
        model = os.environ.get("DREAMD_MODEL", "").strip()
        if model:
            provider, _, name = model.partition(":")
            self.data["llm"]["provider"] = provider.strip().lower()
            self.data["llm"]["model"] = name.strip()

    # ------------------------------------------------------------------ access
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
            if not isinstance(node, dict):
                raise KeyError(f"{dotted} is not a section")
        node[parts[-1]] = value

    @property
    def user_id(self) -> str:
        return safe_user_id(str(self.data.get("user_id") or DEFAULT_USER))

    @property
    def model_spec(self) -> str:
        provider = self.get("llm.provider") or "anthropic"
        model = self.get("llm.model") or ""
        return f"{provider}:{model}" if model else provider

    # ------------------------------------------------------------------ paths
    @property
    def config_path(self) -> Path:
        return self.home / "config.toml"

    @property
    def db_path(self) -> Path:
        return self.home / "dreamd.db"

    def user_root(self, user_id: str | None = None) -> Path:
        uid = safe_user_id(user_id or self.user_id)
        if uid == DEFAULT_USER:
            return self.home
        return self.home / "users" / uid

    def memory_dir(self, user_id: str | None = None) -> Path:
        return self.user_root(user_id) / "memory"

    def journal_dir(self, user_id: str | None = None) -> Path:
        return self.user_root(user_id) / "journal"

    # ------------------------------------------------------------------ saving
    def save(self) -> Path:
        self.home.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(dump_toml(self.data), encoding="utf-8", newline="\n")
        return self.config_path


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def coerce_value(raw: str) -> Any:
    """Turn a CLI string into the TOML type it most likely means."""
    lowered = raw.strip().lower()
    if lowered in {"true", "yes", "on"}:
        return True
    if lowered in {"false", "no", "off"}:
        return False
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        return [item.strip().strip("'\"") for item in inner.split(",") if item.strip()]
    return raw


# ---------------------------------------------------------------------- TOML out
def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{text}"'


def dump_toml(data: dict[str, Any]) -> str:
    """Write the small subset of TOML dreamd needs (flat tables of scalars/lists)."""
    lines = ["# dreamd configuration. Docs: https://github.com/shubhanshukumar01/dreamd/blob/main/docs/configuration.md", ""]
    for key, value in data.items():
        if not isinstance(value, dict):
            lines.append(f"{key} = {_toml_value(value)}")
    for key, value in data.items():
        if isinstance(value, dict):
            lines.append("")
            lines.append(f"[{key}]")
            for sub_key, sub_value in value.items():
                if isinstance(sub_value, dict):
                    continue
                lines.append(f"{sub_key} = {_toml_value(sub_value)}")
    return "\n".join(lines) + "\n"
