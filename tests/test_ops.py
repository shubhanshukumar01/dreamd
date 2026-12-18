from __future__ import annotations

from pathlib import Path

from dreamd.dream.ops import DreamOp, OpApplier, parse_ops
from dreamd.memoryfs import MemoryEntry, MemoryFile, MemoryFS


def seeded(tmp_path: Path) -> MemoryFS:
    fs = MemoryFS(tmp_path)
    app = MemoryFile("projects/app.md", "App", "The app")
    app.entries += [
        MemoryEntry("w00001", "The web client uses React 19.", app.path),
        MemoryEntry("w00002", "The web client deploys to Vercel.", app.path),
        MemoryEntry("m00001", "The mobile client uses Expo.", app.path),
    ]
    fs.save(app)
    report = MemoryFile("knowledge/reporting.md", "Reporting")
    report.entries.append(MemoryEntry("r00001", "Weekly reports use metric A.", report.path))
    fs.save(report)
    return fs


def apply(fs: MemoryFS, *ops: DreamOp) -> list:
    applier = OpApplier(fs)
    results = [applier.apply(op) for op in ops]
    applier.flush()
    return results


def test_add_creates_file_and_skips_duplicates(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    r1, r2 = apply(
        fs,
        DreamOp("add", file="preferences", text="Prefers pnpm over npm.", sources=[3]),
        DreamOp("add", file="preferences.md", text="prefers pnpm over npm."),
    )
    assert r1.status == "applied" and r2.status == "skipped"
    prefs = fs.load("preferences.md")
    assert [e.text for e in prefs.entries] == ["Prefers pnpm over npm."]
    assert prefs.entries[0].sources == [3]


def test_update_and_delete(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    up, gone, missing = apply(
        fs,
        DreamOp("update", id="r00001", text="Weekly reports use metric B (the team moved off metric A).", sources=[8]),
        DreamOp("delete", id="w00002", reason="moved to Netlify"),
        DreamOp("delete", id="zzzzzz"),
    )
    assert up.ok and gone.ok and not missing.ok
    assert fs.find_entry("r00001")[1].text.startswith("Weekly reports use metric B")
    assert fs.find_entry("w00002") is None


def test_split_moves_entries_and_removes_source(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    (result,) = apply(
        fs,
        DreamOp(
            "split",
            file="projects/app.md",
            into=[
                {"file": "projects/app-web.md", "title": "App web", "ids": ["w00001", "w00002"]},
                {"file": "projects/app-mobile.md", "title": "App mobile", "ids": ["m00001"]},
            ],
        ),
    )
    assert result.ok, result.message
    assert fs.load("projects/app.md") is None
    assert len(fs.load("projects/app-web.md").entries) == 2
    assert [e.id for e in fs.load("projects/app-mobile.md").entries] == ["m00001"]


def test_split_keeping_source_leaves_unlisted_entries(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    (result,) = apply(
        fs,
        DreamOp("split", file="projects/app.md", into=[
            {"file": "projects/app.md", "ids": ["w00001"]},
            {"file": "projects/app-mobile.md", "title": "Mobile", "ids": ["m00001"]},
        ]),
    )
    assert result.ok
    assert {e.id for e in fs.load("projects/app.md").entries} == {"w00001", "w00002"}
    assert [e.id for e in fs.load("projects/app-mobile.md").entries] == ["m00001"]


def test_merge_combines_and_dedupes(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    extra = MemoryFile("knowledge/metrics.md", "Metrics")
    extra.entries += [
        MemoryEntry("x00001", "Weekly reports use metric A.", extra.path),
        MemoryEntry("x00002", "Dashboards refresh hourly.", extra.path),
    ]
    fs.save(extra)
    (result,) = apply(
        fs,
        DreamOp("merge", files=["knowledge/reporting.md", "knowledge/metrics.md"], target="knowledge/reporting.md",
                description="Reports and metrics"),
    )
    assert result.ok
    merged = fs.load("knowledge/reporting.md")
    assert [e.text for e in merged.entries] == ["Weekly reports use metric A.", "Dashboards refresh hourly."]
    assert merged.description == "Reports and metrics"
    assert fs.load("knowledge/metrics.md") is None


def test_invalid_ops_are_skipped_not_applied(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    results = apply(
        fs,
        DreamOp("add", file="", text="x"),
        DreamOp("add", file="knowledge/x", text="   "),
        DreamOp("split", file="projects/nope.md", into=[{"file": "a"}, {"file": "b"}]),
        DreamOp("merge", files=["knowledge/reporting.md"]),
        DreamOp("split", file="preferences.md", into=[{"file": "a"}, {"file": "b"}]),
    )
    assert all(not r.ok for r in results)


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    applier = OpApplier(fs, dry_run=True)
    result = applier.apply(DreamOp("delete", id="w00001"))
    applier.flush()
    assert result.status == "planned"
    assert fs.find_entry("w00001") is not None


def test_emptied_files_are_removed(tmp_path: Path) -> None:
    fs = seeded(tmp_path)
    apply(fs, DreamOp("delete", id="r00001"))
    assert fs.load("knowledge/reporting.md") is None


def test_parse_ops_is_forgiving() -> None:
    ops = parse_ops({
        "operations": [
            {"type": "ADD", "path": "projects/x", "memory": "fact", "sources": ["e12", "13"]},
            {"op": "update", "id": "[m:abc123]", "text": "t"},
            {"op": "merge", "files": "knowledge/a", "into": "knowledge/b"},
            {"op": "teleport"},
            "garbage",
        ]
    })
    assert [o.op for o in ops] == ["add", "update", "merge"]
    assert ops[0].file == "projects/x" and ops[0].text == "fact" and ops[0].sources == [12, 13]
    assert ops[1].id == "abc123"
    assert ops[2].files == ["knowledge/a"] and ops[2].target == "knowledge/b"
    assert parse_ops([{"op": "delete", "id": "abc123"}])[0].id == "abc123"
    assert parse_ops("nonsense") == []
