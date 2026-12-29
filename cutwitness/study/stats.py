"""Paired cluster bootstrap, using integer microseconds for reproducible totals."""

import random
from collections import defaultdict
from functools import lru_cache

from ..eval.stats import ARMS, RESAMPLES
from .protocol import RECOVERY_ARMS, SEED


def interval(values):
    xs = sorted(x for x in values if x is not None)
    if len(xs) != RESAMPLES:
        return None
    return [xs[int((len(xs) - 1) * q)] for q in (0.025, 0.975)]


@lru_cache(maxsize=2)
def draws(real: bool):
    rng = random.Random(SEED)
    if real:
        return [
            [4 * t + i for t in rng.choices(range(6), k=6) for i in rng.choices(range(4), k=4)]
            for _ in range(RESAMPLES)
        ]
    return [rng.choices(range(20), k=20) for _ in range(RESAMPLES)]


def grouped(rows, arms, n):
    pairs = defaultdict(lambda: defaultdict(list))
    for row in rows:
        pairs[row["filter"]][row["id"]].append(row)
    ids = sorted(pairs[arms[0]])
    if set(pairs) != set(arms) or len(ids) != n:
        raise ValueError("incomplete arm or pair set")
    for arm in arms:
        if sorted(pairs[arm]) != ids:
            raise ValueError("mismatched pairs")
        for pair in pairs[arm].values():
            if sorted(r["side"] for r in pair) != ["a", "b"]:
                raise ValueError("incomplete pair")
    return {arm: [pairs[arm][k] for k in ids] for arm in arms}


def ratio(num, den):
    return num / den if den > 0 else None


def real_summary(rows):
    arms = grouped(rows, ARMS, 24)
    base = [int(all(r["correct"] for r in p)) for p in arms["head_tail"]]
    result = {}
    for name, pairs in arms.items():
        tools = [p[0]["tool"] for p in pairs]
        if len(set(tools)) != 6 or any(tools.count(t) != 4 for t in tools):
            raise ValueError("expected six tools with four pairs per tool")
        stats = [
            (
                int(all(r["correct"] for r in p)),
                sum(r["correct"] for r in p),
                sum(r["tokens"] for r in p),
                b,
            )
            for p, b in zip(pairs, base, strict=True)
        ]

        def score(sample):
            good, singles, tokens, ref = map(sum, zip(*sample))
            return good / 24, singles / 48, ratio(tokens, singles), (good - ref) / 24

        boot = [score([stats[i] for i in d]) for d in draws(True)]
        group = [r for p in pairs for r in p]
        record = dict(
            pairs=24,
            correct=sum(r["correct"] for r in group),
            passed=sum(p[0] for p in stats),
            tokens=sum(r["tokens"] for r in group),
            verified=sum(r["verified"] for r in group),
            grounded=sum(r["verified"] and r["correct"] for r in group),
            invalid=sum(r["answer"] is None for r in group),
            verified_pairs=sum(all(r["correct"] and r["verified"] for r in p) for p in pairs),
            tools={
                t: sum(s[0] for s, k in zip(stats, tools) if k == t) for t in sorted(set(tools))
            },
        )
        for j, key in enumerate(("exact", "accuracy", "cost", "delta")):
            record[key] = score(stats)[j]
            record[key + "_ci"] = interval(x[j] for x in boot)
        result[name] = record
    return result


def balance(pair):
    before = all(r["self_correct"] for r in pair)
    after = all(r["host_correct"] for r in pair)
    extras = [r["turns"][1] for r in pair if r["cause"] == "host"]
    return (
        1,
        int(before),
        int(after),
        int(after and not before),
        int(before and not after),
        sum(t["response"]["usage"]["prompt_tokens"] for t in extras),
        sum(t["response"]["usage"]["completion_tokens"] for t in extras),
        sum(round(t["elapsed_ms"] * 1000) for t in extras),
    )


def recovery_score(totals):
    n, before, after, gained, lost, inputs, outputs, us = totals
    net = gained - lost
    return dict(
        pairs=n,
        before=before,
        after=after,
        gained=gained,
        lost=lost,
        net=net,
        delta=ratio(net, n),
        self_em=ratio(before, n),
        host_em=ratio(after, n),
        extra_input=inputs,
        extra_output=outputs,
        extra_ms=us / 1000,
        input_per_net=ratio(inputs, net),
        output_per_net=ratio(outputs, net),
        ms_per_net=ratio(us / 1000, net),
    )


def recovery_summary(rows):
    arms = grouped(rows, RECOVERY_ARMS, 20)
    result = {}
    for arm in (*RECOVERY_ARMS, "pooled"):
        layers = list(arms.values()) if arm == "pooled" else [arms[arm]]
        group = [r for layer in layers for p in layer for r in p]
        record = dict(
            inputs=len(group),
            markers=sum(bool(r["marker"]) for r in group),
            self_reads=sum(r["cause"] == "self" for r in group),
            host_reads=sum(r["cause"] == "host" for r in group),
            self_correct=sum(r["self_correct"] for r in group),
            host_correct=sum(r["host_correct"] for r in group),
            host_tokens=sum(r["tokens"] for r in group),
        )
        for subset in ("all", "strict"):
            clusters = []
            for aligned in zip(*layers, strict=True):
                costs = [balance(p) for p in aligned if subset == "all" or p[0]["strict"]]
                clusters.append(tuple(map(sum, zip(*costs))) if costs else (0,) * 8)
            point = recovery_score(tuple(map(sum, zip(*clusters))))
            if point["pairs"]:
                boot = [
                    recovery_score(tuple(map(sum, zip(*(clusters[i] for i in d)))))
                    for d in draws(False)
                ]
                for key in (
                    "self_em",
                    "host_em",
                    "delta",
                    "input_per_net",
                    "output_per_net",
                    "ms_per_net",
                    "net",
                    "extra_input",
                    "extra_output",
                    "extra_ms",
                ):
                    point[key + "_ci"] = interval(b[key] for b in boot)
                # A rare strict subset can be absent in a resample. Report that count
                # and a conditional rate interval, never impute 0% for the empty set.
                rates = sorted(b["delta"] for b in boot if b["pairs"])
                point["empty_draws"] = RESAMPLES - len(rates)
                point["conditional_delta_ci"] = [
                    rates[int((len(rates) - 1) * q)] for q in (0.025, 0.975)
                ]
            record[subset] = point
        record["self_tokens"] = record["host_tokens"] - (
            record["all"]["extra_input"] + record["all"]["extra_output"]
        )
        result[arm] = record
    return result
