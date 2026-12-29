import json
from collections import Counter
from pathlib import Path

import pytest

from cutwitness.study.protocol import extract, follow, marker, schedule
from cutwitness.study.run import V1, metadata, sampling
from cutwitness.study.stats import balance, draws, recovery_score


def test_source_checks_and_arm_membership():
    assert metadata("real")["v1"] == V1
    assert sampling("real")["max_tokens"] == 96
    assert sampling("recovery")["max_tokens"] == 24
    real = schedule("real")
    assert len(real) == 240
    assert all(n == 48 for n in Counter(j.arm for j in real).values())
    old = json.loads(Path("benchmarks/real_llm_results.json").read_text(encoding="utf-8"))
    selected = {r["id"] for r in old["rows"] if r["kind"] == "flip"}
    jobs = schedule("recovery")
    assert {j.pair.id for j in jobs} == selected
    assert len(jobs) == 120
    assert sum(j.strict for j in jobs) == 30
    assert sum(marker(j.view) is not None for j in jobs) == 116


@pytest.mark.parametrize(
    "text,expected",
    [
        ("abc\n[...]\nabc", True),
        ("[×13] failure", True),
        ("[[cw:0123456789abcdef]]\ntext", True),
        ("[other] 2\na\nb", False),
        ("[other] 3\na\nb", True),
        ("[×1] example", False),
        ("trace 1001", False),
    ],
)
def test_visible_markers(text, expected):
    assert bool(marker(text)) is expected


def test_no_second_read_and_no_ground_truth_decision():
    jobs = schedule("recovery")
    marked = next(j for j in jobs if marker(j.view))
    assert follow("recovery", marked, "YES")[:2] == follow("recovery", marked, "NO")[:2]
    assert follow("recovery", marked, "NO")[0] == "host"
    assert follow("recovery", marked, "READ lost")[0] == "self"
    plain = next(j for j in jobs if not marker(j.view))
    assert follow("recovery", plain, "YES") == ("none", "", [])
    assert follow("real", marked, "READ x") == ("none", "", [])


def test_verbatim_quote_and_answer_are_separate():
    j = next(j for j in schedule("real") if j.arm == "identity")
    q = j.text.strip()[:6]
    assert extract(f"EVIDENCE: {q}\nANSWER: YES", j)["verified"]
    invalid = extract("EVIDENCE: invented-token\nANSWER: NO", j)
    assert invalid["answer"] is False and not invalid["verified"]
    assert extract("ANSWER: YES\nANSWER: NO", j)["answer"] is None


def test_paired_cost_net_and_cluster_sampling():
    pair = [{"self_correct": True, "host_correct": False, "cause": "none"}] * 2
    s = recovery_score(balance(pair))
    assert s["net"] == -1 and s["ms_per_net"] is None
    assert len(draws(True)) == len(draws(False)) == 5000
    for row in draws(True)[:20]:
        assert len(row) == 24
        assert all(len({j // 4 for j in row[i : i + 4]}) == 1 for i in range(0, 24, 4))
