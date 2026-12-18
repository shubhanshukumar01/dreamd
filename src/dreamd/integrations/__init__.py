"""Integrations with agent frameworks.

* :mod:`dreamd.integrations.langchain` - LangChain and LangGraph: callback
  handler (capture), tools (recall), middleware for ``create_agent`` and
  helpers to inject memory into any graph node.

Any other framework can use :class:`dreamd.Memory` directly, or the MCP
server (``dreamd mcp``) if it speaks MCP.
"""
