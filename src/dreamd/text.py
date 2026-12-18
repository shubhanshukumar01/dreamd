"""Small text helpers shared by storage, recall and dreaming."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable

_WORD_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*[A-Za-z0-9_]|[A-Za-z0-9_]")

STOPWORDS = frozenset(
    """a an and are as at be been but by can could do does for from had has have how i if in into
    is it its just let me my no not of on or our please should so than that the their them then there
    these they this to up us was we were what when where which who why will with would you your
    want need make get use using used run ok okay hi hey thanks thank""".split()
)


def tokenize(text: str, *, keep_stopwords: bool = False) -> list[str]:
    tokens = [t.lower().strip(".-") for t in _WORD_RE.findall(text or "")]
    tokens = [t for t in tokens if t]
    if keep_stopwords:
        return tokens
    return [t for t in tokens if t not in STOPWORDS and len(t) > 1]


def truncate(text: str, max_chars: int) -> str:
    text = text or ""
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    head = max(0, max_chars - 40)
    return f"{text[:head]}… [+{len(text) - head} chars]"


def squash(text: str) -> str:
    """Collapse whitespace so a value fits on one line."""
    return " ".join((text or "").split())


_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str, max_len: int = 60) -> str:
    slug = _SLUG_RE.sub("-", (text or "").lower()).strip("-")
    return slug[:max_len].strip("-") or "untitled"


def bm25_rank(query: str, docs: Iterable[tuple[str, str]], limit: int) -> list[tuple[str, float]]:
    """Rank ``(key, text)`` documents against ``query`` with a small BM25.

    Good enough for the few hundred to few thousand entries a derived memory
    holds, and it needs no index or extra dependency.
    """
    q_terms = set(tokenize(query))
    if not q_terms:
        return []
    corpus = [(key, tokenize(text)) for key, text in docs]
    if not corpus:
        return []
    n_docs = len(corpus)
    avg_len = sum(len(toks) for _, toks in corpus) / n_docs or 1.0
    df: Counter[str] = Counter()
    for _, toks in corpus:
        df.update(set(toks) & q_terms)
    k1, b = 1.4, 0.75
    scored: list[tuple[str, float]] = []
    for key, toks in corpus:
        if not toks:
            continue
        tf = Counter(toks)
        score = 0.0
        for term in q_terms:
            if term not in tf:
                continue
            idf = math.log(1 + (n_docs - df[term] + 0.5) / (df[term] + 0.5))
            freq = tf[term]
            score += idf * (freq * (k1 + 1)) / (freq + k1 * (1 - b + b * len(toks) / avg_len))
        if score > 0:
            scored.append((key, score))
    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:limit]
