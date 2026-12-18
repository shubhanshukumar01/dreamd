"""dreamd in 30 lines: record, dream, read.

Run:  python examples/quickstart.py
Needs a dreaming model. The default below is local Ollama; change MODEL to any
"provider:model" (see docs/providers.md), e.g. "anthropic:claude-sonnet-5-5".
"""

from dreamd import Memory

MODEL = "ollama"  # uses your first local Ollama model

memory = Memory(home="./.dreamd-demo")  # keep the demo out of ~/.dreamd

# 1. Record what happens while your agent works (normally done by hooks/callbacks).
memory.record("Set up CI for the invoices service", kind="prompt", project="invoices")
memory.record("Bash: npm ci -> npm ERR! lockfile is pnpm-lock.yaml", kind="error", project="invoices")
memory.record("Use pnpm, we never use npm in this company.", kind="prompt", project="invoices")
memory.record("Bash: pnpm install --frozen-lockfile -> done in 14s", kind="tool", project="invoices")
memory.record("CI is green on GitHub Actions with pnpm and Node 22.", kind="outcome", project="invoices")

# 2. Dream: turn episodes into derived memory.
report = memory.dream(MODEL)
print(f"Dream: {report.counts_line()}")
for change in report.applied:
    print(" ", change.op.op.upper(), change.op.file, "-", change.op.text or change.message)

# 3. Next time, give your agent this before it starts.
print("\n" + memory.context("set up CI for a new service", project="invoices"))
