"""Static views of the registered cohorts. Every answer stays linked to a measured turn."""

import json
from pathlib import Path

from .corpus import real_world, synthetic
from .cost_bounds import supplemental
from .postmortem import failures
from .study_v4 import capture
from .study_v4.run import metadata
from .synthesis.generic import NAME, Generic
from .witness import observe


def preview(pairs, study):
    generic = Generic()
    original = {r["id"]: r for r in study["rows"]["cegis_auto_v1"]}
    items = []
    for p, row in zip(
        sorted(pairs, key=lambda p: p.id),
        sorted(study["rows"][NAME], key=lambda r: r["id"]),
        strict=True,
    ):
        obs = observe(p, generic)
        if obs.grade != row["grade"] or p.id != row["id"]:
            raise ValueError("unverified preview")
        items.append(
            dict(
                **row,
                question=p.question,
                before=original[p.id]["grade"],
                views=[obs.a.text(), obs.b.text()],
                diff=[[a.text, b.text] for a, b in zip(p.a, p.b, strict=True) if a.text != b.text],
            )
        )
    return dict(
        items=items, summary=study["summary"], curve=study["curve"], frontier=study["frontier"]
    )


def viewer(bench: Path, previous):
    def read(name):
        return json.loads((bench / name).read_bytes())

    historical = read("v4_historical_cpu.json")
    llm = read("v4_llm.json")
    new = read("v4_cpu.json")
    capture_file = bench / capture.DATA.name
    raw = read(capture.DATA.name)
    if llm["metadata"] != new["metadata"] or new["metadata"] != metadata(
        raw["commit"], capture_file
    ):
        raise ValueError("CPU, model, source or capture mismatch")
    pairs = capture.validate(raw, raw["commit"])
    rows = []
    for rec in raw["records"]:
        p = rec["plan"]
        rows.append(
            dict(
                id=p["id"],
                tool=p["tool"],
                version=raw["versions"][p["tool"]],
                argv=rec["argv"],
                target=p["target"],
                question=p["question"],
                sides=[
                    dict(
                        stdout=capture.decode(s)[0].decode(),
                        stderr=capture.decode(s)[1].decode(),
                        exit=s["exit_code"],
                        events=s["events"],
                        replica=s["replica"],
                    )
                    for s in rec["sides"]
                ],
            )
        )
    return dict(
        commit=raw["commit"],
        captures=rows,
        certificate=historical["certificate"],
        cpu=dict(
            dev=preview(synthetic.pairs("dev"), historical["dev"]),
            blind=preview(synthetic.pairs("blind"), historical["blind"]),
            real=preview(real_world.pairs(), historical["real"]),
            new=preview(pairs, new["new"]),
        ),
        harms=failures(previous["rows"], llm["rows"]),
        bounds=supplemental(llm),
        llm=llm,
    )
