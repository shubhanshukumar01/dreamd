from __future__ import annotations

from pathlib import Path

import pytest

from dreamd import Memory
from dreamd.redact import REDACTED, is_sensitive_path, redact


def test_record_redacts_and_truncates(memory: Memory) -> None:
    key = "sk-ant-" + "a" * 40
    eid = memory.record(f"export ANTHROPIC_API_KEY={key} and run", kind="tool")
    stored = memory.storage.get_episode(eid).content
    assert key not in stored and REDACTED in stored
    long_id = memory.record("y" * 10_000)
    assert len(memory.storage.get_episode(long_id).content) < 2100
    assert memory.record("   ") == 0


def test_record_counts_sessions(memory: Memory) -> None:
    memory.record("do it", kind="prompt", session_id="s")
    memory.record("ls", kind="tool", session_id="s")
    memory.record("boom", kind="error", session_id="s")
    (s,) = memory.sessions()
    assert (s.prompts, s.tool_calls, s.errors) == (1, 2, 1)


def test_remember_and_forget(memory: Memory) -> None:
    entry = memory.remember("Prefers tabs over spaces.", "preferences")
    assert entry.file == "preferences.md"
    assert "Prefers tabs over spaces." in memory.profile()
    assert memory.remember("prefers tabs over spaces.", "preferences").id == entry.id  # no duplicate
    assert memory.forget(entry.id).text == "Prefers tabs over spaces."
    assert memory.forget(entry.id) is None
    assert "Prefers tabs" not in memory.profile()
    with pytest.raises(ValueError):
        memory.remember("   ")


def test_context_combines_index_project_memories_and_episodes(memory: Memory) -> None:
    memory.remember("The API uses FastAPI and Postgres 16.", "projects/payments-api")
    memory.remember("Docker builds need buildx for arm64.", "knowledge/docker")
    memory.record("Fixed flaky docker build by pinning buildx", kind="outcome")
    ctx = memory.context("docker build failing", project="payments-api")
    assert "# Memory" in ctx
    assert "## Current project: Payments Api" in ctx
    assert "Docker builds need buildx" in ctx
    assert "## Related past activity" in ctx
    assert len(memory.context("docker", max_chars=200)) <= 260


def test_users_are_isolated(home: Path) -> None:
    alice = Memory(user_id="alice", home=home)
    bob = Memory(user_id="bob", home=home)
    alice.remember("Alice likes dark mode.", "preferences")
    alice.record("alice episode about invoices")
    assert bob.fs.entries() == []
    assert bob.recall("invoices") == []
    assert alice.memory_dir != bob.memory_dir
    assert "users" in str(alice.memory_dir)
    alice.close()
    bob.close()


def test_weekly_stats(memory: Memory) -> None:
    memory.record("q", kind="prompt", session_id="a")
    memory.record("t", kind="tool", session_id="a")
    memory.track_usage("a", input_tokens=1000, output_tokens=200)
    (week,) = memory.weekly_stats()
    assert week.prompts == 1 and week.tools_per_prompt == 1.0 and week.tokens_per_prompt == 1200


@pytest.mark.parametrize(
    "secret",
    [
        "sk-proj-" + "A1b2" * 10,
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "ghp_" + "x" * 36,
        "xai-" + "k" * 40,
        "AIza" + "B" * 35,
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ],
)
def test_redact_known_secrets(secret: str) -> None:
    assert secret not in redact(f"value: {secret} end")


def test_redact_key_values_urls_and_bearer() -> None:
    text = redact('password=hunter22 DB=postgres://admin:s3cretpw@db:5432/x Authorization: Bearer abcdefghijklmnop1234')
    assert "hunter22" not in text and "s3cretpw" not in text and "abcdefghijklmnop1234" not in text
    assert "postgres://admin:" in text
    assert redact("author: Ada Lovelace, max_tokens=4096") == "author: Ada Lovelace, max_tokens=4096"


def test_sensitive_paths() -> None:
    patterns = [".env", ".pem", "id_rsa", "credentials"]
    assert is_sensitive_path("/repo/.env", patterns)
    assert is_sensitive_path("C:\\repo\\.env.local", patterns)
    assert is_sensitive_path("/home/me/.ssh/id_rsa", patterns)
    assert is_sensitive_path("certs/server.pem", patterns)
    assert not is_sensitive_path("src/environment.py", patterns)
