"""Post-hoc inspection only. This file may read event labels and cannot influence inference."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .study.protocol import schedule


def groups(rows):
    result = defaultdict(dict)
    for r in rows:
        if r["split"] == "recovery" and r["policy"] in ("host", "gate"):
            condition = (r["policy"], r["side"])
            key = r["id"], r["base"]
            if condition in result[key]:
                raise ValueError("duplicate observation")
            result[key][condition] = r
    if len(result) != 60 or any(len(v) != 4 for v in result.values()):
        raise ValueError("incomplete recovery ledger")
    return result


def inspect_side(j, control, marked, fresh=None):
    events = getattr(j.pair, j.side)
    relevant = [i for i, e in enumerate(events) if e.subject == j.pair.target and e.relevant]
    if j.pair.rule == "first":
        relevant = relevant[:1]
    elif j.pair.rule == "last":
        relevant = relevant[-1:]
    elif j.pair.truth(j.side):
        relevant = [i for i in relevant if events[i].state == j.pair.positive]

    def line(i):
        return dict(
            index=i,
            text=events[i].text,
            subject=events[i].subject,
            target=events[i].subject == j.pair.target,
            decisive=i in relevant,
            shown=events[i].text in j.view,
        )

    record = dict(
        side=j.side,
        truth=control["truth"],
        initial=control["initial"],
        marked=marked["initial"],
        final=marked["answer"],
        evidence=[line(i) for i in relevant],
        retrieved=[line(i) for i in marked["indices"]],
    )
    if fresh:
        rerun = fresh["host", j.side]
        branch = rerun["anchor"]
        decision = branch["decision"]
        record["current"] = dict(
            first=rerun["initial"],
            gate=fresh["gate", j.side]["answer"],
            anchor=branch["answer"],
            reason=decision["reason"],
            extra=decision["extra"],
        )
    return record


def failures(previous, current=None):
    original = groups(previous)
    now = groups(current) if current is not None else None
    jobs = {(j.pair.id, j.arm, j.side): j for j in schedule("recovery")}
    result = []
    for (idx, base), group in sorted(original.items()):
        if not all(group["host", s]["initial_correct"] for s in "ab"):
            continue
        if all(group["gate", s]["correct"] for s in "ab"):
            continue
        job = jobs[idx, base, "a"]
        marked_ok = all(group["gate", s]["initial_correct"] for s in "ab")
        sides = [
            inspect_side(
                jobs[idx, base, s],
                group["host", s],
                group["gate", s],
                now[idx, base] if now else None,
            )
            for s in "ab"
        ]
        result.append(
            dict(
                id=idx,
                base=base,
                question=job.question,
                target=job.pair.target,
                rule=job.pair.rule,
                stage="continuation" if marked_ok else "marked",
                sides=sides,
            )
        )
    return result


def main():
    root = Path("benchmarks")
    v3 = json.loads((root / "v3_llm.json").read_bytes())["rows"]
    v4 = root / "v4_llm.json"
    print(
        json.dumps(
            failures(v3, json.loads(v4.read_bytes())["rows"] if v4.exists() else None),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
