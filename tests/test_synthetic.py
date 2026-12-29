"""The development suite must work with no held-out corpus on disk."""

import json
from collections import Counter
from pathlib import Path

import pytest

from cutwitness.corpus import synthetic


def test_isolated_development_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ws = tmp_path / "dev"
    ws.mkdir()
    manifest = Path(synthetic.__file__).parent / "dev" / "templates.json"
    (ws / manifest.name).write_bytes(manifest.read_bytes())
    monkeypatch.setattr(synthetic, "files", lambda package: tmp_path)
    records = synthetic.pairs()
    assert records == synthetic.pairs("dev")
    assert {p.split for p in records} == {"dev"}
    assert len({p.id for p in records}) == len(records) == 80
    assert {p.suite for p in records} == {"logs", "ci", "files", "jsonl"}
    assert len({p.template for p in records}) == 10
    for i in range(10):
        group = records[8 * i : 8 * i + 8]
        assert {p.template for p in group} == {f"d{i + 1:02d}"}
        assert [p.kind for p in group] == ["flip"] * 6 + ["invariant"] * 2
        assert Counter((p.truth("a"), p.truth("b")) for p in group) == {
            (False, True): 3,
            (True, False): 3,
            (True, True): 1,
            (False, False): 1,
        }


def test_counterfactual_edits() -> None:
    for pair in synthetic.pairs():
        delta = [(a, b) for a, b in zip(pair.a, pair.b, strict=True) if a.text != b.text]
        if pair.kind == "invariant":
            assert len(delta) == 1
            a, b = delta[0]
            assert (a.subject, a.state) == (b.subject, b.state)
        elif pair.rule == "any":
            assert len(delta) == 1
            a, b = delta[0]
            assert (a.subject != b.subject) ^ (a.state != b.state)
        else:
            assert len(delta) == 2
            assert all(a.subject == b.subject == pair.target for a, b in delta)
            assert [a.state for a, _ in delta] == [b.state for _, b in reversed(delta)]
        if pair.suite == "jsonl":
            for event in pair.a + pair.b:
                fields = json.loads(event.text)
                assert isinstance(fields, dict)
                assert event.state in fields.values()


def test_documented_example_and_independent_oracle() -> None:
    pair = synthetic.pairs()[0]
    assert pair.id == "d01-f0"
    assert pair.raw("a") == "WARN worker=1002 queue slow\n" + "ERROR worker=1001 timeout\n" * 40
    assert pair.raw("b").endswith("ERROR worker=1002 timeout\n")
    assert not pair.truth("a") and pair.truth("b")
    # Swapping the rendering alone must not change the oracle.
    changed = pair.b[-1].model_copy(update={"text": "WARN worker=1002 queue slow"})
    assert pair.model_copy(update={"b": [*pair.b[:-1], changed]}).truth("b")
