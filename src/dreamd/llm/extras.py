"""Providers that rely on another tool or package being installed.

* ``bedrock``     AWS Bedrock through boto3's Converse API (``pip install "dreamd[bedrock]"``)
* ``litellm``     any of LiteLLM's 100+ providers (``pip install "dreamd[litellm]"``)
* ``claude-cli``  your installed Claude Code (``claude -p``), so no API key is needed
* ``langchain``   any LangChain chat model object you already have
"""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Any

from .base import LLM, LLMError


class BedrockLLM(LLM):
    provider = "bedrock"

    def __init__(self, model: str = "", *, max_tokens: int = 4096, region: str | None = None,
                 temperature: float | None = None, **_: Any) -> None:
        if not model:
            raise LLMError("No model set for Bedrock. Pass a model id like 'bedrock:<model-id>'.")
        try:
            import boto3
        except ImportError as exc:
            raise LLMError('Bedrock needs boto3. Install it with: pip install "dreamd[bedrock]"') from exc
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.client = boto3.client(
            "bedrock-runtime", region_name=region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
        )

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        config: dict = {"maxTokens": max_tokens or self.max_tokens}
        if self.temperature is not None:
            config["temperature"] = self.temperature
        try:
            response = self.client.converse(
                modelId=self.model,
                system=[{"text": system}],
                messages=[{"role": "user", "content": [{"text": prompt}]}],
                inferenceConfig=config,
            )
        except Exception as exc:  # botocore raises many types
            raise LLMError(f"Bedrock call failed: {exc}") from exc
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        return "".join(b.get("text", "") for b in blocks)

    def list_models(self) -> list[str]:
        import boto3

        client = boto3.client("bedrock", region_name=self.client.meta.region_name)
        return sorted(m["modelId"] for m in client.list_foundation_models().get("modelSummaries", []))


class LiteLLM(LLM):
    provider = "litellm"

    def __init__(self, model: str = "", *, max_tokens: int = 4096, temperature: float | None = None,
                 base_url: str | None = None, api_key: str | None = None, timeout: float = 180, **_: Any) -> None:
        if not model:
            raise LLMError("No model set for LiteLLM. Pass one like 'litellm:<provider>/<model>'.")
        try:
            import litellm  # noqa: F401
        except ImportError as exc:
            raise LLMError('LiteLLM is not installed. Install it with: pip install "dreamd[litellm]"') from exc
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.base_url = base_url or None
        self.api_key = api_key
        self.timeout = timeout

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        import litellm

        kwargs: dict = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "max_tokens": max_tokens or self.max_tokens,
            "timeout": self.timeout,
        }
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.base_url:
            kwargs["api_base"] = self.base_url
        if self.api_key:
            kwargs["api_key"] = self.api_key
        try:
            response = litellm.completion(**kwargs)
        except Exception as exc:
            raise LLMError(f"LiteLLM call failed: {exc}") from exc
        return response.choices[0].message.content or ""


class ClaudeCLILLM(LLM):
    """Runs dreaming through your installed Claude Code: ``claude -p``.

    No API key needed: it uses whatever account Claude Code is signed in to.
    Tools are disabled and capture is switched off for the child process, so a
    dream never records itself.
    """

    provider = "claude-cli"

    def __init__(self, model: str = "", *, timeout: float = 600, binary: str | None = None, **_: Any) -> None:
        self.model = model
        self.timeout = timeout
        self.binary = binary or shutil.which("claude")
        if not self.binary:
            raise LLMError("Claude Code (`claude`) is not on your PATH. Install it or pick another provider.")

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        args = [
            self.binary, "-p",
            "--output-format", "text",
            "--system-prompt", system,
            "--tools", "",
            "--no-session-persistence",
            "--strict-mcp-config",
        ]
        if self.model:
            args += ["--model", self.model]
        env = {**os.environ, "DREAMD_DISABLE": "1"}
        try:
            result = subprocess.run(
                args, input=prompt, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=self.timeout, env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise LLMError(f"claude -p timed out after {self.timeout}s") from exc
        if result.returncode != 0:
            raise LLMError(f"claude -p failed (exit {result.returncode}): {(result.stderr or result.stdout)[:500]}")
        return result.stdout


class LangChainLLM(LLM):
    """Use any LangChain chat model (``init_chat_model(...)``, ``ChatOpenAI(...)``...)."""

    provider = "langchain"

    def __init__(self, chat_model: Any) -> None:
        self.chat_model = chat_model
        self.model = (
            getattr(chat_model, "model_name", None)
            or getattr(chat_model, "model", None)
            or type(chat_model).__name__
        )

    def complete(self, system: str, prompt: str, *, json_mode: bool = False, max_tokens: int | None = None) -> str:
        try:
            from langchain_core.messages import HumanMessage, SystemMessage
        except ImportError as exc:
            raise LLMError('LangChain models need langchain-core: pip install "dreamd[langchain]"') from exc
        reply = self.chat_model.invoke([SystemMessage(content=system), HumanMessage(content=prompt)])
        content = getattr(reply, "content", reply)
        if isinstance(content, list):
            content = "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
        return str(content)
