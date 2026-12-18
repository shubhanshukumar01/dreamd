"""Common pieces for every LLM provider."""

from __future__ import annotations

import json
import os
import re
import time
from abc import ABC, abstractmethod
from typing import Any

RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


class LLMError(RuntimeError):
    """A provider call failed in a way the user can act on."""


class LLM(ABC):
    """Minimal text-in, text-out interface used by dreaming.

    Subclass this (or pass any ``callable(system, prompt) -> str`` to
    :func:`dreamd.get_llm`) to plug in a provider dreamd does not ship.
    """

    provider: str = "custom"
    model: str = ""

    @property
    def name(self) -> str:
        return f"{self.provider}:{self.model}" if self.model else self.provider

    @abstractmethod
    def complete(
        self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None
    ) -> str:
        """Return the model's text reply."""

    def list_models(self) -> list[str]:
        raise LLMError(f"listing models is not supported for {self.provider}")

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name}>"


class FunctionLLM(LLM):
    """Wraps a plain function ``fn(system, prompt) -> str``."""

    provider = "function"

    def __init__(self, fn: Any, name: str = "") -> None:
        self.fn = fn
        self.model = name or getattr(fn, "__name__", "fn")

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        return str(self.fn(system, prompt))


def resolve_key(explicit: str | None, env_names: list[str], provider: str, required: bool = True) -> str | None:
    if explicit:
        return explicit
    for name in env_names:
        value = os.environ.get(name)
        if value:
            return value
    if required:
        names = " or ".join(env_names) if env_names else "an API key"
        raise LLMError(
            f"No API key for {provider}. Set {names} in your environment "
            f"(or llm.api_key_env in ~/.dreamd/config.toml)."
        )
    return None


def http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    payload: Any = None,
    params: dict[str, str] | None = None,
    timeout: float = 120,
    retries: int = 3,
    provider: str = "provider",
) -> Any:
    """JSON request with retries on rate limits and transient errors."""
    import httpx

    last_error = ""
    for attempt in range(retries + 1):
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.request(method, url, headers=headers, json=payload, params=params)
        except httpx.TransportError as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(min(2 ** attempt, 20))
                continue
            raise LLMError(f"Could not reach {provider} at {url}: {last_error}") from exc
        if response.status_code < 400:
            try:
                return response.json()
            except ValueError as exc:
                raise LLMError(f"{provider} returned non-JSON: {response.text[:300]}") from exc
        body = response.text[:600]
        if response.status_code in RETRY_STATUS and attempt < retries:
            wait = _retry_after(response.headers.get("retry-after")) or min(2 ** (attempt + 1), 30)
            time.sleep(wait)
            last_error = f"HTTP {response.status_code}: {body}"
            continue
        hint = ""
        if response.status_code in (401, 403):
            hint = " Check that your API key is set and valid."
        elif response.status_code == 404:
            hint = " Check the model name (`dreamd models` lists what your provider offers)."
        raise LLMError(f"{provider} returned HTTP {response.status_code}.{hint}\n{body}")
    raise LLMError(f"{provider} failed after {retries + 1} attempts: {last_error}")


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return min(float(value), 60.0)
    except ValueError:
        return None


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def extract_json(text: str) -> Any:
    """Pull a JSON value out of a model reply.

    Handles code fences, ``<think>`` blocks, leading prose and trailing commas.
    Raises ``ValueError`` if nothing parses.
    """
    if text is None:
        raise ValueError("empty reply")
    cleaned = _THINK_RE.sub("", text).strip()
    candidates = [cleaned]
    candidates += [m.strip() for m in _FENCE_RE.findall(cleaned)]
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = cleaned.find(opener), cleaned.rfind(closer)
        if start != -1 and end > start:
            candidates.append(cleaned[start : end + 1])
    for candidate in candidates:
        for attempt in (candidate, _TRAILING_COMMA_RE.sub(r"\1", candidate)):
            try:
                return json.loads(attempt)
            except (json.JSONDecodeError, TypeError):
                continue
    raise ValueError(f"no JSON found in reply: {cleaned[:200]!r}")
