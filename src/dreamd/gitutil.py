"""Optional git history for the memory folder, so `git log` shows what was learned when."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def git_available() -> bool:
    return shutil.which("git") is not None


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
    )


def ensure_repo(repo: Path) -> bool:
    if not git_available():
        return False
    repo.mkdir(parents=True, exist_ok=True)
    if (repo / ".git").exists():
        return True
    result = _git(repo, "init", "-q")
    if result.returncode != 0:
        return False
    (repo / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
    return True


def commit_all(repo: Path, message: str) -> bool:
    """Commit every change in the memory folder. Returns True if a commit was made."""
    if not ensure_repo(repo):
        return False
    _git(repo, "add", "-A")
    if _git(repo, "diff", "--cached", "--quiet").returncode == 0:
        return False  # nothing to commit
    result = _git(
        repo,
        "-c", "user.name=dreamd",
        "-c", "user.email=dreamd@localhost",
        "commit", "-q", "-m", message,
    )
    return result.returncode == 0
