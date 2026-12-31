"""V4 structural rule interpreter, kept separate from the frozen v3 grammar."""

from __future__ import annotations

from pathlib import Path
from time import perf_counter
from typing import Literal

from pydantic import Field, model_validator

from ...filters import get_filter
from ...models import Record, View
from ...tokens import count
from .slots import projection

NAME = "cegis_generic_v2"
CONFIG = Path(__file__).with_name(NAME + ".json")
RULES = ("presence", "polarity", "joint", "untyped", "record")


class Program(Record):
    schema_id: Literal["cutwitness/generic-v2"] = "cutwitness/generic-v2"
    rules: tuple[str, ...]
    limit: int = Field(ge=0, le=64)

    @model_validator(mode="after")
    def valid(self):
        if tuple(k for k in RULES if k in self.rules) != self.rules:
            raise ValueError("unknown, repeated or out-of-order structural selector")
        return self


def append(original, text, question, rules, limit):
    if not rules or original == text:
        return original
    value = original
    seen = set()
    ceiling = count(original) + limit
    for rule in rules:
        for fact in projection(text, question, rule):
            if fact not in seen:
                seen.add(fact)
                trial = value + ("\n[bind]" if value == original else "") + "\n" + fact
                if count(trial) <= ceiling:
                    value = trial
    return value


class Generic:
    name = NAME

    def __init__(self, program=None):
        self.program = program or Program.model_validate_json(CONFIG.read_bytes())
        self.base = get_filter("rtk_log_ref")

    def run(self, text, question=""):
        start = perf_counter()
        v = self.base.run(text, question)
        out = append(v.text(), text, question, self.program.rules, self.program.limit)
        return View(
            stdout=out.encode(),
            stderr=v.stderr,
            exit_code=v.exit_code,
            elapsed_ms=(perf_counter() - start) * 1000,
        )
