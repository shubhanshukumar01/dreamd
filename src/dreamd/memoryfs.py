"""Derived memory: a small tree of plain markdown files.

Layout (per user)::

    memory/
        MEMORY.md              generated index, loaded at the start of every session
        preferences.md         how the user likes things done
        projects/<slug>.md     one file per project
        workflows/<slug>.md    procedures that worked
        knowledge/<slug>.md    facts about tools, environments, gotchas

Every topic file is human-readable markdown. Each memory is one bullet with a
hidden id so dreaming can update, delete, split and merge it precisely::

    ---
    title: Payments API
    description: Stack, commands and conventions for the payments service.
    updated: 2026-12-18
    ---

    # Payments API

    - Uses Postgres 16 with SQLAlchemy 2.0. <!-- m:7f3a2c src:41,57 u:2026-12-18 -->

You can edit these files by hand. Bullets you add without an id get one the
next time dreamd writes the file, and free text above the bullets is kept.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .text import bm25_rank, slugify, squash, truncate

INDEX = "MEMORY.md"
PREFERENCES = "preferences.md"
SECTIONS = ("projects", "workflows", "knowledge")
SECTION_TITLES = {"projects": "Projects", "workflows": "Workflows", "knowledge": "Knowledge"}
_SECTION_ALIASES = {
    "project": "projects",
    "projects": "projects",
    "workflow": "workflows",
    "workflows": "workflows",
    "procedures": "workflows",
    "howto": "workflows",
    "knowledge": "knowledge",
    "facts": "knowledge",
    "fact": "knowledge",
    "notes": "knowledge",
    "general": "knowledge",
    "tools": "knowledge",
    "environment": "knowledge",
}
MAX_ENTRY_CHARS = 500
INDEX_PREFERENCES_LIMIT = 20

_ENTRY_RE = re.compile(r"^\s*[-*]\s+(?P<body>.+?)\s*$")
_META_RE = re.compile(r"<!--\s*(?P<meta>.*?)\s*-->\s*$")
_ID_RE = re.compile(r"^[a-z0-9]{4,12}$")


def today() -> str:
    return date.today().isoformat()


@dataclass
class MemoryEntry:
    id: str
    text: str
    file: str
    sources: list[int] = field(default_factory=list)
    updated: str = field(default_factory=today)

    def render(self) -> str:
        meta = [f"m:{self.id}"]
        if self.sources:
            meta.append("src:" + ",".join(str(s) for s in self.sources[-12:]))
        meta.append(f"u:{self.updated}")
        return f"- {self.text} <!-- {' '.join(meta)} -->"


@dataclass
class MemoryFile:
    path: str
    title: str
    description: str = ""
    updated: str = field(default_factory=today)
    preamble: str = ""
    entries: list[MemoryEntry] = field(default_factory=list)

    @property
    def section(self) -> str:
        return "preferences" if self.path == PREFERENCES else self.path.split("/", 1)[0]

    def render(self) -> str:
        lines = ["---", f"title: {squash(self.title)}"]
        if self.description:
            lines.append(f"description: {squash(self.description)}")
        lines += [f"updated: {self.updated}", "---", "", f"# {squash(self.title)}", ""]
        if self.preamble.strip():
            lines += [self.preamble.strip(), ""]
        lines += [e.render() for e in self.entries]
        return "\n".join(lines).rstrip() + "\n"


def clean_entry_text(text: str) -> str:
    """One line, no comment markers, bounded length."""
    text = squash(str(text)).replace("<!--", "").replace("-->", "").strip()
    text = text.lstrip("-* ").strip()
    if len(text) > MAX_ENTRY_CHARS:
        text = text[: MAX_ENTRY_CHARS - 1].rstrip() + "…"
    return text


def normalize_path(raw: str) -> str | None:
    """Map whatever path a model produced to a safe topic path, or None.

    ``"Projects/Payments API"`` -> ``"projects/payments-api.md"``
    ``"preferences"``           -> ``"preferences.md"``
    ``"vitest"``                -> ``"knowledge/vitest.md"``
    """
    if not raw or not isinstance(raw, str):
        return None
    p = raw.strip().replace("\\", "/").lower()
    p = re.sub(r"^(\./)+", "", p).strip("/")
    if p.endswith(".md"):
        p = p[:-3]
    parts = [x for x in p.split("/") if x and x not in {".", ".."}]
    if not parts:
        return None
    if parts[0] in {"memory"} and len(parts) > 1:
        parts = parts[1:]
    if parts == ["preferences"] or parts == ["preference"]:
        return PREFERENCES
    if parts[0] in {"memory.md", "memory"} and len(parts) == 1:
        return None
    if len(parts) == 1:
        section, name = "knowledge", parts[0]
    else:
        section = _SECTION_ALIASES.get(parts[0], "")
        name = "-".join(parts[1:]) if section else "-".join(parts)
        if not section:
            section = "knowledge"
    if section == "preferences":
        return PREFERENCES
    return f"{section}/{slugify(name)}.md"


def _stable_id(path: str, text: str) -> str:
    return hashlib.sha1(f"{path}\n{text}".encode()).hexdigest()[:6]


class MemoryFS:
    """Read and write one user's derived memory folder."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    # ------------------------------------------------------------------ basics
    def ensure(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if not (self.root / INDEX).exists():
            self.write_index()

    def _abs(self, rel: str) -> Path:
        target = (self.root / rel).resolve()
        root = self.root.resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"path escapes the memory folder: {rel}")
        return target

    def list_paths(self) -> list[str]:
        if not self.root.exists():
            return []
        paths: list[str] = []
        if (self.root / PREFERENCES).exists():
            paths.append(PREFERENCES)
        for section in SECTIONS:
            folder = self.root / section
            if folder.is_dir():
                paths += sorted(f"{section}/{p.name}" for p in folder.glob("*.md"))
        return paths

    # ------------------------------------------------------------------ parsing
    def load(self, rel: str) -> MemoryFile | None:
        path = self._abs(rel)
        if not path.exists():
            return None
        return self.parse(rel, path.read_text(encoding="utf-8"))

    @staticmethod
    def parse(rel: str, text: str) -> MemoryFile:
        meta: dict[str, str] = {}
        body = text.replace("\r\n", "\n")
        if body.startswith("---\n"):
            end = body.find("\n---", 4)
            if end != -1:
                for line in body[4:end].splitlines():
                    if ":" in line:
                        key, _, value = line.partition(":")
                        meta[key.strip().lower()] = value.strip()
                body = body[end + 4 :]
        default_title = (
            "Preferences" if rel == PREFERENCES else Path(rel).stem.replace("-", " ").title()
        )
        mf = MemoryFile(
            path=rel,
            title=meta.get("title") or default_title,
            description=meta.get("description", ""),
            updated=meta.get("updated") or today(),
        )
        preamble: list[str] = []
        seen_ids: set[str] = set()
        for line in body.split("\n"):
            if line.startswith("# ") and not mf.entries and not any(p.strip() for p in preamble):
                continue  # the H1 title, regenerated on save
            match = _ENTRY_RE.match(line)
            if not match:
                if line.strip() or preamble:
                    preamble.append(line)
                continue
            body_text = match.group("body")
            entry_id, sources, updated = "", [], mf.updated
            meta_match = _META_RE.search(body_text)
            if meta_match:
                body_text = body_text[: meta_match.start()].rstrip()
                for token in meta_match.group("meta").split():
                    key, _, value = token.partition(":")
                    if key == "m" and _ID_RE.match(value):
                        entry_id = value
                    elif key == "src":
                        sources = [int(s) for s in value.split(",") if s.strip().isdigit()]
                    elif key == "u":
                        updated = value
            text = clean_entry_text(body_text)
            if not text:
                continue
            if not entry_id or entry_id in seen_ids:
                entry_id = _stable_id(rel, text)
            seen_ids.add(entry_id)
            mf.entries.append(MemoryEntry(entry_id, text, rel, sources, updated))
        mf.preamble = "\n".join(preamble).strip()
        return mf

    def load_all(self) -> list[MemoryFile]:
        files = []
        for rel in self.list_paths():
            mf = self.load(rel)
            if mf is not None:
                files.append(mf)
        return files

    # ------------------------------------------------------------------ writing
    def save(self, mf: MemoryFile) -> None:
        path = self._abs(mf.path)
        if mf.path == INDEX:
            raise ValueError("MEMORY.md is generated; write topic files instead")
        path.parent.mkdir(parents=True, exist_ok=True)
        for entry in mf.entries:
            entry.file = mf.path
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(mf.render(), encoding="utf-8", newline="\n")
        os.replace(tmp, path)

    def delete_file(self, rel: str) -> bool:
        path = self._abs(rel)
        if path.exists():
            path.unlink()
            return True
        return False

    def read(self, rel: str = INDEX) -> str:
        """Read a memory file as text (used by the MCP ``read_memory`` tool)."""
        rel = (rel or INDEX).strip().replace("\\", "/")
        if rel.lower() in {"memory.md", "index", ""}:
            rel = INDEX
        elif rel != INDEX:
            normalized = normalize_path(rel)
            if normalized is None:
                raise FileNotFoundError(rel)
            rel = normalized
        path = self._abs(rel)
        if not path.exists():
            raise FileNotFoundError(rel)
        return path.read_text(encoding="utf-8")

    # ------------------------------------------------------------------ entries
    def entries(self) -> list[MemoryEntry]:
        return [e for mf in self.load_all() for e in mf.entries]

    def find_entry(self, entry_id: str) -> tuple[MemoryFile, MemoryEntry] | None:
        entry_id = entry_id.strip().removeprefix("m:")
        for mf in self.load_all():
            for entry in mf.entries:
                if entry.id == entry_id:
                    return mf, entry
        return None

    def new_id(self, taken: set[str] | None = None) -> str:
        used = taken if taken is not None else {e.id for e in self.entries()}
        while True:
            candidate = secrets.token_hex(3)
            if candidate not in used:
                used.add(candidate)
                return candidate

    def search(self, query: str, limit: int = 8) -> list[MemoryEntry]:
        files = self.load_all()
        by_key = {}
        docs = []
        for mf in files:
            for entry in mf.entries:
                key = f"{mf.path}#{entry.id}"
                by_key[key] = entry
                docs.append((key, f"{entry.text} {mf.title}"))
        return [by_key[key] for key, _ in bm25_rank(query, docs, limit)]

    def stats(self) -> tuple[int, int]:
        files = self.load_all()
        return len(files), sum(len(f.entries) for f in files)

    # ------------------------------------------------------------------ index
    def render_index(self, last_dream: str | None = None) -> str:
        files = self.load_all()
        n_entries = sum(len(f.entries) for f in files)
        lines = [
            "# Memory",
            "",
            "_Maintained by [dreamd](https://github.com/shubhanshukumar01/dreamd). "
            "This index is regenerated after every dream: edit the linked files, not this one._",
        ]
        status = f"{n_entries} memories in {len(files)} files"
        if last_dream:
            status = f"Last dream: {last_dream} · {status}"
        lines += [f"_{status}_", ""]
        if not files:
            lines.append("No memories yet. dreamd fills this in after the first dream.")
            return "\n".join(lines) + "\n"

        prefs = next((f for f in files if f.path == PREFERENCES), None)
        if prefs and prefs.entries:
            lines += ["## Preferences", ""]
            for entry in prefs.entries[:INDEX_PREFERENCES_LIMIT]:
                lines.append(f"- {entry.text}")
            extra = len(prefs.entries) - INDEX_PREFERENCES_LIMIT
            if extra > 0:
                lines.append(f"- …and {extra} more in [preferences.md](preferences.md)")
            lines.append("")
        for section in SECTIONS:
            section_files = [f for f in files if f.section == section]
            if not section_files:
                continue
            lines += [f"## {SECTION_TITLES[section]}", ""]
            for mf in section_files:
                desc = f": {mf.description}" if mf.description else ""
                lines.append(f"- [{mf.title}]({mf.path}){desc} ({len(mf.entries)})")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def write_index(self, last_dream: str | None = None) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / INDEX
        if last_dream is None and path.exists():
            match = re.search(r"Last dream: ([0-9-]+ [0-9:]+)", path.read_text(encoding="utf-8"))
            last_dream = match.group(1) if match else None
        path.write_text(self.render_index(last_dream), encoding="utf-8", newline="\n")

    # ------------------------------------------------------------------ prompts
    def render_for_prompt(
        self, max_chars: int = 16000, focus: str = "", files: list[MemoryFile] | None = None
    ) -> str:
        """The current memory with entry ids, sized to fit a dreaming prompt."""
        files = self.load_all() if files is None else files
        if not files:
            return "(memory is empty)"

        def block(mf: MemoryFile) -> str:
            head = f"### {mf.path} | {mf.title}" + (f" | {mf.description}" if mf.description else "")
            body = "\n".join(f"- [{e.id}] {e.text}" for e in mf.entries) or "- (no entries)"
            return f"{head}\n{body}"

        order = list(files)
        if focus:
            ranking = bm25_rank(
                focus,
                [(mf.path, mf.title + " " + " ".join(e.text for e in mf.entries)) for mf in files],
                len(files),
            )
            rank = {path: i for i, (path, _) in enumerate(ranking)}
            order.sort(key=lambda mf: (mf.path != PREFERENCES, rank.get(mf.path, len(files))))
        parts: list[str] = []
        used = 0
        for mf in order:
            text = block(mf)
            if used + len(text) <= max_chars:
                parts.append(text)
                used += len(text) + 2
            else:
                stub = f"### {mf.path} | {mf.title} | ({len(mf.entries)} entries not shown)"
                parts.append(stub)
                used += len(stub) + 2
        return truncate("\n\n".join(parts), max_chars + 2000)


def format_timestamp(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else datetime.now().timestamp()).strftime(
        "%Y-%m-%d %H:%M"
    )
