"""Independent approximations of documented mechanisms. See docs/FILTERS.md."""

from __future__ import annotations

import math
import re
from collections import Counter
from hashlib import sha256

from cutwitness.tokens import clip, count

_MASKS = (
    (re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}[T ]\d{2}:\d{2}:\d{2}[.,]?\d*\s*"), ""),
    (re.compile(r"(?i)[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}"), "<UUID>"),
    (re.compile(r"0x[\da-fA-F]+"), "<HEX>"),
    (re.compile(r"\b\d{4,}\b"), "<NUM>"),
    (re.compile(r"/[\w./-]+"), "<PATH>"),
)
_ERRORS = ("error", "fatal", "panic", "critical", "alert", "emerg", "severe")


def _normalize(line: str) -> str:
    for pattern, replacement in _MASKS:
        line = pattern.sub(replacement, line)
    return line.strip()


def rtk_log(text: str) -> str:
    """Count normalized messages per level, showing the first example of each group."""
    groups: dict[str, Counter[str]] = {"error": Counter(), "warn": Counter()}
    first: dict[tuple[str, str], str] = {}
    other: list[str] = []
    info_count = other_count = 0
    for line in text.splitlines():
        lower = line.lower()
        if any(word in lower for word in _ERRORS):
            level = "error"
        elif "warn" in lower or "notice" in lower:
            level = "warn"
        elif "info" in lower:
            info_count += 1
            continue
        else:
            if line.strip():
                other_count += 1
                if len(other) < 3 and line not in other:
                    other.append(line[:100])
            continue
        key = _normalize(line)
        groups[level][key] += 1
        first.setdefault((level, key), line[:100])

    rows = []
    for level, limit in (("error", 10), ("warn", 5)):
        freq = groups[level]
        if not freq:
            continue
        rows.append(f"[{level}] {freq.total()} events ({len(freq)} unique)")
        for key, n in freq.most_common(limit):
            rows.append((f"[×{n}] " if n > 1 else "") + first[level, key])
        if len(freq) > limit:
            rows.append(f"... +{len(freq) - limit} groups")
    if info_count:
        rows.append(f"[info] {info_count}")
    if other_count:
        rows.extend([f"[other] {other_count}", *other])
    result = "\n".join(rows)
    return result if count(result) <= count(text) else text


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


def scores(chunks: list[str], query: str) -> list[float]:
    """BM25 over a single invocation. Sorted terms keep ties stable across hash seeds."""
    terms = sorted(set(_words(query)))
    docs = [Counter(_words(chunk)) for chunk in chunks]
    sizes = [doc.total() for doc in docs]
    avg = sum(sizes) / max(1, len(docs)) or 1.0
    weights = {}
    for term in terms:
        hits = sum(term in doc for doc in docs)
        weights[term] = math.log((len(docs) + 1) / (hits + 0.5))
    return [
        sum(
            weights[t] * doc[t] * 2.2 / (doc[t] + 1.2 * (0.25 + 0.75 * n / avg))
            for t in terms
            if t in doc
        )
        for doc, n in zip(docs, sizes)
    ]


def pack(chunks: list[str], rank: list[float], budget: int, prefix: str = "") -> str:
    """Select by score then restore source order. Never trust additive token counts at seams."""
    room = budget - count(prefix)
    if room <= 0:
        return clip(prefix, budget)
    order = sorted(range(len(chunks)), key=lambda i: (rank[i], i), reverse=True)
    keep = []
    for i in order:
        cost = count(chunks[i]) + bool(keep)
        if cost <= room:
            keep.append(i)
            room -= cost
    while keep:
        result = prefix + "\n".join(chunks[i] for i in sorted(keep))
        if count(result) <= budget:
            return result
        keep.pop()
    return clip(prefix + (chunks[order[0]] if order else ""), budget)


def context_mode(text: str, question: str, budget: int) -> str:
    if count(text) <= budget:
        return text
    handle = sha256(text.encode("utf-8")).hexdigest()[:16]
    lines = text.splitlines()
    chunks = ["\n".join(lines[i : i + 4]) for i in range(0, len(lines), 4)]
    prefix = f"[[cw:{handle}]]\n"
    # Keep chunk selection independent of how the tokenizer splits different digests.
    if budget <= 24:
        return clip(prefix, budget)
    return pack(chunks, scores(chunks, question), budget - 24 + count(prefix), prefix)


def reread(text: str, query: str, budget: int = 128) -> str:
    """One read-only query against original lines. The caller controls the number of reads."""
    if not 1 <= budget <= 128:
        raise ValueError("Read budget must be between 1 and 128 tokens.")
    if count(text) <= budget:
        return text
    lines = text.splitlines()
    return pack(lines, scores(lines, query), budget)
