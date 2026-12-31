"""A small, data-only DSL for augmenting arbitrary text compressors."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Literal

from pydantic import Field, model_validator

from ..filters import Filter, get_filter
from ..models import Record, View
from ..tokens import count
from .features import OUTCOMES, anchors, fields, label, valid

NAME = "cegis_auto_v1"
FROZEN = Path(__file__).with_name(NAME + ".json")


class PreservationPatch(Record):
    schema_id: Literal["cutwitness/preservation-v1"] = "cutwitness/preservation-v1"
    base: str = Field(min_length=1)
    rules: tuple[str, ...] = Field(max_length=64)
    limit: int = Field(default=64, ge=1, le=384)

    @model_validator(mode="after")
    def structural_only(self):
        if len(set(self.rules)) != len(self.rules) or not all(map(valid, self.rules)):
            raise ValueError("only unique, structural field selectors are allowed")
        return self

    @classmethod
    def load(cls, path: Path):
        return cls.model_validate_json(path.read_bytes())


@lru_cache(maxsize=8192)
def project(text: str, question: str, key: str) -> tuple[str, ...]:
    """Keep target bindings + outcome in source order. Never render a raw fallback."""
    rows = [row for row in map(fields, text.splitlines()) if any(k == key for k, _ in row)]
    bound = [(anchors(row, question), row) for row in rows]
    use_anchor = any(a for a, _ in bound)
    # If a query names a specific key=value, skip rows with other values of that key.
    required = [(k, v) for k, v in fields(question.rstrip("?.!")) if k not in OUTCOMES]
    entries = []
    for anchor, row in bound:
        if use_anchor and not anchor:
            continue
        if any(any(k == rk for k, _ in row) and (rk, rv) not in row for rk, rv in required):
            continue
        facts = [*anchor, *((k, v) for k, v in row if k == key or k in OUTCOMES)]
        entry = " ".join(dict.fromkeys(label(k, v) for k, v in facts))
        if entry:
            entries.append(entry)
    if re.search(r"\b(first|earliest)\b", question, re.I):
        return tuple(entries[:1])
    if re.search(r"\b(last|latest|final)\b", question, re.I):
        return tuple(entries[-1:])
    return tuple(dict.fromkeys(entries))


class Patched:
    def __init__(self, base: Filter, patch: PreservationPatch, name: str = "patched"):
        if patch.base != base.name:
            raise ValueError("patch base does not match the explicitly supplied filter")
        self.base, self.patch, self.name = base, patch, name

    def run(self, text: str, question: str = "") -> View:
        start = perf_counter()
        view = self.base.run(text, question)
        if not self.patch.rules or view.stdout == text.encode():
            return view
        original = view.text()
        cap = count(original) + self.patch.limit
        suffix = ""
        seen = set()
        for rule in self.patch.rules:
            for line in project(text, question, rule):
                if line in seen:
                    continue
                seen.add(line)
                candidate = (suffix or "\n[keep]") + "\n" + line
                if count(original + candidate) <= cap:
                    suffix = candidate
        return View(
            stdout=view.stdout + suffix.encode(),
            stderr=view.stderr,
            exit_code=view.exit_code,
            elapsed_ms=(perf_counter() - start) * 1000,
        )


def frozen() -> Patched:
    patch = PreservationPatch.load(FROZEN)
    return Patched(get_filter(patch.base), patch, NAME)
