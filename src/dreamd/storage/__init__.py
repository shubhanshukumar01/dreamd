"""Storage backends for the episodic log."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import DreamRecord, SessionStats, Storage
from .sqlite import SQLiteStorage

if TYPE_CHECKING:  # pragma: no cover
    from ..config import Config

__all__ = ["Storage", "SQLiteStorage", "SessionStats", "DreamRecord", "open_storage"]


def open_storage(config: Config) -> Storage:
    backend = str(config.get("storage.backend") or "sqlite").lower()
    if backend == "sqlite":
        return SQLiteStorage(config.db_path)
    if backend in {"postgres", "postgresql"}:
        from .postgres import PostgresStorage

        url = config.get("storage.url")
        if not url:
            raise ValueError("storage.backend is 'postgres' but storage.url is empty")
        return PostgresStorage(url)
    raise ValueError(f"unknown storage backend: {backend!r} (use 'sqlite' or 'postgres')")
