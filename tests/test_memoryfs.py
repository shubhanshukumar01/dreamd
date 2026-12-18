from __future__ import annotations

from pathlib import Path

import pytest

from dreamd.memoryfs import PREFERENCES, MemoryEntry, MemoryFile, MemoryFS, normalize_path


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("preferences", PREFERENCES),
        ("preferences.md", PREFERENCES),
        ("Projects/Payments API", "projects/payments-api.md"),
        ("project/web-app.md", "projects/web-app.md"),
        ("workflows/release", "workflows/release.md"),
        ("vitest", "knowledge/vitest.md"),
        ("facts/docker", "knowledge/docker.md"),
        ("random/thing", "knowledge/random-thing.md"),
        ("../../etc/passwd", "knowledge/etc-passwd.md"),
        ("memory/projects/api.md", "projects/api.md"),
        ("MEMORY.md", None),
        ("", None),
    ],
)
def test_normalize_path(raw: str, expected: str | None) -> None:
    assert normalize_path(raw) == expected


def test_round_trip_keeps_ids_sources_and_preamble(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path)
    mf = MemoryFile("projects/api.md", "API", "The API service", preamble="Owned by the platform team.")
    mf.entries.append(MemoryEntry("a1b2c3", "Uses Postgres 16.", "projects/api.md", [4, 9]))
    fs.save(mf)
    loaded = fs.load("projects/api.md")
    assert loaded.title == "API" and loaded.description == "The API service"
    assert loaded.preamble == "Owned by the platform team."
    assert loaded.entries[0].id == "a1b2c3" and loaded.entries[0].sources == [4, 9]
    assert loaded.entries[0].text == "Uses Postgres 16."


def test_hand_written_bullets_get_stable_ids(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path)
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "docker.md").write_text("# Docker\n\n- Use buildx for multi-arch images\n", encoding="utf-8")
    first = fs.load("knowledge/docker.md").entries[0].id
    second = fs.load("knowledge/docker.md").entries[0].id
    assert first == second
    fs.save(fs.load("knowledge/docker.md"))
    assert fs.load("knowledge/docker.md").entries[0].id == first
    assert f"m:{first}" in (tmp_path / "knowledge" / "docker.md").read_text(encoding="utf-8")


def test_index_lists_preferences_and_files(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path)
    prefs = MemoryFile(PREFERENCES, "Preferences")
    prefs.entries.append(MemoryEntry("p00001", "Prefers pnpm over npm.", PREFERENCES))
    fs.save(prefs)
    proj = MemoryFile("projects/api.md", "API", "Payments service")
    proj.entries.append(MemoryEntry("p00002", "Uses FastAPI.", "projects/api.md"))
    fs.save(proj)
    fs.write_index(last_dream="2026-12-18 03:00")
    index = (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
    assert "Prefers pnpm over npm." in index
    assert "[API](projects/api.md): Payments service (1)" in index
    assert "Last dream: 2026-12-18 03:00" in index
    fs.write_index()  # keeps the last dream time
    assert "Last dream: 2026-12-18 03:00" in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")


def test_search_and_find(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path)
    mf = MemoryFile("knowledge/testing.md", "Testing")
    mf.entries += [
        MemoryEntry("t00001", "Run the API tests with pytest -x.", mf.path),
        MemoryEntry("t00002", "The web app uses Vitest.", mf.path),
    ]
    fs.save(mf)
    assert fs.search("vitest web")[0].id == "t00002"
    assert fs.find_entry("m:t00001")[1].text.startswith("Run the API")
    assert fs.find_entry("nope") is None


def test_paths_cannot_escape_the_memory_folder(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path / "mem")
    with pytest.raises(ValueError):
        fs.save(MemoryFile("../outside.md", "x"))
    with pytest.raises(FileNotFoundError):
        fs.read("projects/missing")


def test_render_for_prompt_respects_budget(tmp_path: Path) -> None:
    fs = MemoryFS(tmp_path)
    names = ["alpha", "bravo", "charlie", "delta", "echo"]
    for i, name in enumerate(names):
        mf = MemoryFile(f"knowledge/topic-{i}.md", f"Topic {name}")
        mf.entries += [MemoryEntry(f"k{i}{j:04d}", f"fact {j} about {name} " + "x" * 80, mf.path) for j in range(20)]
        fs.save(mf)
    text = fs.render_for_prompt(max_chars=3000, focus="delta")
    assert "entries not shown" in text
    assert text.index("knowledge/topic-3.md") < text.index("knowledge/topic-0.md")
