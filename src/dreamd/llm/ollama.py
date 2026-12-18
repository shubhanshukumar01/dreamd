"""Ollama: local models, no API key, nothing leaves your machine."""

from __future__ import annotations

import os

from .base import LLM, LLMError, http_request


def ollama_base_url(explicit: str | None = None) -> str:
    url = explicit or os.environ.get("OLLAMA_HOST") or "http://localhost:11434"
    if "://" not in url:
        url = f"http://{url}"
    return url.rstrip("/")


class OllamaLLM(LLM):
    provider = "ollama"

    def __init__(
        self,
        model: str = "",
        *,
        base_url: str | None = None,
        max_tokens: int = 4096,
        timeout: float = 600,
        temperature: float | None = None,
        num_ctx: int | None = 16384,
        api_key: str | None = None,
        api_key_env: str | None = None,
    ) -> None:
        self.base_url = ollama_base_url(base_url)
        self.max_tokens = max_tokens
        self.timeout = max(timeout, 300)  # local models can be slow on first load
        self.temperature = temperature
        self.num_ctx = num_ctx
        self.model = model or self._first_local_model()

    def _first_local_model(self) -> str:
        try:
            models = self.list_models()
        except LLMError as exc:
            raise LLMError(f"No Ollama model set and Ollama is not reachable: {exc}") from exc
        chat_models = [m for m in models if "embed" not in m]
        if not chat_models:
            raise LLMError("Ollama has no chat models. Pull one first, e.g. `ollama pull qwen3:8b`.")
        return chat_models[0]

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        options: dict = {"num_predict": max_tokens or self.max_tokens}
        if self.num_ctx:
            options["num_ctx"] = self.num_ctx
        if self.temperature is not None:
            options["temperature"] = self.temperature
        payload: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "options": options,
        }
        if json_mode:
            payload["format"] = "json"
        data = http_request(
            "POST", f"{self.base_url}/api/chat", payload=payload, timeout=self.timeout,
            provider="Ollama", retries=1,
        )
        content = data.get("message", {}).get("content", "")
        if not content:
            raise LLMError(f"Ollama returned an empty reply: {str(data)[:300]}")
        return content

    def list_models(self) -> list[str]:
        data = http_request("GET", f"{self.base_url}/api/tags", timeout=10, provider="Ollama", retries=0)
        return [m["name"] for m in data.get("models", [])]
