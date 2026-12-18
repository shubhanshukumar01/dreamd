"""Anthropic (Claude) via the Messages API."""

from __future__ import annotations

from .base import LLM, LLMError, http_request, resolve_key

DEFAULT_MODEL = "claude-sonnet-5-5"
API_VERSION = "2023-06-01"


class AnthropicLLM(LLM):
    provider = "anthropic"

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
        self.model = model or DEFAULT_MODEL
        envs = [api_key_env] if api_key_env else ["ANTHROPIC_API_KEY"]
        self.api_key = resolve_key(api_key, envs, "Anthropic")
        self.base_url = (base_url or "https://api.anthropic.com").rstrip("/")
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.temperature = temperature

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key or "",
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        payload: dict = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": prompt}],
        }
        if self.temperature is not None:
            payload["temperature"] = self.temperature
        data = http_request(
            "POST", f"{self.base_url}/v1/messages", headers=self._headers(), payload=payload,
            timeout=self.timeout, provider="Anthropic",
        )
        parts = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
        if not parts:
            raise LLMError(f"Anthropic returned no text (stop_reason={data.get('stop_reason')})")
        return "".join(parts)

    def list_models(self) -> list[str]:
        data = http_request(
            "GET", f"{self.base_url}/v1/models", headers=self._headers(),
            params={"limit": "100"}, timeout=self.timeout, provider="Anthropic",
        )
        return [m["id"] for m in data.get("data", [])]
