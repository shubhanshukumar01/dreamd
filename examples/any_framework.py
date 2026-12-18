"""Use dreamd from any agent loop: three calls are all it takes.

1. memory.context(task)   before the agent starts
2. memory.record(...)     while it works
3. memory.dream(model)    later, in the background
"""

from dreamd import Memory

memory = Memory(user_id="customer-42")


def run_agent(task: str) -> str:
    """Stand-in for your own agent: CrewAI, OpenAI Agents SDK, Pydantic AI, a raw loop..."""
    context = memory.context(task)            # 1. what we already know
    system_prompt = f"You are a support agent.\n\n{context}"
    session = "ticket-1001"

    memory.record(task, kind="prompt", session_id=session)
    answer = f"(model reply to: {task}, using {len(system_prompt)} chars of context)"
    memory.record("lookup_order(order_id=881) -> shipped 2026-12-10", kind="tool", session_id=session)
    memory.record(answer, kind="response", session_id=session)
    memory.record("Resolved: customer wanted a delivery date; prefers email updates.", kind="outcome",
                  session_id=session)
    return answer


if __name__ == "__main__":
    print(run_agent("Where is my order 881?"))
    print(f"{memory.pending()} episodes waiting for the next dream.")
    # 3. e.g. from a nightly cron job:  memory.dream("anthropic:claude-sonnet-5-5")
