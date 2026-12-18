from __future__ import annotations

from pathlib import Path

from dreamd.episodes import Episode
from dreamd.storage import DreamRecord, SQLiteStorage


def make(tmp_path: Path) -> SQLiteStorage:
    return SQLiteStorage(tmp_path / "t.db")


def test_add_and_read_episodes(tmp_path: Path) -> None:
    s = make(tmp_path)
    a = s.add_episode(Episode("ran pytest -x, 3 failures", kind="tool", user_id="u", project="api"))
    b = s.add_episode(Episode("switched test runner to vitest", kind="prompt", user_id="u"))
    s.add_episode(Episode("other user's note", user_id="v"))
    assert a < b
    assert [e.id for e in s.episodes_after("u", 0, 10)] == [a, b]
    assert [e.id for e in s.episodes_after("u", a, 10)] == [b]
    assert s.count_episodes("u") == 2
    assert s.count_episodes("u", a) == 1
    assert s.get_episode(a).project == "api"
    assert [e.id for e in s.recent_episodes("u", 1)] == [b]


def test_full_text_search_is_scoped_to_user_and_project(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.add_episode(Episode("Deploy failed: missing DATABASE_URL", user_id="u", project="api"))
    s.add_episode(Episode("Deploy succeeded after setting DATABASE_URL", user_id="u", project="web"))
    s.add_episode(Episode("Deploy notes", user_id="other"))
    hits = s.search_episodes("u", "deploy database_url", 10)
    assert len(hits) == 2
    assert all(h.user_id == "u" for h in hits)
    assert [h.project for h in s.search_episodes("u", "deploy", 10, project="web")] == ["web"]
    assert s.search_episodes("u", "the and of", 10) == []  # only stopwords


def test_search_survives_fts_syntax_characters(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.add_episode(Episode('error in "config.toml": NEAR (AND) OR *', user_id="u"))
    assert s.search_episodes("u", 'config.toml" OR NEAR(', 5)


def test_delete_episodes_removes_from_search(tmp_path: Path) -> None:
    s = make(tmp_path)
    eid = s.add_episode(Episode("secret project codename bluebird", user_id="u"))
    assert s.search_episodes("u", "bluebird", 5)
    assert s.delete_episodes("u", [eid]) == 1
    assert s.search_episodes("u", "bluebird", 5) == []


def test_sessions_increment_and_replace_tokens(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.bump_session("s1", "u", source="claude-code", project="api", prompts=1)
    s.bump_session("s1", "u", tool_calls=1)
    s.bump_session("s1", "u", tool_calls=1, errors=1)
    s.bump_session("s1", "u", input_tokens=100, output_tokens=20)
    s.bump_session("s1", "u", input_tokens=150, output_tokens=30, ended=123.0)
    (session,) = s.sessions("u")
    assert (session.prompts, session.tool_calls, session.errors) == (1, 2, 1)
    assert (session.input_tokens, session.output_tokens, session.ended) == (150, 30, 123.0)
    assert session.project == "api"


def test_dreams_and_state(tmp_path: Path) -> None:
    s = make(tmp_path)
    s.add_dream(DreamRecord("u", 1.0, "fake:test", 3, 1, 3, [{"op": "add"}], "learned things"))
    s.add_dream(DreamRecord("u", 2.0, "fake:test", 0, None, None, [], "", dry_run=True))
    dreams = s.dreams("u")
    assert len(dreams) == 1 and dreams[0].ops == [{"op": "add"}]
    assert s.get_state("u", "k") is None
    s.set_state("u", "k", "1")
    s.set_state("u", "k", "2")
    assert s.get_state("u", "k") == "2"
    assert "u" in s.users()
