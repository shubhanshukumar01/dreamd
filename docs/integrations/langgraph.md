# LangGraph and LangChain

```bash
pip install "dreamd[langgraph] @ git+https://github.com/shubhanshukumar01/dreamd"
```

dreamd plugs into LangChain and LangGraph at the same four points as into any agent:

| Need | dreamd piece |
| --- | --- |
| **Capture** what the agent does | `DreamdCallbackHandler` (any run) or `DreamdMiddleware` (`create_agent`) |
| **Inject** memory before the model runs | `with_memory(messages, memory)` or `DreamdMiddleware` |
| **Recall** on demand | `dreamd_tools(memory)` |
| **Dream** in the background | `memory.dream(model)`, with any LangChain chat model or provider spec |

All of them take a `Memory`. In an app with many users, create one per user:

```python
from dreamd import Memory

memory = Memory(user_id=current_user.id)
```

## Option 1: `create_agent` with middleware (one line)

```python
from langchain.agents import create_agent
from dreamd import Memory
from dreamd.integrations.langchain import DreamdMiddleware

memory = Memory(user_id="alice")

agent = create_agent(
    "anthropic:claude-sonnet-5-5",
    tools=[get_weather],
    system_prompt="You are a helpful assistant.",
    middleware=[DreamdMiddleware(memory, project="weather-bot")],
)
agent.invoke({"messages": [{"role": "user", "content": "Weather in Pune?"}]})
```

Before every model call the middleware appends memory to the system message (your own
system prompt is kept). It records the user's message, the model's replies, every tool call
and error, and token usage. Options: `inject=False` (capture only), `capture=False` (inject
only), `max_chars`, `session_id`, `project`. Both sync and async agents are supported.

## Option 2: any LangGraph graph

Inject memory inside your node and capture with a callback:

```python
from langgraph.graph import StateGraph, MessagesState, START
from langgraph.prebuilt import ToolNode, tools_condition
from dreamd.integrations.langchain import DreamdCallbackHandler, dreamd_tools, with_memory

tools = [*my_tools, *dreamd_tools(memory)]
llm_with_tools = llm.bind_tools(tools)

def agent(state: MessagesState):
    messages = with_memory(state["messages"], memory)   # adds a system message with memory
    return {"messages": [llm_with_tools.invoke(messages)]}

builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(tools))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)
builder.add_edge("tools", "agent")
graph = builder.compile()

handler = DreamdCallbackHandler(memory, project="support-bot")
graph.invoke({"messages": [("user", "Where is my order?")]}, config={"callbacks": [handler]})
```

`with_memory` merges memory into an existing first `SystemMessage`, or adds one. It does
not change the graph state, so memory is never stored in your message history.

`memory_system_message(memory, query)` returns just the `SystemMessage` if you build prompts
yourself.

### The callback handler

`DreamdCallbackHandler(memory, session_id=None, project=None, record_prompts=True,
record_responses=True, record_tools=True)` records:

- the latest user message of each model call (once, not on every step),
- each model reply with text,
- each tool call with its arguments and a truncated result, and tool errors,
- cumulative token usage from `usage_metadata`, for `dreamd stats`.

One handler is one session. Create a new one per conversation.

### The tools

`dreamd_tools(memory)` returns four LangChain tools:

| Tool | Does |
| --- | --- |
| `dreamd_memory_context(task)` | everything relevant to a task |
| `dreamd_search_memory(query)` | search learned memories |
| `dreamd_recall(query)` | search past activity |
| `dreamd_remember(fact, topic="")` | save a lasting fact now |

Calls to these tools are not recorded as episodes.

## Option 3: through MCP

If you already load tools from MCP servers with `langchain-mcp-adapters`, point it at
`dreamd mcp`:

```python
from langchain_mcp_adapters.client import MultiServerMCPClient

client = MultiServerMCPClient({
    "dreamd": {"command": "dreamd", "args": ["mcp"], "transport": "stdio"},
})
tools = await client.get_tools()
```

Set `DREAMD_USER` in the server's environment to pick the user.

## Dreaming in a LangGraph app

Dream outside the request path, for example in a nightly job:

```python
from dreamd import Memory

for user_id in Memory().storage.users():
    with Memory(user_id=user_id) as memory:
        report = memory.dream("anthropic:claude-sonnet-5-5")
        print(user_id, report.counts_line())
```

Any LangChain chat model works as the dreaming model too: `memory.dream(init_chat_model(...))`.

For a multi-user server, consider the Postgres backend
(`[storage] backend = "postgres"`, see [configuration](../configuration.md)). Derived
memory stays as files under `~/.dreamd/users/<user_id>/memory/`.
