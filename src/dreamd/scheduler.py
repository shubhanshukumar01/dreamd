"""Nightly dreaming with the operating system's own scheduler.

* Windows: Task Scheduler (``schtasks``)
* macOS:   a launchd agent in ``~/Library/LaunchAgents``
* Linux:   a line in your crontab
"""

from __future__ import annotations

import platform
import plistlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TASK_NAME = "dreamd-nightly"
LAUNCHD_LABEL = "dev.dreamd.nightly"
CRON_MARK = "# dreamd-nightly"


@dataclass
class ScheduleAction:
    description: str
    commands: list[list[str]]
    files: dict[str, str]  # path -> content to write


def _python_for_background() -> str:
    """On Windows, pythonw.exe runs without flashing a console window."""
    exe = Path(sys.executable)
    if platform.system() == "Windows" and exe.name.lower() == "python.exe":
        windowless = exe.with_name("pythonw.exe")
        if windowless.exists():
            return str(windowless)
    return str(exe)


def _dream_command(user: str | None) -> list[str]:
    cmd = [_python_for_background(), "-m", "dreamd", "dream", "--quiet"]
    if user:
        cmd += ["--user", user]
    return cmd


def parse_time(value: str) -> tuple[int, int]:
    match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", value.strip())
    if not match:
        raise ValueError(f"invalid time {value!r}; use HH:MM, e.g. 03:00")
    return int(match.group(1)), int(match.group(2))


def plan_install(at: str = "03:00", user: str | None = None, system: str | None = None) -> ScheduleAction:
    hour, minute = parse_time(at)
    system = system or platform.system()
    cmd = _dream_command(user)
    if system == "Windows":
        tr = subprocess.list2cmdline(cmd)
        return ScheduleAction(
            f"Windows Task Scheduler task '{TASK_NAME}' daily at {hour:02d}:{minute:02d}",
            [["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", TASK_NAME, "/TR", tr, "/ST", f"{hour:02d}:{minute:02d}"]],
            {},
        )
    if system == "Darwin":
        plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
        plist = plistlib.dumps({
            "Label": LAUNCHD_LABEL,
            "ProgramArguments": cmd,
            "StartCalendarInterval": {"Hour": hour, "Minute": minute},
            "RunAtLoad": False,
        }).decode()
        return ScheduleAction(
            f"launchd agent '{LAUNCHD_LABEL}' daily at {hour:02d}:{minute:02d}",
            [["launchctl", "unload", str(plist_path)], ["launchctl", "load", str(plist_path)]],
            {str(plist_path): plist},
        )
    line = f"{minute} {hour} * * * {subprocess.list2cmdline(cmd)} {CRON_MARK}"
    return ScheduleAction(f"crontab entry daily at {hour:02d}:{minute:02d}", [["crontab", "-"]], {"crontab": line})


def install(at: str = "03:00", user: str | None = None) -> str:
    action = plan_install(at, user)
    system = platform.system()
    if system == "Linux" or (system not in ("Windows", "Darwin")):
        current = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        lines = [ln for ln in (current.stdout or "").splitlines() if CRON_MARK not in ln]
        lines.append(action.files["crontab"])
        subprocess.run(["crontab", "-"], input="\n".join(lines) + "\n", text=True, check=True)
        return action.description
    for path, content in action.files.items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(content, encoding="utf-8")
    for i, cmd in enumerate(action.commands):
        check = not (system == "Darwin" and i == 0)  # unloading a missing agent is fine
        subprocess.run(cmd, capture_output=True, text=True, check=check)
    return action.description


def uninstall() -> str:
    system = platform.system()
    if system == "Windows":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True, text=True)
        return f"Removed Task Scheduler task '{TASK_NAME}'"
    if system == "Darwin":
        plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCHD_LABEL}.plist"
        subprocess.run(["launchctl", "unload", str(plist_path)], capture_output=True, text=True)
        plist_path.unlink(missing_ok=True)
        return f"Removed launchd agent '{LAUNCHD_LABEL}'"
    current = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
    lines = [ln for ln in (current.stdout or "").splitlines() if CRON_MARK not in ln]
    subprocess.run(["crontab", "-"], input="\n".join(lines) + ("\n" if lines else ""), text=True, check=True)
    return "Removed the dreamd crontab entry"
