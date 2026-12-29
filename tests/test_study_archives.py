"""Negative checks on copies of the measured v2 responses. Never start a server."""

import json
from pathlib import Path

import pytest

from cutwitness.study.run import TARGETS, check_archive


def archive(study):
    return json.loads((Path("benchmarks") / TARGETS[study]).read_text(encoding="utf-8"))


def test_capture_integrity_rejects_altered_quote_and_usage():
    data = archive("real")
    row = data["rows"][0]
    row["quote"] += "edited"
    with pytest.raises(ValueError, match="ledger mismatch"):
        check_archive(data, "real")
    row["turns"][0]["response"]["usage"]["total_tokens"] += 1
    with pytest.raises(ValueError, match="accounting"):
        check_archive(data, "real")


def test_recovery_integrity_rejects_changed_history_and_missing_read():
    data = archive("recovery")
    row = next(r for r in data["rows"] if r["cause"] == "host")
    row["turns"][1]["messages"][2]["content"] = "REPLACED"
    with pytest.raises(ValueError, match="unpaired"):
        check_archive(data, "recovery")
    row["turns"].pop()
    with pytest.raises(ValueError, match="unpaired"):
        check_archive(data, "recovery")


def test_real_recovery_costs_and_shared_inputs_agree_with_archive():
    data = archive("recovery")
    v1 = json.loads(Path("benchmarks/real_llm_results.json").read_text(encoding="utf-8"))
    old = {(r["filter"], r["id"], r["side"]): r for r in v1["rows"]}
    for r in data["rows"]:
        same = old[r["filter"], r["id"], r["side"]]
        assert r["turns"][0]["messages"] == same["turns"][0]["messages"]
        assert r["self_answer"] == same["answer"]
    combined = data["summary"]["pooled"]
    net = combined["all"]["net"]
    extra = [r["turns"][-1] for r in data["rows"] if r["cause"] == "host"]
    assert sum(t["response"]["usage"]["total_tokens"] for t in extra) == (
        combined["host_tokens"] - combined["self_tokens"]
    )
    assert sum(t["elapsed_ms"] for t in extra) / net == pytest.approx(combined["all"]["ms_per_net"])
    assert combined["all"]["delta_ci"][0] < 0 < combined["all"]["delta_ci"][1]
    assert combined["all"]["ms_per_net_ci"] is None
