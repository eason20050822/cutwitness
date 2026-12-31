"""V2-compatible control and single-log interventions. The schedule never accesses labels."""

from __future__ import annotations

import random
from dataclasses import dataclass
from time import perf_counter

from ..eval import protocol as v1
from ..filters import get_filter
from ..study import protocol as v2
from ..synthesis import frozen
from ..synthesis.gate import ARMS, MAX_READ, Decision, gate
from ..tokens import count
from . import SEED


@dataclass(frozen=True)
class Case:
    split: str
    job: v2.Job
    policy: str


def schedule():
    cases = []
    for split in ("recovery", "real"):
        for job in v2.schedule(split):
            if job.arm not in ARMS:
                continue
            cases.extend(Case(split, job, method) for method in ("host", "gate"))
            if job.arm == "rtk_log_ref":
                cases.append(Case(split, job, "auto"))
    if len(cases) != 616:
        raise ValueError("expected 44 pairs x 2 sides x 7 conditions")
    random.Random(SEED).shuffle(cases)
    return cases


def prepare(case):
    job = case.job
    if case.policy == "gate":
        return gate(job.text, job.question, job.arm)
    adapter = frozen() if case.policy == "auto" else get_filter(job.arm)
    view = adapter.run(job.text, job.question).text()
    if case.policy == "host" and view != job.view:
        raise ValueError("control view changed")
    return Decision(view, [], [], "", 0)


def follow(case, prepared, first):
    job = case.job
    if case.policy == "host":
        return v2.follow("recovery", job, first)
    if case.policy == "auto" or not prepared.extra:
        return "none", "", []
    extra = prepared.extra
    if count(extra) > MAX_READ or len(prepared.indices) not in (1, 2):
        raise ValueError("gate exceeded its line/token cap")
    instruction = (
        f"<read>\n{extra}\n</read>\nQuestion: {job.question}\nNo more reads. Reply YES or NO only."
    )
    return (
        "gate",
        extra,
        [
            *v1.request(job.pair, prepared.view),
            {"role": "assistant", "content": first},
            {"role": "user", "content": instruction},
        ],
    )


def derive(case, turns, prep_ms):
    job = case.job
    prepared = prepare(case)
    if not turns or turns[0]["messages"] != v1.request(job.pair, prepared.view):
        raise ValueError("initial prompt changed")
    first = v1.content(turns[0])
    cause, extra, messages = follow(case, prepared, first)
    if len(turns) != 1 + bool(messages) or (messages and turns[1]["messages"] != messages):
        raise ValueError("unexpected readback")
    truth = job.pair.truth(job.side)
    initial, answer = v1.answer(first), v1.answer(v1.content(turns[-1]))
    return dict(
        split=case.split,
        id=job.pair.id,
        side=job.side,
        question=job.question,
        base=job.arm,
        policy=case.policy,
        tool=job.pair.template.split("-")[0] if case.split == "real" else "synthetic",
        strict=job.strict,
        truth=truth,
        initial=initial,
        initial_correct=initial == truth,
        answer=answer,
        correct=answer == truth,
        cause=cause,
        extra=extra,
        read_tokens=count(extra),
        groups=prepared.groups,
        indices=prepared.indices,
        marker_tokens=prepared.marker_tokens,
        view_tokens=count(prepared.view),
        tokens=sum(map(v1.usage, turns)),
        prep_ms=prep_ms,
        turns=turns,
    )


def query(session, messages, start):
    response = session.chat(messages)
    return dict(
        messages=messages, response=response, elapsed_ms=round((perf_counter() - start) * 1000, 3)
    )


def measure(case, session):
    t = perf_counter()
    prepared = prepare(case)
    prep = round((perf_counter() - t) * 1000, 3)
    initial = v1.request(case.job.pair, prepared.view)
    turns = [query(session, initial, perf_counter())]
    start = perf_counter()
    _, _, messages = follow(case, prepared, v1.content(turns[0]))
    if messages:
        turns.append(query(session, messages, start))
    return derive(case, turns, prep)
