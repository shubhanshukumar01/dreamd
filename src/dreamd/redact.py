"""Strip secrets from text before it is written to the episodic log.

dreamd records what your agent does, and agents see API keys, tokens and
passwords. Everything captured passes through :func:`redact` first (unless
``capture.redact = false``). The patterns favour catching too much over too
little; a redacted value shows up as ``[REDACTED]``.
"""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_PATTERNS: list[re.Pattern[str]] = [
    # Private keys and certificates
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    # Provider API keys
    re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"),            # Anthropic
    re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,}"),  # OpenAI and compatibles
    re.compile(r"\bxai-[A-Za-z0-9]{20,}"),                  # xAI
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),                  # Groq
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}"),                # Google
    re.compile(r"\bhf_[A-Za-z0-9]{30,}"),                   # Hugging Face
    re.compile(r"\br8_[A-Za-z0-9]{30,}"),                   # Replicate
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),           # AWS access key ids
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),            # GitHub tokens
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"),             # GitLab
    re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"),         # Slack
    re.compile(r"\b(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{20,}"),  # Stripe
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}"),
    # JSON Web Tokens
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
]

# Values after a sensitive key name: password=..., "api_key": "...", TOKEN: ...
_KEY_VALUE = re.compile(
    r"""(?ix)
    (?P<key>\b[\w.\-]*(?:password|passwd|pwd|secret|token|api[_\-]?key|access[_\-]?key|private[_\-]?key|authorization|auth[_\-]?token|credential)s?[\w.\-]*)
    (?P<sep>["']?\s*[:=]\s*["']?)
    (?P<value>[^\s"',;}{]{6,})
    """
)
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/\-]{16,}=*")
_URL_CREDS = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)([^/\s:@]+):([^/\s@]+)@")


def redact(text: str) -> str:
    if not text:
        return text
    for pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    text = _BEARER.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    text = _URL_CREDS.sub(lambda m: f"{m.group(1)}{m.group(2)}:{REDACTED}@", text)
    text = _KEY_VALUE.sub(
        lambda m: m.group(0)
        if m.group("value") == REDACTED
        else f"{m.group('key')}{m.group('sep')}{REDACTED}",
        text,
    )
    return text


def is_sensitive_path(path: str, patterns: list[str]) -> bool:
    lowered = (path or "").replace("\\", "/").lower()
    name = lowered.rsplit("/", 1)[-1]
    for pattern in patterns:
        p = pattern.lower()
        if not p:
            continue
        if p.startswith("."):
            if name == p or name.startswith(p + ".") or name.endswith(p):
                return True
        elif p in name:
            return True
    return False
