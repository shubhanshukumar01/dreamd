"""OpenAI and every provider that speaks the OpenAI Chat Completions API.

One class covers OpenAI, xAI (Grok), Groq, Mistral, DeepSeek, OpenRouter,
Together, Fireworks, Cerebras, Perplexity, Azure OpenAI and local servers
such as LM Studio and vLLM. Anything else with an OpenAI-compatible endpoint
works through the ``openai-compatible`` provider and a ``base_url``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .base import LLM, LLMError, http_request, resolve_key


@dataclass(frozen=True)
class Preset:
    base_url: str
    key_envs: tuple[str, ...]
    json_mode: bool = True
    max_tokens_param: str = "max_tokens"
    key_required: bool = True
    label: str = ""


PRESETS: dict[str, Preset] = {
    "openai": Preset("https://api.openai.com/v1", ("OPENAI_API_KEY",), True, "max_completion_tokens", label="OpenAI"),
    "xai": Preset("https://api.x.ai/v1", ("XAI_API_KEY", "GROK_API_KEY"), True, label="xAI Grok"),
    "groq": Preset("https://api.groq.com/openai/v1", ("GROQ_API_KEY",), True, label="Groq"),
    "mistral": Preset("https://api.mistral.ai/v1", ("MISTRAL_API_KEY",), True, label="Mistral"),
    "deepseek": Preset("https://api.deepseek.com/v1", ("DEEPSEEK_API_KEY",), True, label="DeepSeek"),
    "openrouter": Preset("https://openrouter.ai/api/v1", ("OPENROUTER_API_KEY",), False, label="OpenRouter"),
    "together": Preset("https://api.together.xyz/v1", ("TOGETHER_API_KEY",), True, label="Together AI"),
    "fireworks": Preset("https://api.fireworks.ai/inference/v1", ("FIREWORKS_API_KEY",), True, label="Fireworks AI"),
    "cerebras": Preset("https://api.cerebras.ai/v1", ("CEREBRAS_API_KEY",), False, label="Cerebras"),
    "perplexity": Preset("https://api.perplexity.ai", ("PERPLEXITY_API_KEY",), False, label="Perplexity"),
    "lmstudio": Preset("http://localhost:1234/v1", ("LMSTUDIO_API_KEY",), False, key_required=False, label="LM Studio"),
    "vllm": Preset("http://localhost:8000/v1", ("VLLM_API_KEY",), True, key_required=False, label="vLLM"),
    "openai-compatible": Preset("", ("OPENAI_COMPATIBLE_API_KEY", "OPENAI_API_KEY"), False, key_required=False, label="Any OpenAI-compatible API"),
}


class OpenAICompatibleLLM(LLM):
    def __init__(
        self,
        model: str = "",
        *,
        provider: str = "openai",
        api_key: str | None = None,
        api_key_env: str | None = None,
        base_url: str | None = None,
        max_tokens: int = 4096,
        timeout: float = 180,
        temperature: float | None = None,
        json_mode: bool | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if provider not in PRESETS:
            raise LLMError(f"unknown OpenAI-compatible provider {provider!r}")
        preset = PRESETS[provider]
        self.provider = provider
        self.preset = preset
        if not model:
            raise LLMError(
                f"No model set for {preset.label or provider}. Pass one like "
                f"'{provider}:<model-name>' (run `dreamd models {provider}` to list them)."
            )
        self.model = model
        self.base_url = (base_url or preset.base_url).rstrip("/")
        if not self.base_url:
            raise LLMError(f"{provider} needs a base_url (for example http://localhost:8080/v1)")
        envs = [api_key_env] if api_key_env else list(preset.key_envs)
        self.api_key = resolve_key(api_key, envs, preset.label or provider, required=preset.key_required)
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.temperature = temperature
        self.json_mode = preset.json_mode if json_mode is None else json_mode
        self.extra_headers = extra_headers or {}

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"
        return headers

    def _payload(self, system: str, prompt: str, json_mode: bool, max_tokens: int | None) -> dict:
        payload: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            self.preset.max_tokens_param: max_tokens or self.max_tokens,
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        if json_mode and self.json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        url = f"{self.base_url}/chat/completions"
        try:
            data = http_request(
                "POST", url, headers=self._headers(),
                payload=self._payload(system, prompt, json_mode, max_tokens),
                timeout=self.timeout, provider=self.preset.label or self.provider,
            )
        except LLMError as exc:
            # Some servers reject response_format; retry once without it.
            if json_mode and self.json_mode and "HTTP 400" in str(exc):
                self.json_mode = False
                data = http_request(
                    "POST", url, headers=self._headers(),
                    payload=self._payload(system, prompt, False, max_tokens),
                    timeout=self.timeout, provider=self.preset.label or self.provider,
                )
            else:
                raise
        choices = data.get("choices") or []
        if not choices:
            raise LLMError(f"{self.provider} returned no choices: {str(data)[:300]}")
        content = choices[0].get("message", {}).get("content")
        if isinstance(content, list):  # some servers return content parts
            content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
        if not content:
            raise LLMError(f"{self.provider} returned an empty reply (finish_reason={choices[0].get('finish_reason')})")
        return content

    def list_models(self) -> list[str]:
        data = http_request(
            "GET", f"{self.base_url}/models", headers=self._headers(),
            timeout=self.timeout, provider=self.preset.label or self.provider,
        )
        items = data.get("data", data if isinstance(data, list) else [])
        return sorted(m.get("id", "") for m in items if isinstance(m, dict) and m.get("id"))


class AzureOpenAILLM(OpenAICompatibleLLM):
    """Azure OpenAI through its OpenAI-compatible ``/openai/v1`` endpoint.

    ``model`` is your deployment name. Set ``AZURE_OPENAI_ENDPOINT`` (for
    example ``https://my-resource.openai.azure.com``) and ``AZURE_OPENAI_API_KEY``.
    """

    def __init__(
        self,
        model: str = "",
        *,
        api_key: str | None = None,
        api_key_env: str | None = None,
        base_url: str | None = None,
        max_tokens: int = 4096,
        timeout: float = 180,
        temperature: float | None = None,
    ) -> None:
        endpoint = base_url or os.environ.get("AZURE_OPENAI_ENDPOINT", "")
        if not endpoint:
            raise LLMError("Azure OpenAI needs AZURE_OPENAI_ENDPOINT (or llm.base_url) to be set")
        endpoint = endpoint.rstrip("/")
        if not endpoint.endswith("/openai/v1"):
            endpoint = f"{endpoint}/openai/v1"
        key = resolve_key(api_key, [api_key_env] if api_key_env else ["AZURE_OPENAI_API_KEY"], "Azure OpenAI")
        super().__init__(
            model, provider="openai", api_key=key, base_url=endpoint, max_tokens=max_tokens,
            timeout=timeout, temperature=temperature, extra_headers={"api-key": key or ""},
        )
        self.provider = "azure"
        self.api_key = None  # Azure authenticates with the api-key header

    def list_models(self) -> list[str]:
        return super().list_models()
