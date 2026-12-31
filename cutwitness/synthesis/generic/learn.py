"""Train only on dev and independent grammar probes. No capture reader here."""

from __future__ import annotations

import itertools
from collections import Counter
from functools import lru_cache

from ...corpus.synthetic import pairs
from ...filters import get_filter
from ...models import Event, Pair
from ...tokens import count
from ...witness import ddmin, observe
from . import RULES, Generic, Program, append
from .slots import KV, parse, structure


def priors():
    # Hand-authored grammar probes, never counted in the benchmark.
    probes = [
        ("network", "Was host 192.0.2.9 denied?", "INFO host 192.0.2.9 {}", "denied", "accepted"),
        (
            "network",
            "Was container mx-72 disabled?",
            "INFO container mx-72 is {}",
            "disabled",
            "enabled",
        ),
        ("process", "Did PID 80123 stop?", "INFO PID 80123 {}", "stop", "resume"),
        ("process", "Did process zebra-92 start?", "INFO process zebra-92 {}", "start", "pause"),
        ("revision", "Is commit 0abc345 moved?", "INFO commit 0abc345 {}", "moved", "copied"),
        (
            "revision",
            "Did branch topic/amber merge?",
            "INFO branch topic/amber {}",
            "merge",
            "rebase",
        ),
        (
            "nested",
            "Is device mx-42 active?",
            '{{"log":"INFO","meta":{{"unit":"mx-42","active":{}}}}}',
            "true",
            "false",
        ),
        (
            "nested",
            "Is node bus-45 enabled?",
            '{{"log":"INFO","tags":[{{"node":"bus-45","enabled":{}}}]}}',
            "true",
            "false",
        ),
        (
            "nodes",
            "Was unit/a.py::test_x skipped?",
            "INFO unit/a.py::test_x {}",
            "skipped",
            "passed",
        ),
        (
            "nodes",
            "Did module pack.lib disappear?",
            "INFO module pack.lib {}",
            "missing",
            "present",
        ),
    ]
    result = []
    for i, (family, q, fmt, yes, no) in enumerate(probes):

        def events(value):
            return [
                Event(text="INFO diagnostics begin", relevant=False),
                Event(text=fmt.format(value), subject="target", state=value),
                Event(text="INFO diagnostics end", relevant=False),
            ]

        result.append(
            Pair(
                id=f"prior-{i}",
                template=family,
                suite="logs",
                split="dev",
                kind="flip",
                question=q,
                target="target",
                positive=yes,
                rule="any",
                a=events(yes),
                b=events(no),
            )
        )
    return result


def examples():
    base = get_filter("rtk_log_ref")
    items = []
    for p in [*pairs("dev"), *priors()]:
        if p.split != "dev":
            raise ValueError("training split violation")
        initial = observe(p, base)
        strict = initial.grade == "strict"
        small = p
        features = set()
        candidates = set()
        if strict:
            result = ddmin.minimize(p, base, initial)
            ddmin.verify(p, base, result)
            small = ddmin.select(p, result.kept)
            for a, b in zip(small.a, small.b, strict=True):
                if a.text == b.text:
                    continue
                for line in [a.text, b.text]:
                    tags, _, _ = structure(line)
                    features.update(tags)
                    candidates.update("literal/" + m[1] for m in KV.finditer(line))
            if parse(p.question).entity:
                candidates.update(("presence", "record"))
                if "state" in features:
                    candidates.update(("joint", "polarity"))
                else:
                    candidates.add("untyped")
        items.append(
            dict(
                id=p.id,
                family=p.template if p.id.startswith("prior-") else p.suite,
                strict=strict,
                flip=p.kind == "flip",
                features=sorted(features),
                propose=sorted(candidates),
                full=p,
                small=small,
            )
        )
    return items


def fit():
    items = examples()
    families = sorted({i["family"] for i in items})
    base = get_filter("rtk_log_ref")

    @lru_cache(maxsize=None)
    def raw(text):
        return base.run(text).text()

    @lru_cache(maxsize=None)
    def score(idx, rules):
        item = items[idx]

        def render(p):
            return tuple(append(raw(p.raw(s)), p.raw(s), p.question, rules, 64) for s in ("a", "b"))

        a, b = render(item["full"])
        valid = True
        if item["strict"] and a != b:
            x, y = render(item["small"])
            valid = x != y
        if item["flip"] and not item["strict"] and a == b:
            valid = False
        return int(item["flip"] and a == b), count(a) + count(b), valid

    def evaluate(ids, rules):
        values = [score(i, rules) for i in ids]
        return (
            sum(a for a, _, _ in values),
            sum(b for _, b, _ in values),
            all(v for _, _, v in values),
        )

    def proposed(ids):
        return sorted(set().union(*(set(items[i]["propose"]) for i in ids)))

    def subsets(allowed):
        pool = [k for k in RULES if k in allowed]
        return [keys for n in range(len(pool) + 1) for keys in itertools.combinations(pool, n)]

    def best(ids, allowed):
        evaluated = [(evaluate(ids, keys), keys) for keys in subsets(allowed)]
        feasible = [(bad, tokens, len(keys), keys) for (bad, tokens, ok), keys in evaluated if ok]
        return min(feasible)[-1]

    ids = list(range(len(items)))
    cv = []
    support = Counter()
    for family in families:
        training = [i for i in ids if items[i]["family"] != family]
        holdout = [i for i in ids if items[i]["family"] == family]
        proposals = proposed(training)
        fixed = best(training, proposals)
        hits = {}
        for key in proposals:
            n = sum(
                items[i]["strict"] and score(i, (key,))[0] == 0 and score(i, (key,))[2]
                for i in holdout
            )
            if n:
                support[key] += 1
                hits[key] = n
        cv.append(
            dict(
                held=family,
                training=len(training),
                held_ids=[items[i]["id"] for i in holdout],
                baseline=evaluate(holdout, ())[0],
                remaining=evaluate(holdout, fixed)[0],
                rules=list(fixed),
                hits=hits,
            )
        )
    allowed = [k for k in RULES if support[k] >= 2]
    selected = best(ids, allowed)
    program = Program(rules=selected, limit=64)
    trace = []
    active = ()
    while True:
        misses = [i for i in ids if items[i]["strict"] and score(i, active)[0]]
        adapter = Generic(Program(rules=active, limit=64))
        minimized = []
        for i in misses:
            p = items[i]["full"]
            reduced = ddmin.minimize(p, adapter)
            ddmin.verify(p, adapter, reduced)
            tiny = ddmin.select(p, reduced.kept)
            if observe(tiny, Generic(program)).grade == "strict":
                raise ValueError("selected program lost an intermediate minimum")
            minimized.append(dict(id=p.id, kept=reduced.kept))
        trials = []
        for key in allowed:
            if key in active or key not in proposed(misses):
                continue
            candidate = tuple(k for k in RULES if k in (*active, key))
            bad, total, ok = evaluate(ids, candidate)
            gain = len(misses) - bad
            if gain > 0 and ok and all(not score(i, candidate)[0] for i in ids if i not in misses):
                trials.append(((total - evaluate(ids, active)[1]) / gain, key, candidate))
        if not trials:
            break
        _, key, active = min(trials)
        trace.append(dict(added=key, counterexamples=minimized, remaining=evaluate(ids, active)[0]))
    certificate = dict(
        folds=cv,
        support={k: support[k] for k in proposed(ids)},
        allowed=allowed,
        tested=len(subsets(allowed)),
        selected=program.model_dump(mode="json"),
        trace=trace,
        probes=[
            {k: v for k, v in x.items() if k not in ("full", "small")} for x in items if x["strict"]
        ],
    )
    return program, certificate


def export(args, adapter):
    import json

    from ...study_v3.cpu import measure

    if (
        adapter.name != "rtk_log_ref"
        or args.witness
        or args.limit != 64
        or args.max_extra_tokens != 64
    ):
        raise ValueError("generic v2 uses only built-in dev and probes at a frozen 64-token cap")
    program, cert = fit()
    folder = args.output
    folder.mkdir(exist_ok=False, parents=True)
    for name, data in [("patch", program.model_dump(mode="json")), ("cv", cert)]:
        (folder / (name + ".json")).write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    rows = measure(pairs("dev"), Generic(program))
    bad = sum(r["grade"] == "strict" for r in rows)
    (folder / "test_generic.py").write_text(
        """from pathlib import Path
from cutwitness.corpus.synthetic import pairs
from cutwitness.synthesis.generic import Generic, Program
from cutwitness.witness import observe


def test_dev():
    adapter = Generic(Program.model_validate_json(Path(__file__).with_name("patch.json").read_bytes()))
    assert all(observe(p, adapter).grade != "strict" for p in pairs("dev"))
""",
        encoding="utf8",
        newline="\n",
    )
    print(f"{len(cert['folds'])} held-out families, {program.rules}, remaining strict={bad}")
    return int(bool(bad))
