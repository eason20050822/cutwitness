import json
from collections import Counter
from pathlib import Path

from cutwitness.postmortem import failures


def test_attribution_uses_observed_stage_not_a_causal_assumption():
    rows = json.loads(Path("benchmarks/v3_llm.json").read_bytes())["rows"]
    records = failures(rows)
    assert Counter(r["stage"] for r in records) == {"marked": 2, "continuation": 5}
    errors = [s for r in records for s in r["sides"] if s["final"] != s["truth"]]
    assert len(errors) == 9
    assert all(any(line["shown"] for line in s["evidence"]) for s in errors)
    assert not any(line["decisive"] for s in errors for line in s["retrieved"])
    assert sum(not s["retrieved"] for s in errors) == 1
