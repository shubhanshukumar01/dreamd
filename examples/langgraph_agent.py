"""A LangGraph agent that remembers across runs and dreams between them.

pip install "dreamd[langgraph] @ git+https://github.com/shubhanshukumar01/dreamd" langchain-anthropic
export ANTHROPIC_API_KEY=...
python examples/langgraph_agent.py
"""

from langchain.chat_models import init_chat_model
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from dreamd import Memory
from dreamd.integrations.langchain import DreamdCallbackHandler, dreamd_tools, with_memory

memory = Memory(user_id="alice")  # one memory per end user
llm = init_chat_model("anthropic:claude-sonnet-5-5")
tools = dreamd_tools(memory)  # recall + remember, used by the agent itself
llm_with_tools = llm.bind_tools(tools)


def agent(state: MessagesState) -> dict:
    # Inject MEMORY.md + memories relevant to the latest question.
    reply = llm_with_tools.invoke(with_memory(state["messages"], memory))
    return {"messages": [reply]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(tools))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)
builder.add_edge("tools", "agent")
graph = builder.compile()

if __name__ == "__main__":
    # The callback records every prompt, reply, tool call and token count.
    handler = DreamdCallbackHandler(memory, project="travel-assistant")
    question = "I'm vegetarian and I hate early flights. Plan a weekend in Lisbon."
    result = graph.invoke({"messages": [("user", question)]}, config={"callbacks": [handler]})
    print(result["messages"][-1].content)

    # Dream with any model; a LangChain model works too.
    report = memory.dream(llm)
    print(f"\nDream: {report.counts_line()}")
    print(memory.profile())
