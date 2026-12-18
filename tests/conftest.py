from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from dreamd import Memory
from dreamd.config import Config
from dreamd.llm.base import LLM


class FakeLLM(LLM):
    """Returns scripted replies and remembers every prompt it saw."""

    provider = "fake"

    def __init__(self, replies: list[Any] | None = None, model: str = "test") -> None:
        self.model = model
        self.replies = list(replies or [])
        self.calls: list[tuple[str, str]] = []

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        self.calls.append((system, prompt))
        if not self.replies:
            return json.dumps({"ops": [], "summary": ""})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("DREAMD_HOME", "DREAMD_USER", "DREAMD_MODEL", "DREAMD_DISABLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DREAMD_HOME", str(tmp_path / "dreamd-home"))


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "dreamd-home"


@pytest.fixture
def memory(home: Path) -> Iterator[Memory]:
    config = Config.load(home)
    config.set("dream.git", False)
    mem = Memory(config=config)
    yield mem
    mem.close()


@pytest.fixture
def fake_llm() -> type[FakeLLM]:
    return FakeLLM
