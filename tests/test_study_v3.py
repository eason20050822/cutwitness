"""Pre-freeze plumbing checks with synthetic replies only. Never run a model in CI."""

import pytest

from cutwitness.corpus.synthetic import pairs
from cutwitness.eval.server import MODEL
from cutwitness.filters import get_filter
from cutwitness.study.protocol import Job
from cutwitness.study_v3 import lock
from cutwitness.study_v3.protocol import Case, derive, measure
from cutwitness.study_v3.run import validate_turn
from cutwitness.study_v3.stats import aggregate, draws, pair_change


class Dummy:
    n = 0

    def chat(self, messages):
        self.n += 1
        return dict(
            model=MODEL,
            id=str(self.n),
            choices=[dict(message=dict(content="YES" if self.n == 1 else "NO"))],
            usage=dict(prompt_tokens=100, completion_tokens=2, total_tokens=102),
        )


@pytest.mark.parametrize("method", ("host", "gate", "auto"))
def test_pair_and_tampering(method):
    pair = pairs("dev")[0]
    text = pair.raw("b")
    view = get_filter("rtk_log_ref").run(text).text()
    case = Case("recovery", Job(pair, "b", "rtk_log_ref", text, view, True), method)
    r = measure(case, Dummy())
    assert len(r["turns"]) == (1 if method == "auto" else 2)
    assert r["initial"] is True and r["answer"] == (method == "auto")
    seen = set()
    turn = r["turns"][0]
    turn["elapsed_ms"] = 1
    validate_turn(turn, seen)
    with pytest.raises(ValueError, match="duplicate"):
        validate_turn(turn, seen)
    turn["messages"][0]["content"] = "tampered"
    with pytest.raises(ValueError, match="prompt"):
        derive(case, r["turns"], 1)


def test_lease_wait_exception_and_ownership(tmp_path, monkeypatch):
    path = tmp_path / "gpu.lock"
    path.write_text("busy")

    def poll(seconds):
        assert seconds == 15 and path.read_text() == "busy"
        path.unlink()

    monkeypatch.setattr(lock.time, "sleep", poll)
    with pytest.raises(RuntimeError):
        with lock.gpu_lease(path):
            assert path.exists()
            raise RuntimeError
    assert not path.exists()
    with lock.gpu_lease(path):
        path.write_text("different owner")
    assert path.read_text() == "different owner"


def test_paired_uncertainty_and_cost():
    wrong = [(0, 100, 2, 3000, 200), (1, 100, 2, 3000, 100)]
    right = [(1, 200, 4, 6000, 300), (1, 100, 2, 3000, 100)]
    up = pair_change(wrong, right)
    down = pair_change(right, wrong)
    mixed = aggregate([[up], [down]], draws(2, False))
    assert mixed["net"] == 0 and mixed["lost"] == 1 and mixed["input_per_net"] is None
    assert mixed["nonpositive_draws"] > 0 and mixed["ci"]["input_per_net"] is None
    positive = aggregate([[up], [up]], draws(2, False))
    assert positive["input_per_net"] == 100 and positive["output_per_net"] == 2
    assert positive["ms_per_net"] == 3 and positive["ci"]["end_ms_per_net"] == [3.1, 3.1]
    assert len(draws(24, True)) == 5000
