"""Google Gemini via the native Generative Language API."""

from __future__ import annotations

from .base import LLM, LLMError, http_request, resolve_key


class GeminiLLM(LLM):
    provider = "gemini"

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
        if not model:
            raise LLMError(
                "No model set for Gemini. Pass one like 'gemini:<model-name>' "
                "(run `dreamd models gemini` to list them)."
            )
        self.model = model.removeprefix("models/")
        envs = [api_key_env] if api_key_env else ["GEMINI_API_KEY", "GOOGLE_API_KEY"]
        self.api_key = resolve_key(api_key, envs, "Gemini")
        self.base_url = (base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.temperature = temperature

    def _headers(self) -> dict[str, str]:
        return {"x-goog-api-key": self.api_key or "", "content-type": "application/json"}

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        config: dict = {"maxOutputTokens": max_tokens or self.max_tokens}
        if json_mode:
            config["responseMimeType"] = "application/json"
        if self.temperature is not None:
            config["temperature"] = self.temperature
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": config,
        }
        data = http_request(
            "POST", f"{self.base_url}/models/{self.model}:generateContent",
            headers=self._headers(), payload=payload, timeout=self.timeout, provider="Gemini",
        )
        candidates = data.get("candidates") or []
        if not candidates:
            feedback = data.get("promptFeedback", {})
            raise LLMError(f"Gemini returned no candidates: {feedback or str(data)[:300]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise LLMError(f"Gemini returned an empty reply (finishReason={candidates[0].get('finishReason')})")
        return text

    def list_models(self) -> list[str]:
        data = http_request(
            "GET", f"{self.base_url}/models", headers=self._headers(),
            params={"pageSize": "200"}, timeout=self.timeout, provider="Gemini",
        )
        return sorted(
            m["name"].removeprefix("models/")
            for m in data.get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        )
