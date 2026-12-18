"""Pick an LLM from a ``"provider:model"`` string.

Examples::

    get_llm("anthropic:claude-sonnet-5-5")
    get_llm("openai:<model>")            # OPENAI_API_KEY
    get_llm("gemini:<model>")            # GEMINI_API_KEY or GOOGLE_API_KEY
    get_llm("xai:<model>")               # XAI_API_KEY (alias: grok)
    get_llm("ollama:qwen3:8b")           # local, no key
    get_llm("claude-cli")                # your Claude Code login, no key
    get_llm("openai-compatible:my-model", base_url="http://localhost:8080/v1")
    get_llm(my_langchain_chat_model)     # any LangChain chat model
    get_llm(lambda system, prompt: ...)  # any function
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .base import LLM, FunctionLLM, LLMError, extract_json

if TYPE_CHECKING:  # pragma: no cover
    from ..config import Config

__all__ = ["LLM", "LLMError", "get_llm", "llm_from_config", "extract_json", "PROVIDERS", "parse_spec"]

ALIASES = {
    "claude": "anthropic",
    "grok": "xai",
    "x-ai": "xai",
    "google": "gemini",
    "gemini-api": "gemini",
    "azure-openai": "azure",
    "aws": "bedrock",
    "claude-code": "claude-cli",
    "lm-studio": "lmstudio",
    "compatible": "openai-compatible",
}

#: provider -> (label, where the key comes from)
PROVIDERS: dict[str, tuple[str, str]] = {
    "anthropic": ("Anthropic Claude", "ANTHROPIC_API_KEY"),
    "openai": ("OpenAI", "OPENAI_API_KEY"),
    "gemini": ("Google Gemini", "GEMINI_API_KEY or GOOGLE_API_KEY"),
    "xai": ("xAI Grok", "XAI_API_KEY"),
    "ollama": ("Ollama (local)", "none"),
    "mistral": ("Mistral", "MISTRAL_API_KEY"),
    "groq": ("Groq", "GROQ_API_KEY"),
    "deepseek": ("DeepSeek", "DEEPSEEK_API_KEY"),
    "openrouter": ("OpenRouter", "OPENROUTER_API_KEY"),
    "together": ("Together AI", "TOGETHER_API_KEY"),
    "fireworks": ("Fireworks AI", "FIREWORKS_API_KEY"),
    "cerebras": ("Cerebras", "CEREBRAS_API_KEY"),
    "perplexity": ("Perplexity", "PERPLEXITY_API_KEY"),
    "azure": ("Azure OpenAI", "AZURE_OPENAI_API_KEY + AZURE_OPENAI_ENDPOINT"),
    "bedrock": ("AWS Bedrock", "AWS credentials (boto3)"),
    "lmstudio": ("LM Studio (local)", "none"),
    "vllm": ("vLLM (local)", "none"),
    "openai-compatible": ("Any OpenAI-compatible API", "OPENAI_COMPATIBLE_API_KEY (optional)"),
    "claude-cli": ("Claude Code CLI (claude -p)", "none: uses your Claude Code login"),
    "litellm": ("LiteLLM (100+ providers)", "depends on provider"),
}


def parse_spec(spec: str) -> tuple[str, str]:
    """``"ollama:qwen3:8b"`` -> ``("ollama", "qwen3:8b")``. Splits on the first colon only."""
    spec = (spec or "").strip()
    provider, _, model = spec.partition(":")
    provider = provider.strip().lower()
    provider = ALIASES.get(provider, provider)
    return provider, model.strip()


def get_llm(spec: str | LLM | Callable[[str, str], str] | Any, **options: Any) -> LLM:
    """Build an LLM from a spec string, an LLM instance, a LangChain model or a function.

    ``options`` are passed to the provider: ``api_key``, ``api_key_env``,
    ``base_url``, ``max_tokens``, ``timeout``, ``temperature``.
    """
    if isinstance(spec, LLM):
        return spec
    if not isinstance(spec, str):
        if hasattr(spec, "invoke") and (hasattr(spec, "model_name") or hasattr(spec, "model") or hasattr(spec, "bind_tools")):
            from .extras import LangChainLLM

            return LangChainLLM(spec)
        if callable(spec):
            return FunctionLLM(spec)
        raise LLMError(f"cannot build an LLM from {spec!r}")

    provider, model = parse_spec(spec)
    options = {k: v for k, v in options.items() if v not in (None, "")}

    if provider == "anthropic":
        from .anthropic import AnthropicLLM

        return AnthropicLLM(model, **_pick(options, "api_key", "api_key_env", "base_url", "max_tokens", "timeout", "temperature"))
    if provider == "gemini":
        from .gemini import GeminiLLM

        return GeminiLLM(model, **_pick(options, "api_key", "api_key_env", "base_url", "max_tokens", "timeout", "temperature"))
    if provider == "ollama":
        from .ollama import OllamaLLM

        return OllamaLLM(model, **_pick(options, "base_url", "max_tokens", "timeout", "temperature"))
    if provider == "azure":
        from .openai_compat import AzureOpenAILLM

        return AzureOpenAILLM(model, **_pick(options, "api_key", "api_key_env", "base_url", "max_tokens", "timeout", "temperature"))
    if provider == "bedrock":
        from .extras import BedrockLLM

        return BedrockLLM(model, **_pick(options, "max_tokens", "temperature"))
    if provider == "litellm":
        from .extras import LiteLLM

        return LiteLLM(model, **_pick(options, "api_key", "base_url", "max_tokens", "timeout", "temperature"))
    if provider == "claude-cli":
        from .extras import ClaudeCLILLM

        return ClaudeCLILLM(model, **_pick(options, "timeout"))

    from .openai_compat import PRESETS, OpenAICompatibleLLM

    if provider in PRESETS:
        return OpenAICompatibleLLM(
            model, provider=provider,
            **_pick(options, "api_key", "api_key_env", "base_url", "max_tokens", "timeout", "temperature"),
        )
    known = ", ".join(sorted(PROVIDERS))
    raise LLMError(f"unknown provider {provider!r}. Known providers: {known}")


def llm_from_config(config: Config, spec: str | None = None) -> LLM:
    """Build the dreaming LLM described by ``[llm]`` in config.toml."""
    if spec is None:
        spec = config.model_spec
        options = {
            "api_key_env": config.get("llm.api_key_env") or None,
            "base_url": config.get("llm.base_url") or None,
            "max_tokens": config.get("llm.max_tokens"),
            "timeout": config.get("llm.timeout"),
            "temperature": config.get("llm.temperature"),
        }
    else:
        # A model given on the command line still uses base_url etc. when the
        # provider matches the configured one.
        same = parse_spec(spec)[0] == parse_spec(config.model_spec)[0]
        options = {
            "api_key_env": (config.get("llm.api_key_env") or None) if same else None,
            "base_url": (config.get("llm.base_url") or None) if same else None,
            "max_tokens": config.get("llm.max_tokens"),
            "timeout": config.get("llm.timeout"),
        }
    return get_llm(spec, **options)


def _pick(options: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {k: options[k] for k in keys if k in options}
