from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from dreamd.llm import LLMError, extract_json, get_llm, parse_spec
from dreamd.llm.anthropic import AnthropicLLM
from dreamd.llm.gemini import GeminiLLM
from dreamd.llm.ollama import OllamaLLM
from dreamd.llm.openai_compat import AzureOpenAILLM, OpenAICompatibleLLM


class Recorder:
    """Replaces httpx.Client so provider requests can be inspected offline."""

    def __init__(self, responses: list[tuple[int, Any]]) -> None:
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.responses.pop(0)
        return httpx.Response(status, json=body)

    def body(self, i: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[i].content)


@pytest.fixture
def http(monkeypatch: pytest.MonkeyPatch):
    def install(*responses: tuple[int, Any]) -> Recorder:
        rec = Recorder(list(responses))
        real = httpx.Client

        def fake_client(*args: Any, **kwargs: Any) -> httpx.Client:
            kwargs["transport"] = httpx.MockTransport(rec.handler)
            return real(*args, **kwargs)

        monkeypatch.setattr(httpx, "Client", fake_client)
        monkeypatch.setattr("dreamd.llm.base.time.sleep", lambda s: None)
        return rec

    return install


def test_parse_spec_and_aliases() -> None:
    assert parse_spec("ollama:qwen3:8b") == ("ollama", "qwen3:8b")
    assert parse_spec("grok:some-model") == ("xai", "some-model")
    assert parse_spec("Google:m") == ("gemini", "m")
    assert parse_spec("claude-cli") == ("claude-cli", "")


def test_unknown_provider_and_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(LLMError, match="unknown provider"):
        get_llm("nope:model")
    with pytest.raises(LLMError, match="OPENAI_API_KEY"):
        get_llm("openai:some-model")
    with pytest.raises(LLMError, match="No model set"):
        get_llm("openai", api_key="k")


def test_get_llm_wraps_functions() -> None:
    llm = get_llm(lambda system, prompt: f"{system}|{prompt}")
    assert llm.complete("s", "p") == "s|p"


def test_anthropic_request(http, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    rec = http((200, {"content": [{"type": "text", "text": '{"ops": []}'}], "stop_reason": "end_turn"}))
    llm = get_llm("anthropic:claude-sonnet-5-5")
    assert isinstance(llm, AnthropicLLM)
    assert llm.complete("sys", "hello", json_mode=True) == '{"ops": []}'
    req = rec.requests[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == "test-key" and req.headers["anthropic-version"]
    body = rec.body()
    assert body["system"] == "sys" and body["messages"][0]["content"] == "hello"
    assert body["model"] == "claude-sonnet-5-5" and "temperature" not in body


@pytest.mark.parametrize(
    ("spec", "env", "url", "max_param"),
    [
        ("openai:m", "OPENAI_API_KEY", "https://api.openai.com/v1/chat/completions", "max_completion_tokens"),
        ("xai:m", "XAI_API_KEY", "https://api.x.ai/v1/chat/completions", "max_tokens"),
        ("groq:m", "GROQ_API_KEY", "https://api.groq.com/openai/v1/chat/completions", "max_tokens"),
        ("mistral:m", "MISTRAL_API_KEY", "https://api.mistral.ai/v1/chat/completions", "max_tokens"),
        ("deepseek:m", "DEEPSEEK_API_KEY", "https://api.deepseek.com/v1/chat/completions", "max_tokens"),
        ("openrouter:m", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/chat/completions", "max_tokens"),
    ],
)
def test_openai_compatible_requests(http, monkeypatch, spec, env, url, max_param) -> None:
    monkeypatch.setenv(env, "k-123")
    rec = http((200, {"choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}]}))
    llm = get_llm(spec, max_tokens=500)
    assert isinstance(llm, OpenAICompatibleLLM)
    assert llm.complete("s", "p", json_mode=True) == "hi"
    assert str(rec.requests[0].url) == url
    assert rec.requests[0].headers["authorization"] == "Bearer k-123"
    body = rec.body()
    assert body[max_param] == 500
    assert body["messages"][0] == {"role": "system", "content": "s"}


def test_openai_retries_without_response_format(http, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    rec = http(
        (400, {"error": "response_format not supported"}),
        (200, {"choices": [{"message": {"content": "{}"}}]}),
    )
    assert get_llm("openai:m").complete("s", "p", json_mode=True) == "{}"
    assert "response_format" in rec.body(0) and "response_format" not in rec.body(1)


def test_rate_limit_is_retried(http, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    rec = http((429, {"error": "slow down"}), (200, {"choices": [{"message": {"content": "ok"}}]}))
    assert get_llm("openai:m").complete("s", "p") == "ok"
    assert len(rec.requests) == 2


def test_auth_error_is_explained(http, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "bad")
    http((401, {"error": "invalid key"}))
    with pytest.raises(LLMError, match="API key"):
        get_llm("openai:m").complete("s", "p")


def test_local_compatible_server_needs_no_key(http, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_COMPATIBLE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    rec = http((200, {"choices": [{"message": {"content": "local"}}]}))
    llm = get_llm("openai-compatible:my-model", base_url="http://localhost:8080/v1")
    assert llm.complete("s", "p") == "local"
    assert str(rec.requests[0].url) == "http://localhost:8080/v1/chat/completions"
    assert "authorization" not in rec.requests[0].headers


def test_gemini_request(http, monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    rec = http((200, {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "answer"}]}}]}))
    llm = get_llm("gemini:some-model")
    assert isinstance(llm, GeminiLLM)
    assert llm.complete("sys", "p", json_mode=True) == "answer"
    req = rec.requests[0]
    assert str(req.url).endswith("/v1beta/models/some-model:generateContent")
    assert req.headers["x-goog-api-key"] == "g-key"
    body = rec.body()
    assert body["systemInstruction"]["parts"][0]["text"] == "sys"
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_ollama_request(http, monkeypatch) -> None:
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:11434")
    rec = http((200, {"message": {"content": '{"ops":[]}'}}))
    llm = get_llm("ollama:qwen3:8b")
    assert isinstance(llm, OllamaLLM)
    assert llm.complete("s", "p", json_mode=True) == '{"ops":[]}'
    assert str(rec.requests[0].url) == "http://127.0.0.1:11434/api/chat"
    body = rec.body()
    assert body["model"] == "qwen3:8b" and body["format"] == "json" and body["stream"] is False


def test_ollama_picks_first_chat_model(http) -> None:
    http((200, {"models": [{"name": "nomic-embed-text:latest"}, {"name": "llama3.2:latest"}]}))
    assert get_llm("ollama").model == "llama3.2:latest"


def test_azure_uses_api_key_header(http, monkeypatch) -> None:
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://res.openai.azure.com")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "az")
    rec = http((200, {"choices": [{"message": {"content": "ok"}}]}))
    llm = get_llm("azure:my-deployment")
    assert isinstance(llm, AzureOpenAILLM)
    assert llm.complete("s", "p") == "ok"
    req = rec.requests[0]
    assert str(req.url) == "https://res.openai.azure.com/openai/v1/chat/completions"
    assert req.headers["api-key"] == "az" and "authorization" not in req.headers


def test_list_models(http, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    http((200, {"data": [{"id": "b"}, {"id": "a"}]}))
    assert get_llm("openai:x").list_models() == ["a", "b"]


@pytest.mark.parametrize(
    "reply",
    [
        '{"ops": []}',
        '```json\n{"ops": []}\n```',
        'Sure! Here it is: {"ops": []} hope that helps',
        '<think>hmm {"no"}</think>{"ops": []}',
        '{"ops": [],}',
    ],
)
def test_extract_json(reply: str) -> None:
    assert extract_json(reply) == {"ops": []}


def test_extract_json_raises() -> None:
    with pytest.raises(ValueError):
        extract_json("no json here")
