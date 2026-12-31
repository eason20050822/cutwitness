"""Cross-check the two blind registries and the physical vs counterfactual inference bills."""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from cutwitness.study_v4 import capture
from cutwitness.study_v4.protocol import schedule
from cutwitness.synthesis.generic.slots import matches, parse
from cutwitness.tokens import count

ROOT = Path(__file__).parents[1] / "benchmarks"
FREEZE = "8f102cb84588c8ed2b953d82f01d9dfced5464a5"
DIGESTS = {
    "v4_llm.json": "dc0ffbd47b1879a3a261628575dca0d935238aee7466ba916c0ad1cadcd83d67",
    "v4_historical_cpu.json": "fb0d3bd02d1861df04dfd44c73e6316aaf44ba96b9616f4f758c74a1d6b0f58c",
    "real_blind_v4.json": "926107a2c350fc88b830fa1aee928082c468aeb56e2e699c637b493a19907665",
    "v4_cpu.json": "a64353c12b2c51699b39f34f58de1cefebe12ae1edd6fed4c34e27eab7395f7d",
}


def read(file):
    return json.loads((ROOT / file).read_bytes())


def test_registration():
    for path, digest in DIGESTS.items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
    assert read("v4_cpu.json")["metadata"]["commit"] == FREEZE
    new = read("real_blind_v4.json")
    assert new["commit"] == FREEZE
    items = capture.validate(new, FREEZE)
    assert len({p.id for p in items}) == 30
    assert Counter(row["plan"]["tool"] for row in new["records"]) == dict.fromkeys(capture.TOOLS, 5)
    events = 0
    for p, row in zip(items, new["records"], strict=True):
        a, b = row["sides"]
        plan = row["plan"]
        assert p.truth("a") != p.truth("b")
        assert Counter(plan["states"][0]) == Counter(plan["states"][1])
        assert {i for i, (x, y) in enumerate(zip(*plan["states"], strict=True)) if x != y} == {
            plan["slot"],
            plan["decoy"],
        }
        assert a["exit_code"] == b["exit_code"]
        for s, side in zip("ab", row["sides"], strict=True):
            assert sum(e["truth"] for e in side["events"]) == int(p.truth(s))
            assert len({ev["line"] for ev in side["events"]}) == len(plan["files"])
            assert sum(ev["target"] for ev in side["events"]) == 1
            events += len(side["events"])
    assert events == 2520


@pytest.mark.parametrize("area", ["event", "status", "stream", "plan", "order", "missing"])
def test_modified_capture_rejected(area):
    doc = read("real_blind_v4.json")
    rec = doc["records"][0]
    side = rec["sides"][0]
    if area == "event":
        side["events"][0]["line"] += 1
    elif area == "status":
        side["exit_code"] = 0
    elif area == "stream":
        side["stdout"] = "Zm9v"
    elif area == "plan":
        rec["plan"]["question"] = "altered"
    elif area == "order":
        rec["sides"].reverse()
    else:
        doc["records"].pop()
    with pytest.raises(ValueError):
        capture.validate(doc, FREEZE)


def test_nondominated_curve():
    a = read("v4_historical_cpu.json")
    for group in (a["dev"], a["blind"], a["real"], read("v4_cpu.json")["new"]):
        assert [v["limit"] for v in group["curve"]] == list(range(0, 65, 4))
        coords = {(p["strict"], p["visible"]) for p in group["curve"]}
        expected = {
            x for x in coords if not any(y != x and y[0] <= x[0] and y[1] <= x[1] for y in coords)
        }
        assert expected == {(v["strict"], v["visible"]) for v in group["frontier"]}
        for name, rows in group["rows"].items():
            b = group["summary"][name]
            assert b["strict"] == sum(r["grade"] == "strict" for r in rows)
            assert b["flips"] == sum(r["kind"] == "flip" for r in rows)
            assert b["saving"] == 1 - sum(sum(r["visible"]) for r in rows) / sum(
                sum(r["raw"]) for r in rows
            )


@pytest.fixture(scope="module")
def archive():
    return read("v4_llm.json")


def test_every_continuation_bound_to_the_same_initial(archive):
    assert archive["metadata"]["commit"] == FREEZE and archive["server"]["stopped"]
    items = capture.load(ROOT / "real_blind_v4.json", FREEZE)
    jobs = schedule(items)
    assert len(jobs) == 888
    ids = set()
    for session, row in zip(jobs, archive["rows"], strict=True):
        job = session.case.job
        assert (job.pair.id, job.side, job.arm, session.population) == (
            row["id"],
            row["side"],
            row["base"],
            row["split"],
        )
        turns = list(row["turns"])
        if row["policy"] == "host":
            b = row["anchor"]
            decision = b["decision"]
            lines = job.text.splitlines()
            assert decision["indices"] == sorted(set(decision["indices"]))
            evidence = [lines[i] for i in decision["indices"]]
            assert len(evidence) <= 2
            assert all(
                matches(parse(job.question), line) and line not in job.view.splitlines()
                for line in evidence
            )
            assert (
                "\n".join(evidence) == decision["extra"]
                and count(decision["extra"]) == decision["tokens"] <= 64
            )
            assert bool(evidence) == bool(b["turn"])
            if evidence:
                assert b["turn"]["messages"][:2] == turns[0]["messages"]
                assert (
                    b["turn"]["messages"][2]["content"]
                    == turns[0]["response"]["choices"][0]["message"]["content"]
                )
                turns.append(b["turn"])
            else:
                assert row["initial"] == b["answer"]
        for t in turns:
            assert t["response"]["id"] not in ids
            ids.add(t["response"]["id"])
    assert len(ids) == 888 + sum(
        c["reads"] for g in archive["summary"].values() for c in g["costs"].values()
    )


@pytest.mark.parametrize("split,n", [("recovery", 20), ("real", 24), ("new", 30)])
def test_matched_costs_from_unique_responses(archive, split, n):
    groups = defaultdict(dict)
    for row in archive["rows"]:
        if row["split"] == split:
            groups[row["id"], row["base"]][row["policy"], row["side"]] = row
    assert len(groups) == n * 3
    for strategy in ("gate", "host", "anchor"):
        gains = losses = prompt = output = micros = 0
        for group in groups.values():
            prior = after = True
            for s in "ab":
                baseline = group["host", s]
                prior &= baseline["initial_correct"]
                if strategy == "anchor":
                    branch = baseline["anchor"]
                    turns = [baseline["turns"][0]] + ([branch["turn"]] if branch["turn"] else [])
                    after &= branch["correct"]
                else:
                    turns = group[strategy, s]["turns"]
                    after &= group[strategy, s]["correct"]
                for sign, records in [(-1, baseline["turns"][:1]), (1, turns)]:
                    for t in records:
                        u = t["response"]["usage"]
                        prompt += sign * u["prompt_tokens"]
                        output += sign * u["completion_tokens"]
                        micros += sign * round(t["elapsed_ms"] * 1000)
            gains += int(after and not prior)
            losses += int(prior and not after)
        data = archive["summary"][split]["comparisons"]["pooled"][strategy + "_vs_first"]
        assert (data["gained"], data["lost"], data["net"]) == (gains, losses, gains - losses)
        assert (data["input"], data["output"], data["ms"]) == (prompt, output, micros / 1000)
        for k in ("input", "output", "ms"):
            assert data[k + "_per_net"] == (data[k] / (gains - losses) if gains > losses else None)
            assert (data["ci"][k + "_per_net"] is None) == (data["nonpositive_draws"] > 0)
