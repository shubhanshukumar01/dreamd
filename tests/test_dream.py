from __future__ import annotations

from dreamd import Memory
from dreamd.dream.engine import WATERMARK_KEY
from dreamd.llm import LLMError


def seed_episodes(memory: Memory) -> list[int]:
    return [
        memory.record("Set up tests for the payments API", kind="prompt", session_id="s1", project="payments-api"),
        memory.record("Bash: npm test -> command not found: npm", kind="error", session_id="s1", project="payments-api"),
        memory.record("No, we use pnpm here, not npm.", kind="prompt", session_id="s1", project="payments-api"),
        memory.record("Bash: pnpm test -> 42 passed", kind="tool", session_id="s1", project="payments-api"),
    ]


def test_dream_applies_ops_writes_index_journal_and_watermark(memory: Memory, fake_llm) -> None:
    ids = seed_episodes(memory)
    llm = fake_llm([{
        "ops": [
            {"op": "add", "file": "preferences", "text": "Uses pnpm, never npm.", "sources": [ids[2], 999]},
            {"op": "add", "file": "projects/payments-api", "text": "Tests run with `pnpm test`.",
             "title": "Payments API", "description": "The payments service", "sources": [ids[3]]},
        ],
        "summary": "The user uses pnpm.",
    }])
    report = memory.dream(llm)

    assert report.counts == {"add": 2}
    assert report.episodes == 4 and report.first_episode == ids[0] and report.last_episode == ids[-1]
    assert report.summary == "The user uses pnpm."
    assert memory.storage.get_state(memory.user_id, WATERMARK_KEY) == str(ids[-1])
    prefs = memory.fs.load("preferences.md")
    assert prefs.entries[0].sources == [ids[2]]  # unknown source ids are dropped
    index = memory.profile()
    assert "Uses pnpm, never npm." in index and "Last dream:" in index
    assert report.journal_path and report.journal_path.exists()
    assert "ADD `preferences.md`" in report.journal_path.read_text(encoding="utf-8")
    assert memory.storage.dreams(memory.user_id)[0].summary == "The user uses pnpm."

    # The prompt carried the episodes and the project name.
    system, prompt = llm.calls[0]
    assert "OPERATIONS" in system
    assert "payments-api" in prompt and "pnpm" in prompt

    # Nothing new: no LLM call.
    again = memory.dream(llm)
    assert again.message == "Nothing new to dream about." and len(llm.calls) == 1


def test_second_dream_sees_existing_memory_and_updates_it(memory: Memory, fake_llm) -> None:
    memory.record("Reports use metric A", kind="note")
    memory.dream(fake_llm([{"ops": [{"op": "add", "file": "knowledge/reports", "text": "Reports use metric A."}]}]))
    entry = memory.fs.entries()[0]
    memory.record("The team switched reports to metric B", kind="prompt")
    llm = fake_llm([{"ops": [{"op": "update", "id": entry.id, "text": "Reports use metric B."}]}])
    report = memory.dream(llm)
    assert report.counts == {"update": 1}
    assert f"[{entry.id}] Reports use metric A." in llm.calls[0][1]
    assert memory.fs.entries()[0].text == "Reports use metric B."


def test_dry_run_changes_nothing(memory: Memory, fake_llm) -> None:
    seed_episodes(memory)
    report = memory.dream(fake_llm([{"ops": [{"op": "add", "file": "preferences", "text": "Uses pnpm."}]}]), dry_run=True)
    assert report.results[0].status == "planned"
    assert memory.fs.entries() == []
    assert memory.storage.get_state(memory.user_id, WATERMARK_KEY) is None
    assert report.journal_path is None


def test_llm_failure_keeps_watermark_for_retry(memory: Memory, fake_llm) -> None:
    seed_episodes(memory)
    report = memory.dream(fake_llm([LLMError("rate limited")]))
    assert report.errors == ["rate limited"]
    assert memory.storage.get_state(memory.user_id, WATERMARK_KEY) is None
    assert memory.pending() == 4


def test_invalid_json_is_retried_once(memory: Memory, fake_llm) -> None:
    seed_episodes(memory)
    llm = fake_llm(["I think we should add things!", '```json\n{"ops": [{"op": "add", "file": "preferences", "text": "Uses pnpm."}],}\n```'])
    report = memory.dream(llm)
    assert report.counts == {"add": 1}
    assert len(llm.calls) == 2


def test_episodes_are_batched(memory: Memory, fake_llm) -> None:
    for i in range(30):
        memory.record(f"episode {i} " + "x" * 600, kind="tool")
    memory.config.set("dream.batch_chars", 4000)
    llm = fake_llm()
    report = memory.dream(llm)
    assert len(llm.calls) > 1
    assert report.episodes == 30


def test_deep_dream_runs_without_new_episodes(memory: Memory, fake_llm) -> None:
    memory.remember("Docs live in /docs.", "knowledge/docs")
    memory.remember("Docs are written in MkDocs.", "knowledge/documentation")
    memory.dream(fake_llm())  # consume the remember() episodes
    llm = fake_llm([{"ops": [{"op": "merge", "files": ["knowledge/docs", "knowledge/documentation"], "target": "knowledge/docs"}]}])
    report = memory.dream(llm, deep=True)
    assert report.counts == {"merge": 1}
    assert [f.path for f in memory.files()] == ["knowledge/docs.md"]


def test_lock_prevents_parallel_dreams(memory: Memory, fake_llm) -> None:
    seed_episodes(memory)
    lock = memory.user_root / ".dream.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text("1")
    report = memory.dream(fake_llm())
    assert "already running" in report.message
    lock.unlink()
