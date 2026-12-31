"""Replay the dev certificate before opening either evaluation split."""

from collections import Counter

from ..corpus import real_world, synthetic
from ..filters import get_filter
from ..synthesis import NAME, frozen
from ..synthesis.engine import examples, synthesize
from ..tokens import count
from ..witness import observe
from .stats import draws, interval


def train():
    model = frozen()
    certificate = synthesize(examples([]), get_filter("rtk_log_ref"), limit=64, max_extra=64)
    if (
        model.patch.base != certificate["base"]
        or model.patch.limit != certificate["limit"]
        or list(model.patch.rules) != certificate["selected"]["rules"]
    ):
        raise ValueError("dev synthesis does not reproduce the published patch")
    return certificate


def measure(pairs, adapter):
    rows = []
    for p in pairs:
        obs = observe(p, adapter)
        rows.append(
            dict(
                id=p.id,
                template=p.template,
                kind=p.kind,
                grade=obs.grade,
                raw=[count(p.raw(side)) for side in ("a", "b")],
                visible=[count(v.text()) for v in (obs.a, obs.b)],
            )
        )
    return rows


def summarize(rows, reference, split):
    counts = Counter(r["grade"] for r in rows)
    groups = {}
    for row, ref in zip(rows, reference, strict=True):
        if row["id"] != ref["id"]:
            raise ValueError("unpaired CPU result")
        cluster = row["id"] if split == "real" else row["template"]
        groups.setdefault(cluster, []).append(
            (
                int(row["kind"] == "flip"),
                int(row["grade"] == "strict"),
                sum(row["raw"]),
                sum(row["visible"]),
                int(ref["grade"] == "strict"),
                sum(ref["visible"]),
            )
        )
    stats = [tuple(map(sum, zip(*v, strict=True))) for k, v in sorted(groups.items())]

    def score(sample):
        flips, bad, raw, visible, base_bad, base_visible = map(sum, zip(*sample, strict=True))
        return (
            bad / flips,
            1 - visible / raw,
            (bad - base_bad) / flips,
            (base_visible - visible) / raw,
        )

    boot = [score([stats[i] for i in d]) for d in draws(len(stats), split == "real")]
    flips, strict, tokens, visible, *_ = map(sum, zip(*stats, strict=True))
    summary = dict(
        pairs=len(rows),
        flips=flips,
        strict=strict,
        canonical=counts["canonical"],
        drift=counts["invariant_break"],
        raw_tokens=tokens,
        visible_tokens=visible,
        expanded_views=sum(
            v > t for r in rows for t, v in zip(r["raw"], r["visible"], strict=True)
        ),
        over384=sum(v > 384 for r in rows for v in r["visible"]),
    )
    for j, key in enumerate(("rate", "saving", "rate_vs_rtk", "saving_vs_rtk")):
        summary[key] = score(stats)[j]
        summary[key + "_ci"] = interval(b[j] for b in boot)
    return summary


def evaluate(split, pairs):
    if split == "real":
        pairs = sorted(pairs, key=lambda p: (p.template.split("-")[0], p.id))
        tools = Counter(p.template.split("-")[0] for p in pairs)
        if len(tools) != 6 or set(tools.values()) != {4}:
            raise ValueError("incomplete captures")
    arms = [get_filter(name) for name in ("rtk_log_ref", "head_tail", "field_aware_v1")] + [
        frozen()
    ]
    rows = {arm.name: measure(pairs, arm) for arm in arms}
    summary = {key: summarize(r, rows["rtk_log_ref"], split) for key, r in rows.items()}
    if (len(pairs), summary[NAME]["flips"]) != {
        "dev": (80, 60),
        "blind": (160, 120),
        "real": (24, 24),
    }[split]:
        raise ValueError("unexpected CPU population")
    return dict(rows=rows, summary=summary)


def experiment():
    certificate = train()
    dev = evaluate("dev", synthetic.pairs("dev"))
    model = dev["summary"][NAME]
    if (
        model["strict"] != certificate["selected"]["strict"]
        or model["visible_tokens"] != certificate["selected"]["tokens"]
    ):
        raise ValueError("dev certificate mismatch")
    return dict(
        certificate=certificate,
        dev=dev,
        blind=evaluate("blind", synthetic.pairs("blind")),
        real=evaluate("real", real_world.pairs()),
    )
