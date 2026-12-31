"""Closed vocabulary of structural selectors. No value literals or learned regexes."""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache

KEY = r"[A-Za-z_][\w.-]{0,47}"
PAIR = re.compile(
    rf"""(?<![\w./\\-])["']?({KEY})["']?\s*(?:=|:(?!:))\s*(?:"([^"]*)"|'([^']*)'|([^\s,;}}\]]+))"""
)
BRACKET = re.compile(rf"\b({KEY})\[([\w.-]+)\]")
TYPES = {
    "@http": r'\bHTTP(?:/\d(?:\.\d)?"?)?(?:\s+status)?[\s/]+([1-5]\d\d)\b',
    "@path": r"(?<![\w/])((?:[a-zA-Z]:)?(?:[\w.-]*[/\\])+[\w.-]+)(?![\w/\\])",
    "@test": r"\b((?:[\w./\\-]+::)*test_[\w.-]+(?:\[[^\]\s]+\])?)",
    "@host": r"\b((?:worker|host|node|pod|runner)[-:#][\w.-]+)\b",
    "@mode": r"\bmode\s+([0-7]{6})\b",
    "@diagnostic": r"\b([A-Z]{1,4}\d{3,5})\b",
    "@verdict": (
        r"(?<![=:\w])((?:pass|fail|skip|reject|accept|deni)(?:ed|ped|ure)?"
        r"|ok|denied|down|live|success|timeout|error|fatal|panic|warn(?:ing)?)\b"
    ),
}
PATTERNS = {k: re.compile(v, 0 if k == "@diagnostic" else re.I) for k, v in TYPES.items()}
VOLATILE = {"timestamp", "ts", "trace", "trace_id", "span", "span_id", "time", "seq", "nonce"}
OUTCOMES = {
    "exit",
    "code",
    "status",
    "state",
    "result",
    "decision",
    "outcome",
    "rc",
    "returncode",
    "mode",
    "@http",
    "@mode",
    "@diagnostic",
    "@verdict",
}


@lru_cache(maxsize=32768)
def fields(line: str) -> tuple[tuple[str, str], ...]:
    pairs = []
    spans = []
    for m in PAIR.finditer(line):
        spans.append(m.span())
        key = m[1].lower()
        if key not in VOLATILE and key not in {"http", "https"}:
            value = next(v for v in m.groups()[1:] if v is not None)
            if len(value) <= 100:
                pairs.append((key, value))
    pairs.extend((m[1].lower() + "[]", m[2]) for m in BRACKET.finditer(line))
    for key, pattern in PATTERNS.items():
        for m in pattern.finditer(line):
            if key == "@path" and m[1].lower().startswith("http/"):
                continue
            if key == "@verdict" and any(i <= m.start() < j for i, j in spans):
                continue
            pairs.append((key, m[1]))
    return tuple(pairs)


def signatures(left: str, right: str) -> set[str]:
    a, b = Counter(fields(left)), Counter(fields(right))
    return {k for k, _ in list(a - b) + list(b - a)}


def valid(key: str) -> bool:
    return key in TYPES or bool(re.fullmatch(rf"{KEY}(?:\[\])?", key))


@lru_cache(maxsize=8192)
def mentioned(value: str, question: str) -> bool:
    return bool(
        value and re.search(r"(?<![\w.-])" + re.escape(value) + r"(?![\w-])", question, re.I)
    )


def anchors(row: tuple, question: str) -> tuple:
    return tuple((k, v) for k, v in row if k not in OUTCOMES and mentioned(v, question))


def label(key: str, value: str) -> str:
    if key.endswith("[]"):
        return f"{key[:-2]}[{value}]"
    return f"{key.removeprefix('@')}={value}"
