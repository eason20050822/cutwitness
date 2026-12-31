"""Reconcile outcomes and costs independently of the frozen aggregation functions."""

import hashlib
import json
from pathlib import Path

import pytest

from cutwitness.study_v3.protocol import derive, schedule
from cutwitness.study_v3.run import WARMUP, validate_turn
from cutwitness.tokens import count

ROOT = Path(__file__).parents[1] / "benchmarks"
DIGESTS = {
    "v3_cpu.json": "9119ca031515c90f7228e7c3d65a6cc2b1d27bd174fc298ed29bb163345af1b9",
    "v3_llm.json": "6d20942798795dfaf50e335ce9d9f77b420ca678340597e3f3f8185e98cb0fbc",
    "v3_device_mismatch.jsonl": "b0411b900ce98ebbd5d5b8fd0f6d9abce791bc258f138189d377b198660470db",
}


@pytest.fixture(scope="module")
def archive():
    return json.loads((ROOT / "v3_llm.json").read_bytes())


def test_preserve_original_bytes_and_separate_interrupted_session(archive):
    for name, digest in DIGESTS.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
    assert "RTX 5060" in archive["server"]["device"]
    assert archive["server"]["exit_code"] == 0 and archive["server"]["stopped"]
    seen = set()
    validate_turn(archive["warmup"], seen)
    for row in archive["rows"]:
        for turn in row["turns"]:
            validate_turn(turn, seen)
    assert len(seen) == 984
    warm, *early = map(json.loads, (ROOT / "v3_device_mismatch.jsonl").read_bytes().splitlines())
    assert warm["messages"] == WARMUP
    validate_turn(warm, seen)
    assert len(early) == 7
    for row, case in zip(early, schedule()[:7], strict=True):
        for turn in row["turns"]:
            validate_turn(turn, seen)
        assert row == derive(case, row["turns"], row["prep_ms"])
    assert len(seen) == 996


@pytest.mark.parametrize("split,n", [("real", 24), ("recovery", 20)])
def test_raw_service_charges_and_paired_identities(archive, split, n):
    group = [r for r in archive["rows"] if r["split"] == split]
    assert len(group) == 14 * n
    pairs = {}
    for row in group:
        ident = (row["base"], row["id"])
        pairs.setdefault(ident, {})[row["policy"], row["side"]] = row
        if row["policy"] == "gate":
            assert count(row["extra"]) == row["read_tokens"] <= 96
            assert len(row["indices"]) <= 2
            for i in row["indices"]:
                assert any(g["variable"] and i in g["eligible"] for g in row["groups"])
        if row["policy"] == "auto":
            assert len(row["turns"]) == 1 and row["base"] == "rtk_log_ref"
    assert len(pairs) == 3 * n
    for policy in ("host", "gate", "auto"):
        summary = archive["summary"][split]["comparisons"]
        bill = summary["rtk_log_ref" if policy == "auto" else "pooled"][policy + "_vs_first"]
        gained = lost = prompt = completion = 0
        for (base, _), bundle in pairs.items():
            if policy == "auto" and base != "rtk_log_ref":
                continue
            before = after = True
            for side in ("a", "b"):
                control = bundle["host", side]
                treatment = bundle[policy, side]
                before = before and control["initial_correct"]
                after = after and treatment["correct"]
                for sign, turns in [(-1, control["turns"][:1]), (1, treatment["turns"])]:
                    for t in turns:
                        usage = t["response"]["usage"]
                        prompt += sign * usage["prompt_tokens"]
                        completion += sign * usage["completion_tokens"]
            gained += after and not before
            lost += before and not after
        assert (bill["input"], bill["output"]) == (prompt, completion)
        assert (bill["gained"], bill["lost"], bill["net"]) == (gained, lost, gained - lost)
        assert bill["input_per_net"] == (prompt / (gained - lost) if gained > lost else None)
        assert (bill["ci"]["input_per_net"] is None) == bool(bill["nonpositive_draws"])
