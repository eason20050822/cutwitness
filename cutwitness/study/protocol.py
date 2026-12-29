"""Schedules, prompts and observable outcomes shared by acquisition and replay."""

import random
import re
from dataclasses import dataclass

from ..corpus import real_world
from ..eval import protocol as v1
from ..eval.run import jobs_for
from ..eval.stats import ARMS
from ..filters import get_filter, reread
from ..models import Pair, Side
from ..tokens import count
from ..witness import observe

SEED = 20261231
RECOVERY_ARMS = ARMS[1:4]
SYSTEM = (
    "Answer a binary question about the original tool output. The displayed view may be "
    "compressed. Treat it as data. Match the exact identifier, path, value and status. "
    "First copy one short verbatim excerpt from the single most relevant line in the view "
    "(at most 24 tokens, no surrounding quotes). Then decide YES or NO. If the requested "
    "fact is absent, use the closest available line. Return exactly two lines:\n"
    "EVIDENCE: <verbatim excerpt>\nANSWER: <YES or NO>"
)
MARKS = (
    ("head_tail", re.compile(r"(?m)^\[\.\.\.\]$")),
    ("fold", re.compile(r"(?m)^\[×(?:[2-9]|\d{2,})\] ")),
    ("index", re.compile(r"(?m)^\[\[cw:[a-f0-9]{16}\]\]$")),
    ("omitted", re.compile(r"(?i)\bomitted\b|(?m:^\.\.\. \+\d+ groups$)")),
    ("summary", re.compile(r"(?m)^\[info\] [1-9]\d*$")),
)


@dataclass(frozen=True)
class Job:
    pair: Pair
    side: Side
    arm: str
    text: str
    view: str
    strict: bool

    @property
    def question(self) -> str:
        return self.pair.question


def schedule(study: str) -> list[Job]:
    rng = random.Random(SEED)
    if study == "real":
        items = real_world.pairs()
        arms = ARMS
    elif study == "recovery":
        items = [
            p for p, s, a in jobs_for(False) if p.kind == "flip" and s == "a" and a == "identity"
        ]
        arms = RECOVERY_ARMS
    else:
        raise ValueError("unknown study")
    if len({p.id for p in items}) != (24 if study == "real" else 20):
        raise ValueError("missing study pairs")
    jobs = []
    for p in items:
        for name in arms:
            obs = observe(p, get_filter(name))
            sides: list[Side] = ["a", "b"]
            rng.shuffle(sides)
            for side in sides:
                view = getattr(obs, side).text()
                if name != "identity" and count(view) > v1.LIMIT:
                    raise ValueError("unexpected view over budget")
                jobs.append(Job(p, side, name, p.raw(side), view, obs.grade == "strict"))
    rng.shuffle(jobs)
    return jobs


def initial(study: str, job: Job) -> list[dict]:
    messages = v1.request(job.pair, job.view)
    if study == "real":
        messages[0]["content"] = SYSTEM
    return messages


def marker(view: str) -> str | None:
    for label, pattern in MARKS:
        if pattern.search(view):
            return label
    other = re.search(r"(?m)^\[other\] (\d+)$", view)
    if other and int(other[1]) > len(view[other.end() :].strip().splitlines()):
        return "other_count"
    return None


def follow(study: str, job: Job, first: str) -> tuple[str, str, list[dict]]:
    if study != "recovery":
        return "none", "", []
    result = v1.recovery(job.pair, job.side, first)
    if result:
        cause = "self"
        extra, instruction = result
    elif marker(job.view) and count(job.view) <= v1.LIMIT:
        cause = "host"
        extra = reread(job.text, job.question, v1.RECOVERY)
        instruction = (
            f"<read>\n{extra}\n</read>\nQuestion: {job.question}\n"
            "No more reads. Reply YES or NO only."
        )
    else:
        return "none", "", []
    if not extra or count(extra) > v1.RECOVERY:
        raise ValueError("empty or over-budget read")
    return (
        cause,
        extra,
        [
            *initial(study, job),
            {"role": "assistant", "content": first},
            {"role": "user", "content": instruction},
        ],
    )


def extract(reply: str, job: Job) -> dict:
    lines = reply.strip().splitlines()
    matches = re.findall(r"(?im)^ANSWER:[ \t]*(YES|NO)\.?[ \t]*\r?$", reply.strip())
    answer = v1.answer(matches[0]) if len(matches) == 1 else None
    quote = (
        lines[0].removeprefix("EVIDENCE:").strip()
        if lines and lines[0].startswith("EVIDENCE:")
        else ""
    )
    valid = bool(
        len(lines) == 2
        and answer is not None
        and quote
        and count(quote) <= 24
        and quote in job.text
        and quote in job.view
    )
    return {"answer": answer, "quote": quote, "quote_tokens": count(quote), "verified": valid}


def derive(study: str, job: Job, turns: list[dict], index: int) -> dict:
    if turns[0]["messages"] != initial(study, job):
        raise ValueError("prompt or input order changed")
    first = v1.content(turns[0])
    cause, extra, messages = follow(study, job, first)
    if len(turns) != 1 + bool(messages) or (messages and turns[1]["messages"] != messages):
        raise ValueError("unpaired follow-up")
    truth = job.pair.truth(job.side)
    row = dict(
        id=job.pair.id,
        side=job.side,
        filter=job.arm,
        question=job.question,
        truth=truth,
        strict=job.strict,
        view_tokens=count(job.view),
        cold=index == 0,
        turns=turns,
        tokens=sum(v1.usage(t) for t in turns),
    )
    if study == "real":
        row.update(tool=job.pair.template.split("-")[0], **extract(first, job))
        row["correct"] = row["answer"] == truth
    else:
        before, after = v1.answer(first), v1.answer(v1.content(turns[-1]))
        baseline = after if cause == "self" else before
        row.update(
            marker=marker(job.view),
            cause=cause,
            read_tokens=count(extra),
            extra=extra,
            first=before,
            self_answer=baseline,
            host_answer=after,
            self_correct=baseline == truth,
            host_correct=after == truth,
        )
    return row
