"""Paired cluster bootstrap. Every template contributes two complete pairs per arm."""

import random
from collections import Counter, defaultdict
from functools import lru_cache
from math import ceil
from statistics import mean

ARMS = ("identity", "head_tail", "rtk_log_ref", "context_mode_ref", "field_aware_v1")
RESAMPLES = 5000
SEED = 20261230


def p95(values: list[float]) -> float:
    return sorted(values)[ceil(len(values) * 0.95) - 1]


@lru_cache(maxsize=2)
def _samples(n: int) -> list[list[int]]:
    rng = random.Random(SEED)
    return [rng.choices(range(n), k=n) for _ in range(RESAMPLES)]


def interval(values: list[float]) -> list[float]:
    means = sorted(sum(values[i] for i in row) / len(values) for row in _samples(len(values)))
    return [means[int((RESAMPLES - 1) * q)] for q in (0.025, 0.975)]


def summarize(rows: list[dict]) -> dict:
    result, clusters = {}, {}

    def identifiers(arm: str) -> Counter:
        return Counter(
            (r["template"], r["id"], r["side"], r["kind"], r["truth"])
            for r in rows
            if r["filter"] == arm
        )

    ref = identifiers("identity")
    if {r["filter"] for r in rows} != set(ARMS) or any(identifiers(name) != ref for name in ARMS):
        raise ValueError("inconsistent paired observations across arms")
    for template in {key[0] for key in ref}:
        kinds = Counter(key[3] for key in ref if key[0] == template)
        if kinds != {"flip": 2, "invariant": 2}:
            raise ValueError("each cluster requires a flip pair and an invariant pair")
    full_wrong = {
        (r["id"], r["side"]) for r in rows if r["filter"] == "identity" and not r["correct"]
    }
    for name in ARMS:
        group = [r for r in rows if r["filter"] == name]
        pairs = defaultdict(list)
        transitions = Counter()
        for r in group:
            pairs[r["id"]].append(r)
            key = (
                ("right" if r["first_correct"] else "wrong")
                + "_"
                + ("right" if r["correct"] else "wrong")
            )
            transitions[key] += 1
        if not pairs or any(
            len(p) != 2 or {r["side"] for r in p} != {"a", "b"} for p in pairs.values()
        ):
            raise ValueError(f"missing paired observations for {name}")
        by_template = defaultdict(list)
        invariant = []
        for a, b in pairs.values():
            by_template[a["template"]].append(int(a["correct"] and b["correct"]))
            if a["kind"] == "invariant":
                invariant.append(
                    a["answer"] is not None
                    and b["answer"] is not None
                    and a["answer"] != b["answer"]
                )
        values = [mean(by_template[t]) for t in sorted(by_template)]
        clusters[name] = values
        good = sum(r["correct"] for r in group)
        total = sum(r["tokens"] for r in group)
        failed = {(r["id"], r["side"]) for r in group if not r["correct"]}
        warm = [r["elapsed_ms"] for r in group if not r["cold"]]
        result[name] = {
            "n": len(group),
            "pairs": len(pairs),
            "exact": mean(values),
            "ci": interval(values),
            "first_exact": mean(
                int(a["first_correct"] and b["first_correct"]) for a, b in pairs.values()
            ),
            "raw_exact": mean(
                int(a["answer"] == a["truth"] and b["answer"] == b["truth"])
                for a, b in pairs.values()
            ),
            "invariant_break": mean(invariant),
            "wrong_assertion": mean(
                r["answer"] is not None and r["answer"] != r["truth"] for r in group
            ),
            "invalid": sum(r["answer"] is None for r in group),
            "full_also_wrong": len(failed & full_wrong),
            "lost_vs_full": len(failed - full_wrong),
            "recovered_vs_full": len(full_wrong - failed),
            "correct": good,
            "reads": sum(len(r["turns"]) == 2 for r in group),
            "initial_correct": sum(r["first_correct"] for r in group),
            "over_budget": sum(r["over_budget"] for r in group),
            "tokens": total,
            "tokens_per_correct": total / good if good else None,
            "p95_ms": p95([r["elapsed_ms"] for r in group]),
            "warm_p95_ms": p95(warm) if warm else None,
            "transitions": dict(transitions),
        }
    for name, values in clusters.items():
        paired = [a - b for a, b in zip(values, clusters["head_tail"], strict=True)]
        result[name].update(delta=mean(paired), delta_ci=interval(paired))
    return result
