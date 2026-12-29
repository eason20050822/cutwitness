"""Build paired event tables before rendering either input.

Only the requested split is opened. Event subjects and states remain independent
of line formatting so deleting rows never requires parsing compressed evidence.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from importlib.resources import files
from random import Random
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from cutwitness.models import Event, Pair

Split = Literal["dev", "blind"]


class _Template(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suite: Literal["logs", "ci", "files", "jsonl"]
    mutation: Literal["owner", "state", "first", "last"]
    rows: int = Field(ge=4)
    subjects: list[str] = Field(min_length=2)
    states: tuple[str, str]
    messages: tuple[str, str] = ("", "")
    question: str
    render: str | dict[str, str]


@dataclass(frozen=True)
class _Record:
    subject: str
    state: str
    trace: str


def _render(spec: _Template, records: list[_Record]) -> list[Event]:
    events = []
    for seq, row in enumerate(records, 1):
        fields = {
            "subject": row.subject,
            "state": row.state,
            "trace": row.trace,
            "trace_suffix": f" trace={row.trace}" if row.trace else "",
            "seq": seq,
            "message": spec.messages[spec.states.index(row.state)],
        }
        if isinstance(spec.render, str):
            text = spec.render.format_map(fields)
        else:
            values = {k: v.format_map(fields) for k, v in spec.render.items()}
            text = json.dumps(values, separators=(",", ":"))
        events.append(Event(text=text, subject=row.subject, state=row.state))
    return events


def _build(spec: _Template, split: Split, index: int, variant: int) -> Pair:
    template = f"{split[0]}{index:02d}"
    flip = variant < 6
    suffix = f"f{variant}" if flip else f"i{variant - 6}"
    pair_id = f"{template}-{suffix}"
    rng = Random(f"cutwitness/v1/{pair_id}")
    positive, negative = spec.states
    target = spec.subjects[variant % len(spec.subjects)]
    others = [s for s in spec.subjects if s != target]
    positions = range(spec.rows)

    if pair_id == "d01-f0":
        # The published worked example fixes the key line at the end.
        left = [_Record(others[0], positive, "") for _ in positions]
        first, last = 0, spec.rows - 1
    else:
        first, last = sorted(rng.sample(positions, 2))
        left = [
            _Record(rng.choice(others), rng.choice(spec.states), str(rng.randrange(1000, 9000)))
            for _ in positions
        ]

    # Build one negative and one positive table. For chronological questions,
    # only swap the status order; the sequence numbers stay chronological.
    rule = spec.mutation if spec.mutation in ("first", "last") else "any"
    if rule == "any":
        if pair_id != "d01-f0" and rng.random() < 0.5:
            first, last = last, first
        left[first] = replace(left[first], subject=target, state=negative)
        if spec.mutation == "owner":
            left[last] = replace(left[last], state=positive)
        else:
            left[last] = replace(left[last], subject=target, state=negative)
        right = left.copy()
        right[last] = replace(left[last], subject=target, state=positive)
    else:
        critical, other = (first, last) if rule == "first" else (last, first)
        left[critical] = replace(left[critical], subject=target, state=negative)
        left[other] = replace(left[other], subject=target, state=positive)
        right = left.copy()
        right[critical] = replace(left[critical], state=positive)
        right[other] = replace(left[other], state=negative)

    # Balance both orientations across variants and both invariant answers.
    if (index + variant) % 2 == 0:
        left, right = right, left
    if not flip:
        right = left.copy()
        slot = rng.choice([i for i in positions if i not in (first, last)])
        right[slot] = replace(left[slot], trace=str(int(left[slot].trace) + 1))

    return Pair(
        id=pair_id,
        template=template,
        suite=spec.suite,
        split=split,
        kind="flip" if flip else "invariant",
        question=spec.question.format(subject=target),
        target=target,
        positive=positive,
        rule=rule,
        a=_render(spec, left),
        b=_render(spec, right),
    )


def pairs(split: Split = "dev") -> list[Pair]:
    """Return f0..f5 then i0..i1 for each template, in manifest order."""
    if split not in ("dev", "blind"):
        raise ValueError("Expected dev or blind")
    path = files(__package__).joinpath(split).joinpath("templates.json")
    specs = [_Template.model_validate(s) for s in json.loads(path.read_text(encoding="utf-8"))]
    return [
        _build(spec, split, index, variant)
        for index, spec in enumerate(specs, 1)
        for variant in range(8)
    ]
