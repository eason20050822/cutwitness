"""Dev-only CEGIS. A counterexample proposes a selector, it never certifies the repair."""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from itertools import combinations
from pathlib import Path

from .. import byol
from ..corpus.synthetic import pairs
from ..filters import Filter
from ..models import Pair
from ..tokens import count
from ..witness import Observation, ddmin, observe
from . import Patched, PreservationPatch
from .features import signatures


@dataclass(frozen=True)
class Example:
    id: str
    pair: Pair | byol.Logs

    def inputs(self):
        p = self.pair
        return (p.raw("a"), p.raw("b")) if isinstance(p, Pair) else p.inputs()

    def observe(self, adapter: Filter):
        if isinstance(self.pair, Pair):
            return observe(self.pair, adapter)
        return byol.observe_logs(self.pair, adapter, self.inputs())

    def reduce(self, adapter: Filter, obs: Observation):
        p = self.pair
        if isinstance(p, Pair):
            result = ddmin.minimize(p, adapter, obs)
            ddmin.verify(p, adapter, result)
            small = Example(self.id, ddmin.select(p, result.kept))
            lines = list(zip(*(s.splitlines() for s in small.inputs()), strict=True))
        else:
            units = byol.align(p.inputs())
            result = byol.minimize(p, adapter, obs, units)
            lines = [units[i] for i in result.kept]
            a, b = byol.render(units, result.kept)
            small = Example(
                self.id,
                byol.Logs(
                    question=p.question,
                    a=p.a.model_copy(update={"stdout": a.encode()}),
                    b=p.b.model_copy(update={"stdout": b.encode()}),
                ),
            )
        diff = [(x, y) for x, y in lines if x != y]
        keys = sorted({k for x, y in diff for k in signatures(x, y)})
        return small, dict(
            id=self.id,
            question=p.question,
            kept=result.kept,
            attempts=len(result.attempts),
            diff=[list(x) for x in diff],
            candidates=keys,
        )


def examples(paths: list[Path]) -> list[Example]:
    if not paths:
        return [Example(p.id, p) for p in pairs("dev")]
    result = []
    for index, path in enumerate(paths, 1):
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("expected a witness object")
        if raw.get("schema") == byol.SCHEMA:
            sample = byol.Logs.model_validate(raw.get("pair"))
        elif raw.get("schema") == "cutwitness/v1":
            sample = Pair.model_validate(raw.get("pair"))
        else:
            raise ValueError("provide a v1 or check-pair witness.json")
        result.append(Example(f"local-{index}", sample))
    return result


class Replay:
    """Memoize only the black box. Refuse unstable original observations."""

    def __init__(self, base):
        self.name = base.name
        self.run = lru_cache(maxsize=8192)(base.run)


def evaluate(items, adapter):
    observations = {ex.id: ex.observe(adapter) for ex in items}
    total = sum(count(v.text()) for o in observations.values() for v in (o.a, o.b))
    bad = {k for k, o in observations.items() if o.grade == "strict"}
    return observations, total, bad


def frontier(points):
    result = []
    for p in sorted(points, key=lambda p: (p["tokens"], p["strict"], len(p["rules"]))):
        if not result or p["strict"] < result[-1]["strict"]:
            result.append(p)
    return result


def synthesize(items: list[Example], base: Filter, limit: int = 64, max_extra: float = 64) -> dict:
    if not items or len(set(x.id for x in items)) != len(items):
        raise ValueError("provide unique nonempty cases")
    if not 0 <= max_extra <= 384:
        raise ValueError("mean extra token budget must be in [0,384]")
    if any(isinstance(x.pair, Pair) and x.pair.split != "dev" for x in items):
        raise ValueError("synthesis accepts development pairs or private logs only")
    replay = Replay(base)
    original, initial_tokens, initial_bad = evaluate(items, replay)
    for x in items:
        a, b = original[x.id], x.observe(base)
        if (a.a.visible(), a.b.visible()) != (b.a.visible(), b.b.visible()):
            raise ValueError(f"unstable base filter on {x.id}")
    raw = sum(count(s) for x in items for s in x.inputs())
    flips = sum(not isinstance(x.pair, Pair) or x.pair.kind == "flip" for x in items)
    if not raw or not flips:
        raise ValueError("no non-empty contrasting examples")

    def make(rules):
        return Patched(replay, PreservationPatch(base=base.name, rules=rules, limit=limit))

    def point(rules, cost, bad):
        return dict(
            rules=list(rules),
            tokens=cost,
            extra_mean=(cost - initial_tokens) / (2 * len(items)),
            saving=1 - cost / raw,
            strict=len(bad),
            rate=len(bad) / flips,
            unresolved=sorted(bad),
        )

    rules = ()
    obs, cost, bad = original, initial_tokens, initial_bad
    path = [point(rules, cost, bad)]
    rounds = []
    # Keep earlier minima in the verification set, even after full pairs separate.
    memory = {}
    while bad and len(rules) < 64:
        active = make(rules)
        trace = []
        candidates = set()
        for x in items:
            if x.id in bad:
                small, proof = x.reduce(active, obs[x.id])
                memory.setdefault(x.id, {})[small.inputs()] = small
                trace.append(proof)
                candidates.update(proof["candidates"])
        trials = []
        valid = []
        for key in sorted(candidates.difference(rules)):
            challenger = make((*rules, key))
            new, price, left = evaluate(items, challenger)
            gain = bad - left
            stable = left <= bad and all(
                m.observe(challenger).grade == "clear"
                for k, mini in memory.items()
                if k not in left
                for m in mini.values()
            )
            safe = stable and all(new[k].grade == "clear" for k in initial_bad - left)
            trials.append(dict(key=key, gain=sorted(gain), delta=price - cost, verified=safe))
            if gain and safe:
                rank = (Fraction(price - cost, len(gain)), -len(gain), key)
                valid.append((rank, key, new, price, left))
        turn = dict(counterexamples=trace, trials=trials, chosen=None)
        rounds.append(turn)
        if not valid:
            break
        _, key, obs, cost, bad = min(valid, key=lambda v: v[0])
        turn["chosen"] = key
        rules = (*rules, key)
        path.append(point(rules, cost, bad))
    # Deletion pass for every prefix. No claim of a globally optimal DSL program.
    for prefix in path.copy():
        reduced = tuple(prefix["rules"])
        changed = True
        while changed:
            changed = False
            for key in reversed(reduced):
                subset = tuple(k for k in reduced if k != key)
                trial = make(subset)
                fresh, total, left = evaluate(items, trial)
                if (
                    left <= set(prefix["unresolved"])
                    and total <= prefix["tokens"]
                    and all(
                        fresh[k].grade == "clear"
                        and all(m.observe(trial).grade == "clear" for m in memory[k].values())
                        for k in initial_bad - left
                    )
                ):
                    reduced = subset
                    prefix = point(subset, total, left)
                    if prefix not in path:
                        path.append(prefix)
                    changed = True
                    break
    # For a small discovered grammar, certify the frontier over every subset in
    # this one fixed priority order. Larger grammars report the visited path only.
    universe = {t["key"] for r in rounds for t in r["trials"]}
    order = (*rules, *sorted(universe.difference(rules)))
    exhaustive = len(order) <= 10
    search = list(path)
    tested = 0
    if exhaustive:
        search = []
        for n in range(len(order) + 1):
            for subset in combinations(order, n):
                trial = make(subset)
                fresh, total, left = evaluate(items, trial)
                tested += 1
                if left <= initial_bad and all(
                    fresh[k].grade == "clear"
                    and all(m.observe(trial).grade == "clear" for m in memory[k].values())
                    for k in initial_bad - left
                ):
                    search.append(point(subset, total, left))
    pareto = frontier(search)
    chosen = [p for p in pareto if p["extra_mean"] <= max_extra][-1]
    return dict(
        schema="cutwitness/cegis-v1",
        base=base.name,
        pairs=len(items),
        flips=flips,
        raw_tokens=raw,
        limit=limit,
        max_extra=max_extra,
        rounds=rounds,
        path=path,
        search=dict(order=list(order), exhaustive=exhaustive, tested=tested, feasible=len(search)),
        pareto=pareto,
        selected=chosen,
    )
