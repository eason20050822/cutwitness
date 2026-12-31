"""Paired totals and the entire predeclared budget curve. No tuning on the test split."""

from collections import Counter, defaultdict
from functools import lru_cache
from random import Random

from ..corpus import real_world, synthetic
from ..filters import get_filter
from ..study_v3.cpu import measure
from ..study_v3.stats import interval
from ..synthesis import frozen
from ..synthesis.generic import Generic, Program
from ..synthesis.generic.learn import fit
from . import N_BOOT, SEED


@lru_cache(maxsize=8)
def samples(n, width=1):
    rng = Random(SEED)
    if width == 1:
        return [rng.choices(range(n), k=n) for _ in range(N_BOOT)]
    if n != 6 * width:
        raise ValueError("invalid tool cohorts")
    return [
        [
            t * width + j
            for t in rng.choices(range(6), k=6)
            for j in rng.choices(range(width), k=width)
        ]
        for _ in range(N_BOOT)
    ]


def rates(rows):
    raw = sum(sum(r["raw"]) for r in rows)
    visible = sum(sum(r["visible"]) for r in rows)
    flips = sum(x["kind"] == "flip" for x in rows)
    strict = sum(x["grade"] == "strict" for x in rows)
    return dict(
        pairs=len(rows),
        strict=strict,
        flips=flips,
        rate=strict / flips,
        raw=raw,
        visible=visible,
        saving=1 - visible / raw,
        drift=sum(x["grade"] == "invariant_break" for x in rows),
    )


def describe(rows, reference, width):
    blocks = defaultdict(list)
    for r, b in zip(rows, reference, strict=True):
        if r["id"] != b["id"]:
            raise ValueError("unpaired observations")
        key = r["id"] if width > 1 else r["template"]
        blocks[key].append(
            (
                int(r["grade"] == "strict"),
                int(r["kind"] == "flip"),
                sum(r["visible"]),
                sum(r["raw"]),
                int(b["grade"] == "strict"),
                sum(b["visible"]),
            )
        )
    clusters = [tuple(map(sum, zip(*blocks[k], strict=True))) for k in sorted(blocks)]
    boot = []
    for draw in samples(len(clusters), width):
        bad, n, out, raw, prior, prev = map(sum, zip(*(clusters[i] for i in draw), strict=True))
        boot.append((bad / n, 1 - out / raw, (bad - prior) / n, (prev - out) / raw))
    keys = ("rate", "saving", "rate_vs_v3", "saving_vs_v3")
    ci = {key: interval(x[j] for x in boot) for j, key in enumerate(keys)}
    return dict(**rates(rows), ci=ci)


def evaluate(items, width=1):
    if width > 1:
        counts = Counter(p.template.split("-")[0] for p in items)
        if len(counts) != 6 or set(counts.values()) != {width}:
            raise ValueError("incomplete tool groups")
        items = sorted(items, key=lambda p: p.id)
        if any(
            len({p.template.split("-")[0] for p in items[i : i + width]}) != 1
            for i in range(0, len(items), width)
        ):
            raise ValueError("interleaved tool groups")
    baseline = frozen()
    model = Generic()
    arms = [get_filter(n) for n in ("rtk_log_ref", "head_tail", "field_aware_v1")] + [
        baseline,
        model,
    ]
    rows = {a.name: measure(items, a) for a in arms}
    summary = {k: describe(v, rows[baseline.name], width) for k, v in rows.items()}
    curve = []
    for cap in range(0, 65, 4):
        trial = Generic(Program(rules=model.program.rules, limit=cap))
        curve.append(dict(limit=cap, **rates(measure(items, trial))))
    best = []
    for p in sorted(curve, key=lambda v: (v["visible"], v["strict"], v["limit"])):
        if not best or p["strict"] < best[-1]["strict"]:
            best.append(p)
    if any(curve[-1][k] != summary[model.name][k] for k in rates(rows[model.name])):
        raise ValueError("frozen point mismatch")
    return dict(rows=rows, summary=summary, curve=curve, frontier=best)


def historical():
    program, cert = fit()
    if program != Generic().program:
        raise ValueError("dev-only fit changed")
    return dict(
        certificate=cert,
        dev=evaluate(synthetic.pairs("dev")),
        blind=evaluate(synthetic.pairs("blind")),
        real=evaluate(real_world.pairs(), 4),
    )
