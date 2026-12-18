"""The five atomic dream operations and how they are applied.

Dreaming never rewrites memory wholesale. The model proposes a list of small,
auditable operations and this module validates and applies them one by one:

=========  ==============================================================
``add``    add a new memory to a topic file (creating the file if needed)
``update`` rewrite an existing memory, e.g. "metric A" -> "metric B"
``delete`` remove a memory that is stale, wrong or no longer useful
``split``  break one topic file into several (project A -> A1, A2)
``merge``  fold several topic files into one (auth-v1 + auth-v2 -> auth)
=========  ==============================================================

Invalid operations (unknown ids, unsafe paths, empty text) are skipped and
reported, never applied.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from ..memoryfs import (
    PREFERENCES,
    MemoryEntry,
    MemoryFile,
    MemoryFS,
    clean_entry_text,
    normalize_path,
    today,
)
from ..text import slugify

OP_TYPES = ("add", "update", "delete", "split", "merge")


@dataclass
class DreamOp:
    op: str
    file: str | None = None
    id: str | None = None
    text: str | None = None
    title: str | None = None
    description: str | None = None
    sources: list[int] = field(default_factory=list)
    reason: str = ""
    into: list[dict[str, Any]] = field(default_factory=list)  # split targets
    files: list[str] = field(default_factory=list)  # merge sources
    target: str | None = None  # merge target

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v not in (None, "", [], {})}


@dataclass
class AppliedOp:
    op: DreamOp
    status: str  # "applied" | "skipped" | "planned"
    message: str

    @property
    def ok(self) -> bool:
        return self.status in {"applied", "planned"}

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "message": self.message, **self.op.to_dict()}


def _as_int_list(value: Any) -> list[int]:
    if value is None:
        return []
    if isinstance(value, (int, str)):
        value = [value]
    out = []
    for item in value if isinstance(value, list) else []:
        text = str(item).strip().lower().lstrip("e#")
        if text.isdigit():
            out.append(int(text))
    return out


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value if v is not None] if isinstance(value, list) else []


def _clean_id(value: Any) -> str | None:
    if value is None:
        return None
    return str(value).strip().strip("[]").removeprefix("m:").strip() or None


def parse_ops(raw: Any) -> list[DreamOp]:
    """Turn the model's JSON (already decoded) into DreamOp objects.

    Accepts ``{"ops": [...]}`` or a bare list, and is forgiving about field
    names and casing because small local models are not always precise.
    """
    if isinstance(raw, dict):
        raw = raw.get("ops") or raw.get("operations") or []
    if not isinstance(raw, list):
        return []
    ops: list[DreamOp] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("op") or item.get("type") or item.get("action") or "").strip().lower()
        if kind not in OP_TYPES:
            continue
        into = item.get("into")
        target = item.get("target")
        if kind == "merge" and isinstance(into, str) and not target:
            target, into = into, []
        ops.append(
            DreamOp(
                op=kind,
                file=item.get("file") or item.get("path") or item.get("topic"),
                id=_clean_id(item.get("id") or item.get("entry_id")),
                text=item.get("text") or item.get("memory") or item.get("content"),
                title=item.get("title"),
                description=item.get("description"),
                sources=_as_int_list(item.get("sources") or item.get("source")),
                reason=str(item.get("reason") or ""),
                into=[t for t in (into or []) if isinstance(t, dict)] if kind == "split" else [],
                files=_as_str_list(item.get("files")),
                target=target,
            )
        )
    return ops


class OpApplier:
    """Applies operations to a MemoryFS, tracking ids across the whole batch."""

    def __init__(self, fs: MemoryFS, *, dry_run: bool = False) -> None:
        self.fs = fs
        self.dry_run = dry_run
        self.files: dict[str, MemoryFile] = {mf.path: mf for mf in fs.load_all()}
        self.deleted_files: set[str] = set()
        self.ids: set[str] = {e.id for mf in self.files.values() for e in mf.entries}
        self.changed: set[str] = set()

    # ------------------------------------------------------------------ helpers
    def _locate(self, entry_id: str) -> tuple[MemoryFile, MemoryEntry] | None:
        for mf in self.files.values():
            for entry in mf.entries:
                if entry.id == entry_id:
                    return mf, entry
        return None

    def _get_or_create(self, path: str, title: str | None, description: str | None) -> MemoryFile:
        mf = self.files.get(path)
        if mf is None:
            slug = path.rsplit("/", 1)[-1][:-3]
            default_title = "Preferences" if path == PREFERENCES else slug.replace("-", " ").title()
            chosen = (title or "").strip()
            if path == PREFERENCES or (
                path.startswith("projects/") and chosen and not (set(slug.split("-")) & set(slugify(chosen).split("-")))
            ):
                # A project file is named after the project, not after its first memory.
                chosen = default_title
            mf = MemoryFile(path=path, title=chosen or default_title, description=(description or "").strip())
            self.files[path] = mf
            self.deleted_files.discard(path)
        else:
            if description and not mf.description:
                mf.description = description.strip()
        return mf

    def _touch(self, mf: MemoryFile) -> None:
        mf.updated = today()
        self.changed.add(mf.path)

    def _result(self, op: DreamOp, message: str) -> AppliedOp:
        return AppliedOp(op, "planned" if self.dry_run else "applied", message)

    # ------------------------------------------------------------------ ops
    def apply(self, op: DreamOp) -> AppliedOp:
        handler = getattr(self, f"_apply_{op.op}", None)
        if handler is None:
            return AppliedOp(op, "skipped", f"unknown operation {op.op!r}")
        try:
            return handler(op)
        except Exception as exc:  # defensive: one bad op must not stop a dream
            return AppliedOp(op, "skipped", f"error: {exc}")

    def _apply_add(self, op: DreamOp) -> AppliedOp:
        path = normalize_path(op.file or "")
        text = clean_entry_text(op.text or "")
        if not path:
            return AppliedOp(op, "skipped", f"invalid file {op.file!r}")
        if not text:
            return AppliedOp(op, "skipped", "empty text")
        mf = self._get_or_create(path, op.title, op.description)
        if any(e.text.lower() == text.lower() for e in mf.entries):
            return AppliedOp(op, "skipped", "duplicate of an existing memory")
        entry = MemoryEntry(self.fs.new_id(self.ids), text, path, op.sources)
        mf.entries.append(entry)
        self._touch(mf)
        op.file, op.text, op.id = path, text, entry.id
        return self._result(op, f"added to {path}")

    def _apply_update(self, op: DreamOp) -> AppliedOp:
        found = self._locate(op.id or "")
        text = clean_entry_text(op.text or "")
        if not found:
            return AppliedOp(op, "skipped", f"no memory with id {op.id!r}")
        if not text:
            return AppliedOp(op, "skipped", "empty text")
        mf, entry = found
        old = entry.text
        if old == text:
            return AppliedOp(op, "skipped", "text unchanged")
        entry.text = text
        entry.updated = today()
        entry.sources = list(dict.fromkeys(entry.sources + op.sources))
        self._touch(mf)
        op.file, op.text = mf.path, text
        return self._result(op, f'"{old}" -> "{text}"')

    def _apply_delete(self, op: DreamOp) -> AppliedOp:
        found = self._locate(op.id or "")
        if not found:
            return AppliedOp(op, "skipped", f"no memory with id {op.id!r}")
        mf, entry = found
        mf.entries = [e for e in mf.entries if e.id != entry.id]
        self._touch(mf)
        op.file, op.text = mf.path, entry.text
        return self._result(op, f'removed "{entry.text}" from {mf.path}')

    def _apply_split(self, op: DreamOp) -> AppliedOp:
        source_path = normalize_path(op.file or "")
        if not source_path or source_path not in self.files:
            return AppliedOp(op, "skipped", f"no file {op.file!r} to split")
        if source_path == PREFERENCES:
            return AppliedOp(op, "skipped", "preferences.md cannot be split")
        targets = []
        for target in op.into:
            path = normalize_path(str(target.get("file") or target.get("path") or ""))
            if not path or path == PREFERENCES:
                continue
            ids = [_clean_id(i) for i in _as_str_list(target.get("ids"))]
            targets.append((path, target.get("title"), target.get("description"), [i for i in ids if i]))
        if not any(path != source_path for path, *_ in targets):
            return AppliedOp(op, "skipped", "split needs at least one new target file")
        source = self.files[source_path]
        known = {e.id for e in source.entries}

        # Decide where every entry goes. Unlisted entries stay in the source
        # file if it is one of the targets, otherwise they go to the first target.
        placement: dict[str, str] = {}
        for path, _, _, ids in targets:
            for entry_id in ids:
                if entry_id in known:
                    placement.setdefault(entry_id, path)
        keeps_source = any(path == source_path for path, *_ in targets)
        fallback = source_path if keeps_source else targets[0][0]

        for path, title, description, _ in targets:
            if path != source_path:
                self._touch(self._get_or_create(path, title, description))
        remaining: list[MemoryEntry] = []
        for entry in source.entries:
            dest_path = placement.get(entry.id, fallback)
            if dest_path == source_path:
                remaining.append(entry)
            else:
                self.files[dest_path].entries.append(entry)

        if keeps_source:
            source.entries = remaining
            self._touch(source)
        else:
            del self.files[source_path]
            self.deleted_files.add(source_path)
            self.changed.discard(source_path)
        names = ", ".join(dict.fromkeys(path for path, *_ in targets))
        op.file = source_path
        return self._result(op, f"{source_path} -> {names}")

    def _apply_merge(self, op: DreamOp) -> AppliedOp:
        sources = [p for p in (normalize_path(f) for f in op.files) if p and p in self.files]
        target_path = normalize_path(op.target or "") or (sources[0] if sources else None)
        sources = list(dict.fromkeys(sources))
        if len(sources) < 2 and not (sources and target_path and target_path not in sources):
            return AppliedOp(op, "skipped", "merge needs at least two existing files")
        if not target_path or (target_path == PREFERENCES and any(s != PREFERENCES for s in sources)):
            return AppliedOp(op, "skipped", f"invalid merge target {op.target!r}")
        dest = self._get_or_create(target_path, op.title, op.description)
        if op.title:
            dest.title = op.title.strip()
        if op.description:
            dest.description = op.description.strip()
        seen = {e.text.lower() for e in dest.entries}
        for path in sources:
            if path == target_path:
                continue
            for entry in self.files[path].entries:
                if entry.text.lower() not in seen:
                    dest.entries.append(entry)
                    seen.add(entry.text.lower())
            del self.files[path]
            self.deleted_files.add(path)
            self.changed.discard(path)
        self._touch(dest)
        op.files, op.target = sources, target_path
        return self._result(op, f"{' + '.join(sources)} -> {target_path}")

    # ------------------------------------------------------------------ commit
    def flush(self) -> None:
        """Write changed files and remove files emptied or merged away."""
        if self.dry_run:
            return
        for path in sorted(self.deleted_files):
            self.fs.delete_file(path)
        for path in sorted(self.changed):
            mf = self.files.get(path)
            if mf is None:
                continue
            if not mf.entries and not mf.preamble:
                self.fs.delete_file(path)
                continue
            self.fs.save(mf)
