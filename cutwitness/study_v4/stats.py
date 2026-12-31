"""Joint resampling of A/B, all compressor arms and all interventions for a pair."""

from collections import Counter, defaultdict

from ..study_v3.stats import aggregate, outcome, pair_change
from ..synthesis.gate import ARMS
from .cpu import samples

CONTRASTS = (
    ("host", "first"),
    ("gate", "first"),
    ("anchor", "first"),
    ("marked", "first"),
    ("gate", "marked"),
    ("anchor", "gate"),
    ("anchor", "host"),
)
COHORTS = {"recovery": (20, 1), "real": (24, 4), "new": (30, 5)}


def anchored(row):
    branch = row["anchor"]
    second = branch["turn"]
    return dict(
        row,
        correct=branch["correct"],
        answer=branch["answer"],
        turns=[row["turns"][0]] + ([second] if second else []),
        read_tokens=branch["decision"]["tokens"],
        prep_ms=row["prep_ms"] + (0 if second else branch["prep_ms"]),
    )


def costs(group):
    turns = [t for r in group for t in r["turns"]]
    return dict(
        initial=len(group),
        reads=len(turns) - len(group),
        input=sum(t["response"]["usage"]["prompt_tokens"] for t in turns),
        output=sum(t["response"]["usage"]["completion_tokens"] for t in turns),
        ms=sum(round(t["elapsed_ms"] * 1000) for t in turns) / 1000,
        payload=sum(r["read_tokens"] for r in group),
        max_payload=max(r["read_tokens"] for r in group),
        invalid=sum(r["answer"] is None for r in group),
        over384=sum(r["view_tokens"] > 384 for r in group),
    )


def compare(rows, n, width):
    groups = defaultdict(dict)
    tools = {}
    for r in rows:
        key = (r["base"], r["policy"], r["side"])
        if key in groups[r["id"]] or tools.setdefault(r["id"], r["tool"]) != r["tool"]:
            raise ValueError("duplicate condition or inconsistent tool")
        groups[r["id"]][key] = r
    if len(groups) != n or any(len(g) != 12 for g in groups.values()):
        raise ValueError("incomplete design")
    if width > 1 and set(Counter(tools.values()).values()) != {width}:
        raise ValueError("unbalanced tool groups")
    cohort = [groups[k] for k in sorted(groups, key=lambda k: (tools[k], k))]
    draws = samples(n, width)
    all_pairs = []
    for group in cohort:
        item = {}
        for arm in ARMS:
            variants = defaultdict(list)
            for side in ("a", "b"):
                host = group[arm, "host", side]
                marked = group[arm, "gate", side]
                if host["truth"] != marked["truth"] or host["strict"] != marked["strict"]:
                    raise ValueError("nonexchangeable sides")
                variants["first"].append(outcome(host, True))
                variants["host"].append(outcome(host, False))
                variants["marked"].append(outcome(marked, True))
                variants["gate"].append(outcome(marked, False))
                variants["anchor"].append(outcome(anchored(host), False))
            item[arm] = {f"{t}_vs_{s}": pair_change(variants[s], variants[t]) for t, s in CONTRASTS}
        all_pairs.append(item)
    result = {}
    for label in ("pooled", *ARMS):
        bases = ARMS if label == "pooled" else [label]
        result[label] = {}
        for t, s in CONTRASTS:
            key = f"{t}_vs_{s}"
            changes = [[item[a][key] for a in bases] for item in all_pairs]
            result[label][key] = aggregate(changes, draws)
    return result


def summary(rows):
    if len(rows) != sum(n * 12 for n, _ in COHORTS.values()):
        raise ValueError("wrong session count")
    result = {}
    for split, (n, width) in COHORTS.items():
        items = [r for r in rows if r["split"] == split]
        host = [r for r in items if r["policy"] == "host"]
        gate = [r for r in items if r["policy"] == "gate"]
        result[split] = dict(
            comparisons=compare(items, n, width),
            costs=dict(
                host=costs(host), gate=costs(gate), anchor=costs([anchored(r) for r in host])
            ),
            reasons=dict(Counter(r["anchor"]["decision"]["reason"] for r in host)),
        )
    return result
