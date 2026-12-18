"""LangChain and LangGraph integration.

Install with ``pip install "dreamd[langgraph]"``. Four building blocks:

``DreamdCallbackHandler``
    Captures prompts, model replies, tool calls, errors and token usage from
    any LangChain/LangGraph run. Pass it in ``config={"callbacks": [...]}``.

``dreamd_tools(memory)``
    LangChain tools so the agent can recall and remember on its own.

``memory_system_message(memory, query)`` / ``with_memory(messages, memory)``
    Inject memory into the prompt inside any LangGraph node.

``DreamdMiddleware(memory)``
    One-line memory for ``langchain.agents.create_agent``: injects context
    before each model call and captures everything that happens.
"""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING, Any

from ..text import truncate

try:
    from langchain_core.callbacks import BaseCallbackHandler
    from langchain_core.messages import BaseMessage, SystemMessage
except ImportError as exc:  # pragma: no cover - depends on extras
    raise ImportError(
        'The LangChain integration needs langchain-core: pip install "dreamd[langgraph]"'
    ) from exc

if TYPE_CHECKING:  # pragma: no cover
    from ..memory import Memory

SOURCE = "langchain"
CONTEXT_HEADER = (
    "Long-term memory (from dreamd: learned in earlier sessions, may be out of date):"
)

__all__ = [
    "DreamdCallbackHandler",
    "dreamd_tools",
    "memory_system_message",
    "with_memory",
    "last_human_text",
    "DreamdMiddleware",
]


# ---------------------------------------------------------------------- helpers
def content_text(content: Any) -> str:
    """Text of a message ``content`` that may be a string or a list of blocks."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") in (None, "text"):
                parts.append(str(block.get("text", "")))
        return "".join(parts)
    if hasattr(content, "content"):
        return content_text(content.content)
    return str(content)


def last_human_text(messages: list[Any]) -> str:
    """The most recent user message in a list of LangChain messages or dicts."""
    for message in reversed(messages or []):
        role = getattr(message, "type", None) or (message.get("role") if isinstance(message, dict) else None)
        if role in ("human", "user"):
            content = getattr(message, "content", None)
            if content is None and isinstance(message, dict):
                content = message.get("content")
            return content_text(content)
    return ""


def memory_system_message(
    memory: Memory, query: str | None = None, *, project: str | None = None, max_chars: int | None = None
) -> SystemMessage:
    """A ``SystemMessage`` holding everything memory knows about ``query``."""
    text = memory.context(query, project=project, max_chars=max_chars)
    return SystemMessage(content=f"{CONTEXT_HEADER}\n\n{text}")


def with_memory(
    messages: list[BaseMessage], memory: Memory, *, project: str | None = None, max_chars: int | None = None
) -> list[BaseMessage]:
    """Return ``messages`` with memory added to (or as) the system message.

    Use inside a LangGraph node right before calling the model::

        def agent(state):
            reply = llm.invoke(with_memory(state["messages"], memory))
            return {"messages": [reply]}
    """
    context = memory_system_message(memory, last_human_text(messages), project=project, max_chars=max_chars)
    if messages and isinstance(messages[0], SystemMessage):
        merged = SystemMessage(content=f"{content_text(messages[0].content)}\n\n{context.content}")
        return [merged, *messages[1:]]
    return [context, *messages]


def _usage(message: Any) -> tuple[int, int]:
    usage = getattr(message, "usage_metadata", None) or {}
    return int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)


# ---------------------------------------------------------------------- callbacks
class DreamdCallbackHandler(BaseCallbackHandler):
    """Records a LangChain/LangGraph run into dreamd's episodic memory.

    ::

        handler = DreamdCallbackHandler(memory, project="support-bot")
        graph.invoke(inputs, config={"callbacks": [handler]})

    One handler instance is one session. Create a new one per conversation
    (or pass ``session_id``) so the learning curve counts sessions correctly.
    """

    raise_error = False  # never break the agent because of memory

    def __init__(
        self,
        memory: Memory,
        *,
        session_id: str | None = None,
        project: str | None = None,
        source: str = SOURCE,
        record_prompts: bool = True,
        record_responses: bool = True,
        record_tools: bool = True,
    ) -> None:
        super().__init__()
        self.memory = memory
        self.session_id = session_id or f"lc-{uuid.uuid4().hex[:12]}"
        self.project = project
        self.source = source
        self.record_prompts = record_prompts
        self.record_responses = record_responses
        self.record_tools = record_tools
        self._last_prompt = ""
        self._tools: dict[Any, tuple[str, str]] = {}
        self._tokens_in = 0
        self._tokens_out = 0

    def _record(self, content: str, kind: str, **metadata: Any) -> None:
        self.memory.record(
            content, kind=kind, session_id=self.session_id, source=self.source,
            project=self.project, **metadata,
        )

    def _prompt(self, text: str) -> None:
        if self.record_prompts and text.strip() and text != self._last_prompt:
            self._last_prompt = text
            self._record(text, "prompt")

    # chat models
    def on_chat_model_start(self, serialized: dict[str, Any], messages: list[list[Any]], **kwargs: Any) -> None:
        if messages:
            self._prompt(last_human_text(messages[0]))

    # plain LLMs
    def on_llm_start(self, serialized: dict[str, Any], prompts: list[str], **kwargs: Any) -> None:
        if prompts:
            self._prompt(prompts[-1])

    def on_llm_end(self, response: Any, **kwargs: Any) -> None:
        generations = getattr(response, "generations", None) or []
        if not generations or not generations[0]:
            return
        generation = generations[0][0]
        message = getattr(generation, "message", None)
        text = getattr(generation, "text", "") or content_text(getattr(message, "content", ""))
        if self.record_responses and text.strip():
            self._record(text, "response", max_chars=1500)
        if message is not None:
            tokens_in, tokens_out = _usage(message)
            if tokens_in or tokens_out:
                self._tokens_in += tokens_in
                self._tokens_out += tokens_out
                self.memory.track_usage(
                    self.session_id, input_tokens=self._tokens_in, output_tokens=self._tokens_out,
                    source=self.source, project=self.project, ended=time.time(),
                )

    # tools
    def on_tool_start(self, serialized: dict[str, Any], input_str: str, *, run_id: Any = None,
                      inputs: dict[str, Any] | None = None, **kwargs: Any) -> None:
        name = (serialized or {}).get("name") or kwargs.get("name") or "tool"
        self._tools[run_id] = (str(name), str(inputs if inputs is not None else input_str))

    def on_tool_end(self, output: Any, *, run_id: Any = None, **kwargs: Any) -> None:
        name, args = self._tools.pop(run_id, (str(kwargs.get("name") or "tool"), ""))
        if self.record_tools and not name.startswith("dreamd_"):
            result = truncate(content_text(output), 600)
            self._record(f"{name} {truncate(args, 300)} -> {result}", "tool", tool=name)

    def on_tool_error(self, error: BaseException, *, run_id: Any = None, **kwargs: Any) -> None:
        name, args = self._tools.pop(run_id, (str(kwargs.get("name") or "tool"), ""))
        if self.record_tools:
            self._record(f"{name} {truncate(args, 300)} -> {type(error).__name__}: {error}", "error", tool=name)


# ---------------------------------------------------------------------- tools
def dreamd_tools(memory: Memory, *, project: str | None = None) -> list[Any]:
    """LangChain tools for recall and remembering. Bind them to your model or agent."""
    from langchain_core.tools import StructuredTool

    def dreamd_memory_context(task: str) -> str:
        """Everything remembered that matters for a task: preferences, project facts,
        relevant memories and related past activity. Call this at the start of a task."""
        return memory.context(task, project=project) or "Memory is empty so far."

    def dreamd_search_memory(query: str) -> str:
        """Search learned memories (preferences, project facts, workflows, knowledge)."""
        entries = memory.search(query)
        return "\n".join(f"- [{e.id}] {e.text} ({e.file})" for e in entries) or "No matching memories."

    def dreamd_recall(query: str) -> str:
        """Search past activity: earlier requests, tool calls, errors and outcomes."""
        episodes = memory.recall(query, project=None)
        return "\n".join(f"- {ep.when} [{ep.kind}] {truncate(ep.content, 300)}" for ep in episodes) or "Nothing found."

    def dreamd_remember(fact: str, topic: str = "") -> str:
        """Save a lasting fact or user preference now. topic: 'preferences', 'projects/<name>',
        'workflows/<name>' or 'knowledge/<name>'."""
        try:
            entry = memory.remember(fact, topic or None, source=SOURCE)
        except ValueError as exc:
            return f"Not saved: {exc}"
        return f"Saved to {entry.file}."

    return [
        StructuredTool.from_function(fn)
        for fn in (dreamd_memory_context, dreamd_search_memory, dreamd_recall, dreamd_remember)
    ]


# ---------------------------------------------------------------------- middleware
try:
    from langchain.agents.middleware import AgentMiddleware
except ImportError:  # langchain < 1.0 or not installed
    AgentMiddleware = None  # type: ignore[assignment,misc]


if AgentMiddleware is not None:

    class DreamdMiddleware(AgentMiddleware):  # type: ignore[misc,valid-type]
        """Memory for ``langchain.agents.create_agent`` in one line::

            agent = create_agent(model, tools, middleware=[DreamdMiddleware(memory)])

        Before each model call it adds relevant memory to the system message;
        it records prompts, replies, tool calls and token usage as episodes.
        """

        def __init__(
            self,
            memory: Memory,
            *,
            project: str | None = None,
            inject: bool = True,
            capture: bool = True,
            session_id: str | None = None,
            max_chars: int | None = None,
        ) -> None:
            super().__init__()
            self.memory = memory
            self.project = project
            self.inject = inject
            self.capture = capture
            self.max_chars = max_chars
            self.session_id = session_id or f"lc-{uuid.uuid4().hex[:12]}"
            self._last_prompt = ""
            self._tokens = [0, 0]

        def _record(self, content: str, kind: str, **metadata: Any) -> None:
            if self.capture and content.strip():
                self.memory.record(content, kind=kind, session_id=self.session_id, source=SOURCE,
                                   project=self.project, **metadata)

        def _inject(self, request: Any) -> Any:
            query = last_human_text(request.messages)
            if self.capture and query and query != self._last_prompt:
                self._last_prompt = query
                self._record(query, "prompt")
            if not self.inject:
                return request
            context = self.memory.context(query or None, project=self.project, max_chars=self.max_chars)
            existing = content_text(request.system_message.content) if request.system_message else ""
            combined = f"{existing}\n\n{CONTEXT_HEADER}\n\n{context}".strip()
            return request.override(system_message=SystemMessage(content=combined))

        def _after(self, response: Any) -> None:
            messages = getattr(response, "result", None) or []
            for message in messages:
                text = content_text(getattr(message, "content", ""))
                if text.strip():
                    self._record(text, "response", max_chars=1500)
                tokens_in, tokens_out = _usage(message)
                if tokens_in or tokens_out:
                    self._tokens[0] += tokens_in
                    self._tokens[1] += tokens_out
                    self.memory.track_usage(self.session_id, input_tokens=self._tokens[0],
                                            output_tokens=self._tokens[1], source=SOURCE,
                                            project=self.project, ended=time.time())

        def wrap_model_call(self, request: Any, handler: Any) -> Any:
            response = handler(self._inject(request))
            self._after(response)
            return response

        async def awrap_model_call(self, request: Any, handler: Any) -> Any:
            response = await handler(self._inject(request))
            self._after(response)
            return response

        def _tool_record(self, request: Any, result: Any, error: BaseException | None = None) -> None:
            call = getattr(request, "tool_call", None) or {}
            name = str(call.get("name") or "tool")
            if name.startswith("dreamd_"):
                return
            args = truncate(str(call.get("args") or ""), 300)
            if error is not None:
                self._record(f"{name} {args} -> {type(error).__name__}: {error}", "error", tool=name)
            else:
                self._record(f"{name} {args} -> {truncate(content_text(result), 600)}", "tool", tool=name)

        def wrap_tool_call(self, request: Any, handler: Any) -> Any:
            try:
                result = handler(request)
            except Exception as exc:
                self._tool_record(request, None, exc)
                raise
            self._tool_record(request, result)
            return result

        async def awrap_tool_call(self, request: Any, handler: Any) -> Any:
            try:
                result = await handler(request)
            except Exception as exc:
                self._tool_record(request, None, exc)
                raise
            self._tool_record(request, result)
            return result

else:  # pragma: no cover

    class DreamdMiddleware:  # type: ignore[no-redef]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            raise ImportError('DreamdMiddleware needs langchain>=1.0: pip install "dreamd[langgraph]"')
