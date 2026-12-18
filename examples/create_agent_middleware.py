"""Memory for LangChain's create_agent in one line: DreamdMiddleware.

pip install "dreamd[langgraph] @ git+https://github.com/shubhanshukumar01/dreamd" langchain-anthropic
export ANTHROPIC_API_KEY=...
python examples/create_agent_middleware.py
"""

from langchain.agents import create_agent

from dreamd import Memory
from dreamd.integrations.langchain import DreamdMiddleware

memory = Memory(user_id="bob")


def get_weather(city: str) -> str:
    """Get the weather for a city."""
    return f"It is 21C and sunny in {city}."


agent = create_agent(
    "anthropic:claude-haiku-5-5",  # any LangChain model id or chat model object
    tools=[get_weather],
    system_prompt="You are a concise assistant.",
    middleware=[DreamdMiddleware(memory, project="weather-bot")],
)

if __name__ == "__main__":
    out = agent.invoke({"messages": [{"role": "user", "content": "Weather in Pune? I prefer Fahrenheit."}]})
    print(out["messages"][-1].content)
    print(memory.dream("anthropic:claude-haiku-5-5").counts_line())
