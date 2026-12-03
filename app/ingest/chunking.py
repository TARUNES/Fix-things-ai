"""Token-aware chunking (300-500 token target) using a word-based estimate."""

from __future__ import annotations

import re

TOKENS_PER_WORD = 1.3  # rough English estimate; good enough for sizing


def estimate_tokens(text: str) -> int:
    return int(len(text.split()) * TOKENS_PER_WORD) + 1


def chunk_text(text: str, max_tokens: int = 450, min_tokens: int = 300) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if estimate_tokens(text) <= max_tokens:
        return [text]
    # split on sentence ends / line breaks, keep units whole
    units = [u.strip() for u in re.split(r"(?<=[.!?])\s+|\n+", text) if u.strip()]
    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for unit in units:
        t = estimate_tokens(unit)
        if t > max_tokens:  # a single huge unit: hard split by words
            if current:
                chunks.append(" ".join(current))
                current, size = [], 0
            words = unit.split()
            step = int(max_tokens / TOKENS_PER_WORD)
            chunks += [" ".join(words[i : i + step]) for i in range(0, len(words), step)]
            continue
        if size + t > max_tokens and current:
            chunks.append(" ".join(current))
            current, size = [], 0
        current.append(unit)
        size += t
    if current:
        tail = " ".join(current)
        if chunks and estimate_tokens(tail) < min_tokens // 2 and (
            estimate_tokens(chunks[-1]) + estimate_tokens(tail) <= int(max_tokens * 1.15)
        ):
            chunks[-1] += " " + tail
        else:
            chunks.append(tail)
    return chunks
