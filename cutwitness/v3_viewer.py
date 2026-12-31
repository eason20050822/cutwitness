"""Validated, deterministic projections for the online and portable lab."""

import json
from pathlib import Path

from .corpus import real_world, synthetic
from .filters import get_filter
from .study_v3.cpu import experiment
from .study_v3.run import check_llm, metadata
from .synthesis import NAME, Patched, PreservationPatch, frozen
from .witness import observe
from .witness.ddmin import select


def transitions(certificate, dev):
    rules = []
    base = get_filter(certificate["base"])
    result = []
    for turn in certificate["rounds"]:
        winner = next(t for t in turn["trials"] if t["key"] == turn["chosen"])
        before = Patched(base, PreservationPatch(base=base.name, rules=rules))
        rules.append(winner["key"])
        after = Patched(base, PreservationPatch(base=base.name, rules=rules))
        witnesses = []
        for example in turn["counterexamples"]:
            if example["id"] not in winner["gain"]:
                continue
            small = select(dev[example["id"]], example["kept"])
            old = observe(small, before)
            new = observe(small, after)
            if old.grade != "strict" or new.grade != "clear":
                raise ValueError("unverified change in the viewer")
            witnesses.append(
                dict(**example, previous=old.a.text(), kept_views=[new.a.text(), new.b.text()])
            )
        witnesses.sort(key=lambda w: winner["key"] not in w["candidates"])
        result.append(
            dict(
                key=winner["key"], delta=winner["delta"], examples=witnesses, trials=turn["trials"]
            )
        )
    return result


def preview(pairs, table):
    result = []
    adapter = frozen()
    for p in pairs:
        record = next(x for x in table["rows"][NAME] if x["id"] == p.id)
        original = observe(p, adapter.base)
        repaired = observe(p, adapter)
        if repaired.grade != record["grade"]:
            raise ValueError("patch preview differs from study")
        result.append(
            dict(
                id=p.id,
                question=p.question,
                before=original.grade,
                after=repaired.grade,
                kind=p.kind,
                raw=record["raw"],
                visible=record["visible"],
                change=[
                    [a.text, b.text] for a, b in zip(p.a, p.b, strict=True) if a.text != b.text
                ],
                views=[repaired.a.text(), repaired.b.text()],
            )
        )
    return result


def viewer(bench: Path):
    data = json.loads((bench / "v3_cpu.json").read_bytes())
    if data != dict(metadata=metadata(), **experiment()):
        raise ValueError("stale synthesis or CPU report")
    llm = json.loads((bench / "v3_llm.json").read_bytes())
    check_llm(llm)
    splits = dict(
        dev=synthetic.pairs("dev"), blind=synthetic.pairs("blind"), real=real_world.pairs()
    )
    cert = data["certificate"]
    return dict(
        certificate=cert,
        transitions=transitions(cert, {p.id: p for p in splits["dev"]}),
        cpu={
            k: dict(summary=data[k]["summary"], items=preview(items, data[k]))
            for k, items in splits.items()
        },
        llm=llm,
    )
