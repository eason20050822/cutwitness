"""Counterbalanced v2/v4 shared initial and separate v3 marked initial."""

from __future__ import annotations

import random
from dataclasses import dataclass
from time import perf_counter

from ..eval import protocol as v1
from ..filters import get_filter
from ..study import protocol as v2
from ..study_v3 import protocol as v3
from ..synthesis.gate import ARMS
from ..witness import observe
from . import SEED
from .anchor import continuation, decide


@dataclass(frozen=True)
class Session:
    population: str
    case: v3.Case
    anchor_first: bool


def schedule(new):
    rng = random.Random(SEED)
    cases = []
    for split, n in (("recovery", 20), ("real", 24), ("new", 30)):
        if split == "new":
            jobs = []
            for p in new:
                for arm in ARMS:
                    obs = observe(p, get_filter(arm))
                    for side in ("a", "b"):
                        jobs.append(
                            v2.Job(
                                p,
                                side,
                                arm,
                                p.raw(side),
                                getattr(obs, side).text(),
                                obs.grade == "strict",
                            )
                        )
        else:
            jobs = [j for j in v2.schedule(split) if j.arm in ARMS]
        if len(jobs) != n * 6 or len({j.pair.id for j in jobs}) != n:
            raise ValueError("missing pair / base / side")
        for job in jobs:
            if v1.count(job.view) > v1.LIMIT:
                raise ValueError("unexpected baseline overflow")
            for method in ("host", "gate"):
                case = v3.Case("real" if split == "new" else split, job, method)
                cases.append(Session(split, case, bool(rng.getrandbits(1))))
    rng.shuffle(cases)
    return cases


def anchor_follow(job, turn):
    first = v1.content(turn)
    d = decide(job.text, job.question, job.arm, job.view, first)
    return d, continuation(turn["messages"], job.question, first, d)


def derive(session, turns, prep, extra_turn, anchor_ms):
    case = session.case
    row = v3.derive(case, turns, prep)
    row.update(split=session.population, anchor_first=session.anchor_first)
    if case.policy == "host":
        decision, messages = anchor_follow(case.job, turns[0])
        if bool(messages) != (extra_turn is not None) or (
            messages and extra_turn["messages"] != messages
        ):
            raise ValueError("v4 branch or continuation mismatch")
        response = v1.answer(v1.content(extra_turn or turns[0]))
        row["anchor"] = dict(
            decision=decision,
            turn=extra_turn,
            prep_ms=anchor_ms,
            answer=response,
            correct=response == row["truth"],
        )
    elif extra_turn or anchor_ms:
        raise ValueError("unexpected intervention on marked branch")
    return row


def measure(job, server):
    case = job.case
    start = perf_counter()
    prepared = v3.prepare(case)
    prep = round((perf_counter() - start) * 1000, 3)
    prompt = v1.request(case.job.pair, prepared.view)
    turns = [v3.query(server, prompt, perf_counter())]
    extra_turn = None
    anchor_ms = 0
    order = ["anchor", "host"] if job.anchor_first else ["host", "anchor"]
    for method in order:
        if method == "anchor":
            if case.policy != "host":
                continue
            start = perf_counter()
            _, messages = anchor_follow(case.job, turns[0])
            anchor_ms = round((perf_counter() - start) * 1000, 3)
            if messages:
                extra_turn = v3.query(server, messages, start)
        else:
            start = perf_counter()
            _, _, messages = v3.follow(case, prepared, v1.content(turns[0]))
            if messages:
                turns.append(v3.query(server, messages, start))
    return derive(job, turns, prep, extra_turn, anchor_ms)
