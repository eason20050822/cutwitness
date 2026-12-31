"""Supplemental failure-inclusive cost. This does not change the tagged estimands or ledger."""

from collections import defaultdict

from .study_v3.stats import outcome, pair_change
from .study_v4.cpu import samples
from .study_v4.stats import COHORTS, anchored
from .synthesis.gate import ARMS

COST_KEYS = ("input_per_net", "output_per_net", "total_per_net", "ms_per_net")


def bounds(totals):
    # A draw with no net rescue cannot buy one at a finite cost. Never discard it.
    values = {key: [] for key in COST_KEYS}
    for net, prompt, generated, us in totals:
        for key, numerator in zip(
            COST_KEYS, (prompt, generated, prompt + generated, us / 1000), strict=True
        ):
            values[key].append(numerator / net if net > 0 else float("inf"))
    result = {}
    for key, items in values.items():
        items.sort()
        pair = [items[int((len(items) - 1) * q)] for q in (0.025, 0.975)]
        result[key] = [x if x != float("inf") else None for x in pair]
    return result


def supplemental(data):
    output = {}
    for split, (n, width) in COHORTS.items():
        grouped = defaultdict(dict)
        for row in data["rows"]:
            if row["split"] == split:
                grouped[row["tool"], row["id"]][row["base"], row["side"], row["policy"]] = row
        if len(grouped) != n:
            raise ValueError("incomplete paired design")
        result = {}
        for label in ("host", "gate", "anchor"):
            units = []
            for _, group in sorted(grouped.items()):
                unit = []
                for arm in ARMS:
                    raw = [group[arm, s, "host"] for s in "ab"]
                    strategy = (
                        [anchored(r) for r in raw]
                        if label == "anchor"
                        else [group[arm, s, label] for s in "ab"]
                    )
                    change = pair_change(
                        [outcome(r, True) for r in raw], [outcome(r, False) for r in strategy]
                    )
                    unit.append((change[2] - change[1], *change[9:12]))
                units.append(tuple(map(sum, zip(*unit, strict=True))))
            observations = [
                tuple(map(sum, zip(*(units[i] for i in draw), strict=True)))
                for draw in samples(n, width)
            ]
            primary = data["summary"][split]["comparisons"]["pooled"][label + "_vs_first"]
            if sum(a[0] <= 0 for a in observations) != primary["nonpositive_draws"]:
                raise ValueError("supplement did not reproduce the original draws")
            result[label] = bounds(observations)
        output[split] = result
    return output
