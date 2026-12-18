# LLM providers

Dreaming needs one LLM. Recording and recall never call a model.

A model is written as `provider:model`. Everything after the first colon is the model
name, so Ollama tags work as they are: `ollama:qwen3:8b`.

```bash
dreamd config set llm.model anthropic:claude-sonnet-5-5   # set the default
dreamd dream --model ollama:qwen3:8b                      # one-off override
dreamd models openai                                      # list models for a provider
dreamd providers                                          # list every provider
dreamd status --check                                     # send a test request
```

```python
memory.dream("gemini:<model>")
```

Model names change often, so dreamd does not guess them for you (except the Anthropic
default). Use `dreamd models <provider>` to see the exact names your account can use.

## Supported providers

| Provider | Spec | Credentials | Notes |
| --- | --- | --- | --- |
| Anthropic | `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | Default. `claude` is an alias. |
| OpenAI | `openai:<model>` | `OPENAI_API_KEY` | JSON mode on |
| Google Gemini | `gemini:<model>` | `GEMINI_API_KEY` or `GOOGLE_API_KEY` | Native API, JSON mode on. `google` is an alias. |
| xAI Grok | `xai:<model>` | `XAI_API_KEY` | `grok` is an alias |
| Ollama | `ollama:<tag>` or just `ollama` | none | Local. `ollama` alone uses your first chat model. Honors `OLLAMA_HOST`. |
| Claude Code login | `claude-cli` or `claude-cli:<model>` | none | Runs `claude -p` with tools off. No API key needed. |
| Mistral | `mistral:<model>` | `MISTRAL_API_KEY` | |
| Groq | `groq:<model>` | `GROQ_API_KEY` | |
| DeepSeek | `deepseek:<model>` | `DEEPSEEK_API_KEY` | |
| OpenRouter | `openrouter:<vendor/model>` | `OPENROUTER_API_KEY` | Hundreds of models behind one key |
| Together AI | `together:<model>` | `TOGETHER_API_KEY` | |
| Fireworks AI | `fireworks:<model>` | `FIREWORKS_API_KEY` | |
| Cerebras | `cerebras:<model>` | `CEREBRAS_API_KEY` | |
| Perplexity | `perplexity:<model>` | `PERPLEXITY_API_KEY` | |
| Azure OpenAI | `azure:<deployment>` | `AZURE_OPENAI_API_KEY` + `AZURE_OPENAI_ENDPOINT` | Uses the `/openai/v1` endpoint |
| AWS Bedrock | `bedrock:<model-id>` | AWS credentials (boto3) | `pip install "dreamd[bedrock]"` |
| LM Studio | `lmstudio:<model>` | none | `http://localhost:1234/v1` |
| vLLM | `vllm:<model>` | none | `http://localhost:8000/v1` |
| Any OpenAI-compatible API | `openai-compatible:<model>` | optional `OPENAI_COMPATIBLE_API_KEY` | Set `llm.base_url` |
| LiteLLM | `litellm:<provider/model>` | per provider | `pip install "dreamd[litellm]"`, 100+ providers |
| LangChain chat model | pass the object | per model | `memory.dream(ChatAnthropic(...))` |
| Your own function | pass a callable | | `memory.dream(lambda system, prompt: ...)` |

## Settings that apply to every provider

In `~/.dreamd/config.toml`:

```toml
[llm]
provider = "openai-compatible"
model = "my-model"
base_url = "http://localhost:8080/v1"   # for self-hosted or proxied endpoints
api_key_env = "MY_GATEWAY_KEY"          # read the key from a different variable
max_tokens = 4096
timeout = 180
# temperature = 0.2                     # unset by default; some reasoning models reject it
```

Rate limits (HTTP 429) and temporary server errors are retried with backoff. If a server
rejects JSON mode, dreamd retries without it and parses the JSON out of the text reply.

## Choosing a model

- **Quality**: dreaming is a judgment task (what is worth keeping, what changed). Larger
  models write cleaner, better-organized memory.
- **Cost**: a dream sends roughly the new episodes plus the current memory, one batch per
  ~24,000 characters of episodes. A busy day is a handful of calls.
- **Local**: Ollama models from about 4B parameters work. Small models occasionally put a
  fact in the wrong file or delete too eagerly, so check `dreamd journal` and keep git on.
- **No key at all**: `claude-cli` uses the Claude Code subscription you already have.

## Bring your own

Anything with a `complete(system, prompt)` method works:

```python
from dreamd.llm import LLM

class MyLLM(LLM):
    provider = "mine"
    model = "v1"

    def complete(self, system, prompt, *, json_mode=False, max_tokens=None):
        return call_my_model(system, prompt)

memory.dream(MyLLM())
```
