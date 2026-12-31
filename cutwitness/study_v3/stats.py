"""Paired cluster inference. Bootstrap all differences and nonlinear costs on the same draws."""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from functools import lru_cache

from ..synthesis.gate import ARMS
from . import RESAMPLES, SEED


@lru_cache(maxsize=5)
def draws(n, real):
    rng = random.Random(SEED)
    if real:
        if n != 24:
            raise ValueError("expected 24 real pairs")
        return [
            [t * 4 + i for t in rng.choices(range(6), k=6) for i in rng.choices(range(4), k=4)]
            for _ in range(RESAMPLES)
        ]
    return [rng.choices(range(n), k=n) for _ in range(RESAMPLES)]


def interval(values):
    vs = sorted(x for x in values if x is not None)
    return [vs[int((len(vs) - 1) * q)] for q in (0.025, 0.975)] if len(vs) == RESAMPLES else None


def pair_change(source, target):
    """Two lists of A/B outcomes. Accumulate exact microseconds, round only for presentation."""
    before = all(x[0] for x in source)
    after = all(x[0] for x in target)
    gain = sum(not a[0] and b[0] for a, b in zip(source, target, strict=True))
    loss = sum(a[0] and not b[0] for a, b in zip(source, target, strict=True))
    a_cost = list(map(sum, zip(*source, strict=True)))
    b_cost = list(map(sum, zip(*target, strict=True)))
    return (
        1,
        int(before),
        int(after),
        int(not before and after),
        int(before and not after),
        a_cost[0],
        b_cost[0],
        gain,
        loss,
        *[b - a for a, b in zip(a_cost[1:], b_cost[1:], strict=True)],
    )


def metrics(totals):
    n, a, b, gain, loss, sa, sb, sg, sl, prompt, output, us, prep = totals
    net = b - a
    ms = us / 1000
    end = (us + prep) / 1000
    return dict(
        n=n,
        before=a,
        after=b,
        gained=gain,
        lost=loss,
        net=net,
        before_rate=a / n,
        rate=b / n,
        delta=net / n,
        correct=sb,
        previous=sa,
        accuracy=sb / (2 * n),
        single_delta=(sb - sa) / (2 * n),
        single_gained=sg,
        single_lost=sl,
        input=prompt,
        output=output,
        ms=ms,
        end_ms=end,
        input_per_net=prompt / net if net > 0 else None,
        output_per_net=output / net if net > 0 else None,
        total_per_net=(prompt + output) / net if net > 0 else None,
        ms_per_net=ms / net if net > 0 else None,
        end_ms_per_net=end / net if net > 0 else None,
    )


def outcome(row, first):
    turns = row["turns"][:1] if first else row["turns"]
    correct = row["initial_correct"] if first else row["correct"]
    return (
        int(correct),
        sum(t["response"]["usage"]["prompt_tokens"] for t in turns),
        sum(t["response"]["usage"]["completion_tokens"] for t in turns),
        sum(round(t["elapsed_ms"] * 1000) for t in turns),
        round(row["prep_ms"] * 1000),
    )


def aggregate(changes, samples):
    def totals(values):
        return tuple(map(sum, zip(*values, strict=True)))

    units = [totals(group) for group in changes]
    result = metrics(totals(units))
    boot = [metrics(totals([units[i] for i in draw])) for draw in samples]
    result["nonpositive_draws"] = sum(b["net"] <= 0 for b in boot)
    result["ci"] = {
        k: interval(b[k] for b in boot) for k in result if k not in ("n", "nonpositive_draws")
    }
    return result


def comparisons(rows, split):
    by_id = defaultdict(dict)
    for r in rows:
        key = (r["base"], r["policy"], r["side"])
        if key in by_id[r["id"]]:
            raise ValueError("duplicate condition")
        by_id[r["id"]][key] = r
    groups = [
        by_id[k] for k in sorted(by_id, key=lambda k: (next(iter(by_id[k].values()))["tool"], k))
    ]
    real = split == "real"
    if len(groups) != (24 if real else 20) or any(len(g) != 14 for g in groups):
        raise ValueError("unpaired conditions")
    if real:
        tools = Counter(next(iter(g.values()))["tool"] for g in groups)
        if len(tools) != 6 or set(tools.values()) != {4}:
            raise ValueError("tool clusters missing")
    samples = draws(len(groups), real)
    result = {}
    for arm in ("pooled", *ARMS):
        bases = ARMS if arm == "pooled" else (arm,)
        comparisons = [
            ("host", "first"),
            ("gate", "first"),
            ("gate", "marked"),
            ("marked", "first"),
            ("gate", "host"),
        ]
        if arm == "rtk_log_ref":
            comparisons.extend([("auto", "first"), ("auto", "host"), ("gate", "auto")])
        group_result = {}
        for target, source in comparisons:
            changes = []
            strict = Counter()
            for group in groups:
                bundle = []
                for base in bases:

                    def read(label):
                        policy = {"first": "host", "marked": "gate"}.get(label, label)
                        return [
                            outcome(group[base, policy, side], label in ("first", "marked"))
                            for side in ("a", "b")
                        ]

                    row = pair_change(read(source), read(target))
                    bundle.append(row)
                    if group[base, "host", "a"]["strict"]:
                        strict.update(
                            dict(
                                zip(
                                    ("n", "before", "after", "gained", "lost"), row[:5], strict=True
                                )
                            )
                        )
                changes.append(bundle)
            record = aggregate(changes, samples)
            record["original_strict"] = {
                k: strict[k] for k in ("n", "before", "after", "gained", "lost")
            }
            group_result[target + "_vs_" + source] = record
        result[arm] = group_result
    return result


def summary(rows):
    result = {}
    for split in ("recovery", "real"):
        items = [r for r in rows if r["split"] == split]
        costs = {}
        for key in ("host", "gate", "auto"):
            group = [r for r in items if r["policy"] == key]
            turns = [t for r in group for t in r["turns"]]
            costs[key] = dict(
                initial=len(group),
                reads=len(turns) - len(group),
                self_reads=sum(r["cause"] == "self" for r in group),
                input=sum(t["response"]["usage"]["prompt_tokens"] for t in turns),
                output=sum(t["response"]["usage"]["completion_tokens"] for t in turns),
                read_input=sum(
                    r["turns"][1]["response"]["usage"]["prompt_tokens"]
                    for r in group
                    if len(r["turns"]) > 1
                ),
                ms=sum(round(t["elapsed_ms"] * 1000) for t in turns) / 1000,
                payload=sum(r["read_tokens"] for r in group),
                max_payload=max(r["read_tokens"] for r in group),
                over384=sum(r["view_tokens"] > 384 for r in group),
                markers=sum(r["marker_tokens"] for r in group),
                groups=sum(len(r["groups"]) for r in group),
                invalid=sum(r["answer"] is None for r in group),
            )
        result[split] = dict(costs=costs, comparisons=comparisons(items, split))
    return result
