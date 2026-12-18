"""The ``dreamd`` command line."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__

EPILOG = """examples:
  dreamd init                         set up ~/.dreamd and pick a model
  dreamd install claude-code          capture Claude Code sessions automatically
  dreamd dream                        consolidate new episodes into memory
  dreamd dream --dry-run              preview what would change
  dreamd show                         print MEMORY.md
  dreamd stats                        is your agent getting faster?
  dreamd schedule --at 03:00          dream every night

docs: https://github.com/shubhanshukumar01/dreamd/tree/main/docs
"""

OP_STYLES = {"add": "green", "update": "cyan", "delete": "red", "split": "yellow", "merge": "yellow"}


# ---------------------------------------------------------------------- plumbing
def _console() -> Any:
    from rich.console import Console

    return Console(highlight=False)


def _memory(args: argparse.Namespace) -> Any:
    from .config import Config
    from .memory import Memory

    config = Config.load(getattr(args, "home", None))
    return Memory(user_id=getattr(args, "user", None), config=config)


def _fail(message: str, code: int = 1) -> int:
    _console().print(f"[red]Error:[/red] {message}")
    return code


# ---------------------------------------------------------------------- init / status
def detect_llm() -> tuple[str, str]:
    """Pick a sensible dreaming model from what is available on this machine."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic:claude-sonnet-5-5", "ANTHROPIC_API_KEY is set"
    if shutil.which("claude"):
        return "claude-cli", "Claude Code is installed, so dreaming can use your Claude Code login (no API key)"
    for env, provider in (
        ("OPENAI_API_KEY", "openai"), ("GEMINI_API_KEY", "gemini"), ("GOOGLE_API_KEY", "gemini"),
        ("XAI_API_KEY", "xai"), ("MISTRAL_API_KEY", "mistral"), ("GROQ_API_KEY", "groq"),
        ("DEEPSEEK_API_KEY", "deepseek"), ("OPENROUTER_API_KEY", "openrouter"),
    ):
        if os.environ.get(env):
            return provider, f"{env} is set (pick a model with `dreamd models {provider}`)"
    try:
        from .llm.ollama import OllamaLLM

        model = OllamaLLM().model
        return f"ollama:{model}", "Ollama is running locally"
    except Exception:
        pass
    return "anthropic:claude-sonnet-5-5", "default (set ANTHROPIC_API_KEY, or choose another provider)"


def cmd_init(args: argparse.Namespace) -> int:
    from .config import Config
    from .gitutil import ensure_repo
    from .llm import parse_spec
    from .memoryfs import MemoryFS

    console = _console()
    config = Config.load(args.home)
    if args.model:
        spec, reason = args.model, "chosen with --model"
    elif config.config_path.exists() and not args.force:
        spec, reason = config.model_spec, "kept from your existing config"
    else:
        spec, reason = detect_llm()
    provider, model = parse_spec(spec)
    config.set("llm.provider", provider)
    config.set("llm.model", model)
    if args.user:
        config.set("user_id", args.user)
    if args.no_git:
        config.set("dream.git", False)
    config.save()
    fs = MemoryFS(config.memory_dir())
    fs.ensure()
    git_ok = ensure_repo(fs.root) if config.get("dream.git", True) else False
    from .storage import open_storage

    open_storage(config).close()

    console.print(f"[bold]dreamd {__version__}[/bold] is ready.\n")
    console.print(f"  Home      {config.home}")
    console.print(f"  Memory    {fs.root}" + ("  (git)" if git_ok else ""))
    console.print(f"  Dreaming  [bold]{config.model_spec}[/bold]  [dim]{reason}[/dim]")
    if not model and provider not in ("claude-cli", "ollama"):
        console.print(f"\n  [yellow]Set a model:[/yellow] dreamd config set llm.model <name>   (see `dreamd models {provider}`)")
    console.print("\nNext:")
    console.print("  dreamd install claude-code     # or: codex, cursor, gemini-cli")
    console.print("  dreamd schedule --at 03:00     # dream every night")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    from .installers import claude_code_installed

    console = _console()
    with _memory(args) as mem:
        n_files, n_entries = mem.fs.stats()
        total = mem.storage.count_episodes(mem.user_id)
        last = mem.storage.get_state(mem.user_id, "last_dream") or "never"
        console.print(f"[bold]dreamd {__version__}[/bold]  user [bold]{mem.user_id}[/bold]")
        console.print(f"  Home            {mem.home}")
        console.print(f"  Episodes        {total} recorded, {mem.pending()} waiting for the next dream")
        console.print(f"  Memories        {n_entries} in {n_files} files")
        console.print(f"  Last dream      {last}")
        console.print(f"  Dreaming model  {mem.config.model_spec}")
        console.print(f"  Claude Code     {'connected' if claude_code_installed() else 'not connected (dreamd install claude-code)'}")
        if args.check:
            console.print("\nChecking the dreaming model...")
            try:
                llm = mem.get_llm()
                reply = llm.complete("Reply with the single word: ok", "ping", max_tokens=200)
                console.print(f"  [green]OK[/green] {llm.name} replied: {reply.strip()[:60]!r}")
            except Exception as exc:
                console.print(f"  [red]Failed:[/red] {exc}")
                return 1
    return 0


# ---------------------------------------------------------------------- integrations
def cmd_install(args: argparse.Namespace) -> int:
    from . import installers

    console = _console()
    if args.print_mcp:
        print(installers.mcp_config_snippet())
        return 0
    if args.print_instructions:
        print(installers.AGENT_INSTRUCTIONS)
        return 0
    if not args.target:
        return _fail(f"choose a target: {', '.join(installers.TARGETS)}")
    kwargs: dict[str, Any] = {}
    if args.project:
        kwargs["project"] = Path(args.project).resolve()
    if args.inject:
        kwargs["inject_on_prompt"] = True
    if args.no_mcp:
        kwargs["register_mcp"] = False
    try:
        result = installers.install(args.target, **kwargs)
    except (ValueError, RuntimeError) as exc:
        return _fail(str(exc))
    if args.inject:
        from .config import Config

        config = Config.load(args.home)
        config.set("capture.inject_on_prompt", True)
        config.save()
    console.print(f"[green]Connected dreamd to {result.target}.[/green]")
    for path in result.changed:
        console.print(f"  updated {path}")
    for cmd in result.commands:
        console.print(f"  ran     {cmd}")
    for note in result.notes:
        console.print(f"  [dim]{note}[/dim]")
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    from . import installers

    console = _console()
    kwargs: dict[str, Any] = {}
    if args.project:
        kwargs["project"] = Path(args.project).resolve()
    try:
        result = installers.uninstall(args.target, **kwargs)
    except (ValueError, RuntimeError) as exc:
        return _fail(str(exc))
    console.print(f"Disconnected dreamd from {result.target}.")
    for path in result.changed + result.commands:
        console.print(f"  {path}")
    console.print("[dim]Your memory in ~/.dreamd is untouched.[/dim]")
    return 0


# ---------------------------------------------------------------------- dreaming
def print_report(report: Any, console: Any) -> None:
    from .dream.engine import describe

    if report.message and not report.results:
        console.print(report.message)
    for r in report.applied:
        style = OP_STYLES.get(r.op.op, "white")
        label = r.op.op.upper().ljust(6)
        line = describe(r).split(" ", 1)[1] if " " in describe(r) else describe(r)
        console.print(f"[{style}]{label}[/{style}] {line}")
    for r in report.skipped:
        console.print(f"[dim]skip   {r.op.op}: {r.message}[/dim]")
    for err in report.errors:
        console.print(f"[red]error[/red]  {err}")
    if report.episodes or report.results:
        verb = "Would make" if report.dry_run else "Made"
        console.print(
            f"\n{verb} {report.counts_line()} from {report.episodes} episodes "
            f"in {report.finished - report.started:.1f}s with {report.model}."
        )
    if report.summary:
        console.print(f"[dim]{report.summary}[/dim]")
    if report.journal_path:
        console.print(f"[dim]Journal: {report.journal_path}[/dim]")


def cmd_dream(args: argparse.Namespace) -> int:
    console = _console()
    with _memory(args) as mem:
        try:
            llm = mem.get_llm(args.model)
        except Exception as exc:
            return _fail(str(exc))
        progress = None if (args.quiet or args.json) else (lambda msg: console.print(f"[dim]{msg}[/dim]"))
        report = mem.dream(llm, dry_run=args.dry_run, deep=args.deep, max_episodes=args.max, progress=progress)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    elif not args.quiet:
        print_report(report, console)
    return 1 if report.errors and not report.applied else 0


def cmd_journal(args: argparse.Namespace) -> int:
    from rich.markdown import Markdown

    console = _console()
    with _memory(args) as mem:
        paths = mem.journal(args.n)
    if not paths:
        console.print("No dreams yet. Run `dreamd dream`.")
        return 0
    for path in reversed(paths):
        console.print(Markdown(path.read_text(encoding="utf-8")))
        console.rule(style="dim")
    return 0


# ---------------------------------------------------------------------- reading
def cmd_show(args: argparse.Namespace) -> int:
    from rich.markdown import Markdown

    console = _console()
    with _memory(args) as mem:
        if args.files:
            for mf in mem.files():
                console.print(f"{mf.path:<40} {len(mf.entries):>4}  {mf.title}")
            console.print(f"[dim]{mem.memory_dir}[/dim]")
            return 0
        try:
            text = mem.read(args.path) if args.path else mem.profile()
        except FileNotFoundError:
            return _fail(f"no memory file {args.path!r} (try `dreamd show --files`)")
    if args.raw:
        print(text)
    else:
        import re

        console.print(Markdown(re.sub(r"\s*<!--.*?-->", "", text)))
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    with _memory(args) as mem:
        print(mem.context(args.query or None, project=args.project))
    return 0


def cmd_recall(args: argparse.Namespace) -> int:
    from .text import squash, truncate

    console = _console()
    with _memory(args) as mem:
        episodes = mem.recall(args.query, args.n)
    if not episodes:
        console.print("Nothing found.")
    for ep in episodes:
        where = f" {ep.project}" if ep.project else ""
        console.print(f"[dim]e{ep.id} {ep.when} {ep.kind}{where}[/dim]  {squash(truncate(ep.content, 300))}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    console = _console()
    with _memory(args) as mem:
        entries = mem.search(args.query, args.n)
    if not entries:
        console.print("No matching memories.")
    for e in entries:
        console.print(f"[dim]{e.id}[/dim]  {e.text}  [dim]{e.file}[/dim]")
    return 0


def cmd_log(args: argparse.Namespace) -> int:
    from .text import squash, truncate

    console = _console()
    with _memory(args) as mem:
        episodes = mem.storage.recent_episodes(mem.user_id, args.n)
    for ep in episodes:
        console.print(f"[dim]e{ep.id} {ep.when} {ep.source}/{ep.kind}[/dim]  {squash(truncate(ep.content, 200))}")
    if not episodes:
        console.print("The episodic log is empty.")
    return 0


# ---------------------------------------------------------------------- writing
def cmd_remember(args: argparse.Namespace) -> int:
    with _memory(args) as mem:
        try:
            entry = mem.remember(" ".join(args.text), args.topic, source="cli")
        except ValueError as exc:
            return _fail(str(exc))
    _console().print(f"Saved [dim]{entry.id}[/dim] to {entry.file}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    with _memory(args) as mem:
        episode_id = mem.record(" ".join(args.text), kind=args.kind, source="cli", project=args.project)
    _console().print(f"Recorded e{episode_id}")
    return 0


def cmd_forget(args: argparse.Namespace) -> int:
    with _memory(args) as mem:
        removed = mem.forget(args.id)
    if not removed:
        return _fail(f"no memory with id {args.id!r}")
    _console().print(f"Forgot: {removed.text}")
    return 0


def cmd_purge(args: argparse.Namespace) -> int:
    console = _console()
    with _memory(args) as mem:
        ids = list(args.ids or [])
        if args.query:
            ids += [ep.id for ep in mem.recall(args.query, 1000) if ep.id]
        ids = sorted(set(ids))
        if not ids:
            console.print("No matching episodes.")
            return 0
        if not args.yes:
            console.print(f"This permanently deletes {len(ids)} episodes from the log. Re-run with --yes to confirm.")
            return 1
        n = mem.purge_episodes(ids)
    console.print(f"Deleted {n} episodes.")
    return 0


# ---------------------------------------------------------------------- stats
def cmd_stats(args: argparse.Namespace) -> int:
    from rich.table import Table

    console = _console()
    with _memory(args) as mem:
        weeks = mem.weekly_stats(args.weeks)
        dreams = mem.storage.dreams(mem.user_id, 1000)
        n_files, n_entries = mem.fs.stats()
    if not weeks:
        console.print("No sessions recorded yet. Connect an agent with `dreamd install claude-code`.")
        return 0
    max_tpp = max((w.tokens_per_prompt for w in weeks), default=0) or 1
    table = Table(box=None, pad_edge=False)
    for col in ("Week", "Sessions", "Prompts", "Tool calls / prompt", "Tokens / prompt", ""):
        table.add_column(col, justify="right" if col not in ("Week", "") else "left")
    for w in weeks:
        bar = "█" * max(1, round(20 * w.tokens_per_prompt / max_tpp)) if w.tokens_per_prompt else ""
        table.add_row(
            w.week, str(w.sessions), str(w.prompts), f"{w.tools_per_prompt:.1f}",
            f"{w.tokens_per_prompt / 1000:.1f}k" if w.tokens_per_prompt else "-", bar,
        )
    console.print(table)
    console.print(f"\n{n_entries} memories in {n_files} files, {len(dreams)} dreams so far.")
    if len(weeks) >= 2 and weeks[0].tokens_per_prompt and weeks[-1].tokens_per_prompt:
        change = (weeks[-1].tokens_per_prompt - weeks[0].tokens_per_prompt) / weeks[0].tokens_per_prompt
        direction = "fewer" if change < 0 else "more"
        console.print(f"Tokens per prompt: {abs(change):.0%} {direction} than in {weeks[0].week}.")
    console.print("[dim]Tasks differ week to week, so treat this as a trend, not a benchmark.[/dim]")
    return 0


# ---------------------------------------------------------------------- schedule
def cmd_schedule(args: argparse.Namespace) -> int:
    from . import scheduler

    console = _console()
    try:
        if args.remove:
            console.print(scheduler.uninstall())
            return 0
        if args.dry_run:
            action = scheduler.plan_install(args.at, args.user)
            console.print(f"Would set up: {action.description}")
            for cmd in action.commands:
                console.print("  " + " ".join(cmd))
            for path, content in action.files.items():
                console.print(f"  write {path}:\n{content}")
            return 0
        description = scheduler.install(args.at, args.user)
    except Exception as exc:
        return _fail(str(exc))
    console.print(f"Scheduled: {description}. Remove with `dreamd schedule --remove`.")
    return 0


# ---------------------------------------------------------------------- config / models
def cmd_config(args: argparse.Namespace) -> int:
    from .config import Config, coerce_value, dump_toml

    config = Config.load(args.home)
    if args.action == "path":
        print(config.config_path)
    elif args.action == "show":
        print(dump_toml(config.data))
    elif args.action == "get":
        value = config.get(args.key)
        print(json.dumps(value) if not isinstance(value, str) else value)
    elif args.action == "set":
        if args.key == "llm.model" and args.value.split(":", 1)[0].strip().lower() in _providers():
            # "provider:model" (or a bare provider such as "claude-cli") sets both keys.
            from .llm import parse_spec

            provider, model = parse_spec(args.value)
            config.set("llm.provider", provider)
            config.set("llm.model", model)
        else:
            config.set(args.key, coerce_value(args.value))
        config.save()
        _console().print(f"Set {args.key} = {args.value}")
    return 0


def _providers() -> set[str]:
    from .llm import ALIASES, PROVIDERS

    return set(PROVIDERS) | set(ALIASES)


def cmd_models(args: argparse.Namespace) -> int:
    from .config import Config
    from .llm import get_llm, parse_spec

    config = Config.load(args.home)
    provider = parse_spec(args.provider or config.get("llm.provider") or "anthropic")[0]
    placeholder = {"ollama": "", "claude-cli": ""}.get(provider, "list-models")
    try:
        llm = get_llm(f"{provider}:{placeholder}" if placeholder else provider,
                      base_url=config.get("llm.base_url") if provider == config.get("llm.provider") else None)
        models = llm.list_models()
    except Exception as exc:
        return _fail(str(exc))
    for name in models:
        print(f"{provider}:{name}")
    return 0


def cmd_providers(args: argparse.Namespace) -> int:
    from rich.table import Table

    from .llm import PROVIDERS

    table = Table(box=None, pad_edge=False)
    table.add_column("Provider")
    table.add_column("Name")
    table.add_column("Credentials")
    for key, (label, creds) in PROVIDERS.items():
        table.add_row(key, label, creds)
    _console().print(table)
    return 0


# ---------------------------------------------------------------------- parser
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dreamd",
        description="Memory that dreams: episodic + derived memory for AI agents.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"dreamd {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--home", help="dreamd home directory (default ~/.dreamd or $DREAMD_HOME)")
    common.add_argument("--user", help="user id (default from config, or $DREAMD_USER)")
    sub = parser.add_subparsers(dest="command", metavar="<command>")

    def add(name: str, help_text: str, func: Any) -> argparse.ArgumentParser:
        p = sub.add_parser(name, help=help_text, description=help_text, parents=[common])
        p.set_defaults(func=func)
        return p

    p = add("init", "set up dreamd and choose a dreaming model", cmd_init)
    p.add_argument("--model", help='dreaming model as "provider:model", e.g. ollama:qwen3:8b')
    p.add_argument("--no-git", action="store_true", help="do not keep git history of the memory folder")
    p.add_argument("--force", action="store_true", help="re-detect the model even if a config exists")

    p = add("status", "show what dreamd knows and how it is connected", cmd_status)
    p.add_argument("--check", action="store_true", help="also send a test request to the dreaming model")

    p = add("install", "connect dreamd to an agent: claude-code, codex, cursor, gemini-cli", cmd_install)
    p.add_argument("target", nargs="?", help="claude-code | codex | cursor | gemini-cli")
    p.add_argument("--project", help="Claude Code only: install into this project instead of your user settings")
    p.add_argument("--inject", action="store_true", help="Claude Code only: add relevant memories to every prompt")
    p.add_argument("--no-mcp", action="store_true", help="Claude Code only: skip registering the MCP server")
    p.add_argument("--print-mcp", action="store_true", help="print an MCP config snippet for any client")
    p.add_argument("--print-instructions", action="store_true", help="print memory instructions for agent rules files")

    p = add("uninstall", "disconnect dreamd from an agent (memory is kept)", cmd_uninstall)
    p.add_argument("target", help="claude-code | codex | cursor | gemini-cli")
    p.add_argument("--project", help="Claude Code only: the project you installed into")

    p = add("dream", "consolidate new episodes into derived memory", cmd_dream)
    p.add_argument("--model", help='override the dreaming model, e.g. "openai:<model>"')
    p.add_argument("--dry-run", action="store_true", help="show what would change without writing")
    p.add_argument("--deep", action="store_true", help="also reorganise existing memory (merge, split, dedupe)")
    p.add_argument("--max", type=int, help="read at most this many new episodes")
    p.add_argument("--quiet", action="store_true", help="print nothing (for schedulers)")
    p.add_argument("--json", action="store_true", help="print the dream report as JSON")

    p = add("journal", "read what was learned in recent dreams", cmd_journal)
    p.add_argument("-n", type=int, default=3, help="how many dreams (default 3)")

    p = add("show", "print MEMORY.md or one memory file", cmd_show)
    p.add_argument("path", nargs="?", help="e.g. preferences or projects/my-app")
    p.add_argument("--files", action="store_true", help="list memory files instead")
    p.add_argument("--raw", action="store_true", help="print the markdown source")

    p = add("context", "print the context an agent would get for a task", cmd_context)
    p.add_argument("query", nargs="?", help="the task")
    p.add_argument("--project", help="project name")

    p = add("recall", "search past episodes", cmd_recall)
    p.add_argument("query")
    p.add_argument("-n", type=int, default=10)

    p = add("search", "search derived memories", cmd_search)
    p.add_argument("query")
    p.add_argument("-n", type=int, default=10)

    p = add("log", "show the most recent episodes", cmd_log)
    p.add_argument("-n", type=int, default=20)

    p = add("remember", "save a fact or preference right now", cmd_remember)
    p.add_argument("text", nargs="+")
    p.add_argument("--topic", help="e.g. preferences, projects/my-app, knowledge/docker")

    p = add("record", "add an episode by hand", cmd_record)
    p.add_argument("text", nargs="+")
    p.add_argument("--kind", default="note", help="prompt | response | tool | error | outcome | note")
    p.add_argument("--project")

    p = add("forget", "delete one memory by id", cmd_forget)
    p.add_argument("id")

    p = add("purge", "permanently delete episodes from the log", cmd_purge)
    p.add_argument("ids", nargs="*", type=int, help="episode ids")
    p.add_argument("--query", help="delete every episode matching this search")
    p.add_argument("--yes", action="store_true", help="confirm the deletion")

    p = add("stats", "the learning curve: prompts, tool calls and tokens per week", cmd_stats)
    p.add_argument("--weeks", type=int, default=8)

    p = add("schedule", "dream every night with your OS scheduler", cmd_schedule)
    p.add_argument("--at", default="03:00", help="time of day, HH:MM (default 03:00)")
    p.add_argument("--remove", action="store_true", help="remove the schedule")
    p.add_argument("--dry-run", action="store_true", help="show what would be set up")

    p = add("config", "read or change settings", cmd_config)
    p.add_argument("action", choices=["show", "path", "get", "set"])
    p.add_argument("key", nargs="?")
    p.add_argument("value", nargs="?")

    p = add("models", "list the models a provider offers", cmd_models)
    p.add_argument("provider", nargs="?", help="default: the configured provider")

    add("providers", "list supported LLM providers", cmd_providers)

    p = sub.add_parser("mcp", help="run the MCP server (stdio)", parents=[common])
    p.set_defaults(func=lambda a: _run_mcp(a))

    p = sub.add_parser("hook", help="internal: handle a Claude Code hook event")
    p.add_argument("event")
    return parser


def _run_mcp(args: argparse.Namespace) -> int:
    if args.home:
        os.environ["DREAMD_HOME"] = args.home
    if args.user:
        os.environ["DREAMD_USER"] = args.user
    from .mcp_server import run

    run()
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Fast path: hooks run on every tool call, so skip argparse and rich entirely.
    if len(argv) >= 2 and argv[0] == "hook":
        from .hooks.claude_code import main as hook_main

        return hook_main(argv[1])
    if sys.stdout is None:  # pythonw.exe (scheduled dreams on Windows)
        sys.stdout = open(os.devnull, "w")  # noqa: SIM115
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    if args.command == "config" and args.action in ("get", "set") and not args.key:
        return _fail("config get/set needs a key, e.g. dreamd config set llm.model claude-sonnet-5-5")
    if args.command == "config" and args.action == "set" and args.value is None:
        return _fail("config set needs a value")
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return 130
