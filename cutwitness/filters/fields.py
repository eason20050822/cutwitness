"""Field-aware v1. Rules depend on rendered text only. See docs/FILTERS.md."""

from __future__ import annotations

import json
import re

from cutwitness.tokens import count

from .reference import pack, scores

_ENTITIES = ("worker", "request_id", "instance", "job", "stage", "build", "service", "task")
_VOLATILE = {"trace", "span", "timestamp", "seq", "runner", "artifact"}
_TAG = re.compile(r"\b(" + "|".join(_ENTITIES) + r")(?:=|\[)([\w./-]+)", re.I)
_PATH = re.compile(r"[\w.-]+(?:[\\/][\w.-]+)+\.\w+")
_CLOCK = re.compile(r"^(?:\d{4}-\d\d-\d\d[T ])?\d\d:\d\d:\d\d(?:[.,]\d+)?Z?\s+")
_METADATA = re.compile(r"\b(trace|span|timestamp|seq|runner|artifact)=\S+", re.I)
_DECORATION = re.compile(r"^\[run \d+\]\s*|(?<=^diff )\d+\s+|\s+on host-\S+$")
_LOCATION = re.compile(r"(?<=\w):\d+:\d+:")


def _project(line: str, terms: set[str]) -> tuple[str, str]:
    """Return the stream key and a line retaining its explicit subject and state."""
    if line.lstrip().startswith("{"):
        try:
            obj = json.loads(line)
        except ValueError:
            return "", line
        if isinstance(obj, dict):
            key = next((k for k in _ENTITIES if k in obj), None)
            if key:
                drop = _VOLATILE | {"id"}
                if {"status", "state"} & obj.keys():
                    drop = drop | {"note"}
                drop -= terms
                fields = {k: v for k, v in obj.items() if k not in drop}
                return f"{key}={obj[key]}", json.dumps(
                    fields, ensure_ascii=False, separators=(",", ":")
                )
        return "", line

    match = _TAG.search(line) or _PATH.search(line)
    if not match:
        return "", line
    projected = _CLOCK.sub("", line)
    projected = _METADATA.sub(lambda m: m[0] if m[1].lower() in terms else "", projected)
    projected = _DECORATION.sub("", projected)
    projected = _LOCATION.sub(":", projected)
    projected = re.sub(r"\s+#\d+\s+", " ", projected)
    return match[0], projected.strip()


def field_aware(text: str, question: str, budget: int) -> str:
    terms = set(re.findall(r"\w+", question.lower()))
    rows: list[str] = []
    counts: list[int] = []
    first: dict[str, int] = {}
    last: dict[str, int] = {}
    for raw in text.splitlines():
        subject, line = _project(raw, terms)
        previous = last.get(subject)
        # Run-length encode *within* each subject's history. A→B→A stays three runs.
        if previous is not None and rows[previous] == line:
            counts[previous] += 1
            continue
        first.setdefault(subject, len(rows))
        last[subject] = len(rows)
        rows.append(line)
        counts.append(1)
    rows = [f"[×{n}] {row}" if n > 1 else row for n, row in zip(counts, rows)]
    result = "\n".join(rows)
    if count(result) <= budget:
        return result
    rank = scores(rows, question)
    # Reserve the first and last observation of each stream before filling the gaps.
    bonus = max(rank, default=0.0) + 1
    for i in set(first.values()) | set(last.values()):
        rank[i] += bonus
    return pack(rows, rank, budget, "[...]\n")
