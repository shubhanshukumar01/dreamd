from __future__ import annotations

from typing import Any

import pytest

from dreamd import Memory

pytest.importorskip("langchain_core")

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage  # noqa: E402

from dreamd.integrations.langchain import (  # noqa: E402
    DreamdCallbackHandler,
    dreamd_tools,
    last_human_text,
    with_memory,
)
from dreamd.llm import get_llm  # noqa: E402


class ToolFriendlyFakeModel(GenericFakeChatModel):
    """GenericFakeChatModel that accepts bind_tools, so agents can use it."""

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self


def test_callback_handler_records_a_run(memory: Memory) -> None:
    from langchain_core.tools import tool

    @tool
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    model = GenericFakeChatModel(messages=iter([AIMessage(content="The answer is 5.", usage_metadata={
        "input_tokens": 30, "output_tokens": 6, "total_tokens": 36})]))
    handler = DreamdCallbackHandler(memory, project="calc")
    model.invoke([HumanMessage(content="What is 2 + 3?")], config={"callbacks": [handler]})
    add.invoke({"a": 2, "b": 3}, config={"callbacks": [handler]})

    episodes = memory.storage.recent_episodes(memory.user_id, 10)
    kinds = [e.kind for e in episodes]
    assert kinds == ["prompt", "response", "tool"]
    assert episodes[0].content == "What is 2 + 3?" and episodes[0].project == "calc"
    assert episodes[2].content.startswith("add ") and episodes[2].content.endswith("-> 5")
    (session,) = memory.sessions()
    assert session.session_id == handler.session_id
    assert (session.input_tokens, session.output_tokens) == (30, 6)


def test_with_memory_merges_into_system_message(memory: Memory) -> None:
    memory.remember("The user's name is Ada.", "preferences")
    msgs = with_memory([SystemMessage(content="You are helpful."), HumanMessage(content="hi")], memory)
    assert len(msgs) == 2 and isinstance(msgs[0], SystemMessage)
    assert "You are helpful." in msgs[0].content and "Ada" in msgs[0].content
    assert isinstance(with_memory([HumanMessage(content="hi")], memory)[0], SystemMessage)
    assert last_human_text([HumanMessage(content="a"), AIMessage(content="b"), {"role": "user", "content": "c"}]) == "c"


def test_tools(memory: Memory) -> None:
    tools = {t.name: t for t in dreamd_tools(memory)}
    assert set(tools) == {"dreamd_memory_context", "dreamd_search_memory", "dreamd_recall", "dreamd_remember"}
    assert "Saved" in tools["dreamd_remember"].invoke({"fact": "Ship on Fridays is banned.", "topic": "workflows/release"})
    assert "Fridays" in tools["dreamd_search_memory"].invoke({"query": "ship fridays"})


def test_langchain_model_as_dream_llm(memory: Memory) -> None:
    model = GenericFakeChatModel(messages=iter([AIMessage(content='{"ops": [{"op": "add", "file": "preferences", "text": "Likes short answers."}]}')]))
    memory.record("keep answers short please", kind="prompt")
    report = memory.dream(get_llm(model))
    assert report.counts == {"add": 1}


def test_middleware_with_create_agent(memory: Memory) -> None:
    pytest.importorskip("langchain.agents")
    from langchain.agents import create_agent

    from dreamd.integrations.langchain import DreamdMiddleware

    memory.remember("The user prefers metric units.", "preferences")
    model = ToolFriendlyFakeModel(messages=iter([AIMessage(content="It is 20 degrees Celsius.")]))
    seen: list[str] = []
    original = model._generate

    def spy(messages, *args, **kwargs):
        seen.append(messages[0].content if messages and isinstance(messages[0], SystemMessage) else "")
        return original(messages, *args, **kwargs)

    object.__setattr__(model, "_generate", spy)
    agent = create_agent(model, tools=[], system_prompt="Be brief.", middleware=[DreamdMiddleware(memory, project="weather")])
    agent.invoke({"messages": [HumanMessage(content="How warm is it?")]})

    assert seen and "Be brief." in seen[0] and "metric units" in seen[0]
    kinds = [e.kind for e in memory.storage.recent_episodes(memory.user_id, 10) if e.source == "langchain"]
    assert kinds == ["prompt", "response"]
