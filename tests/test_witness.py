"""Small witnesses with known oracles and independently checkable deletions."""

import pytest

from cutwitness.filters import get_filter
from cutwitness.models import Event, Pair, View
from cutwitness.tokens import clip, count
from cutwitness.witness import classify, observe
from cutwitness.witness.ddmin import minimize, select, verify

LEFT = b"[[cw:0123456789abcdef]]"
RIGHT = b"[[cw:f1e2d3c4b5a69788]]"
FAIL = Event(text="result=FAIL", subject="job", state="failed")
PASS = Event(text="result=PASS", subject="job", state="passed")


def case(a=None, b=None, kind="flip", rule="any"):
    return Pair(
        id="example",
        template="unit",
        suite="ci",
        split="dev",
        kind=kind,
        question="Did the job fail?",
        target="job",
        positive="failed",
        rule=rule,
        a=[FAIL] if a is None else a,
        b=[PASS] if b is None else b,
    )


@pytest.mark.parametrize("rule,expected", [("first", True), ("last", False), ("any", True)])
def test_oracle_uses_annotations_in_order_not_substrings(rule, expected):
    skip = Event(text="FAIL", subject="job", state="failed", relevant=False)
    other = Event(text="FAIL", subject="other", state="failed")
    a = [skip, FAIL, PASS, other]
    b = [skip, PASS, FAIL, other]
    pair = case(a, b, "invariant" if rule == "any" else "flip", rule)
    assert pair.truth("a") is expected
    assert pair.truth("b") is (rule != "first")
    assert pair.raw("a").endswith("result=PASS\nFAIL\n")


def test_invalid_or_indistinguishable_inputs_are_rejected():
    for bad in ([], [PASS, PASS], [FAIL], [FAIL.model_copy(update={"text": "broken"})]):
        with pytest.raises(ValueError):
            case(b=bad)
    assert not case(b=[Event(text="absent")], rule="last").truth("b")


def test_strict_sees_binary_channels_and_exit_status_but_not_timing():
    a = View(stdout=b"\xff", stderr=b"\x80", elapsed_ms=1)
    assert a.text() == View(stdout=b"\xfe").text()
    assert View.model_validate_json(a.model_dump_json()) == a
    assert classify(case(), a, a.model_copy(update={"elapsed_ms": 9})) == "strict"
    for change in (
        {"stdout": b"\xfe"},
        {"stderr": b"\x81"},
        {"exit_code": 8},
        {"stdout": b"\xff[truncated]"},
        {"stdout": b"\xff\n"},
    ):
        assert classify(case(), a, a.model_copy(update=change)) == "clear"


def test_canonical_preserves_handle_aliasing_across_channels_and_literal_data():
    a = View(stdout=LEFT + b" job=1001", stderr=LEFT)
    b = View(stdout=RIGHT + b" job=1001", stderr=RIGHT)
    assert classify(case(), a, b) == "canonical"
    assert classify(case(), a, b.model_copy(update={"stderr": LEFT})) == "clear"
    assert classify(case(), a, b.model_copy(update={"stdout": RIGHT + b" job=1002"})) == "clear"
    for literal in (b"[[cw:0]]", b"\x00h0\x00", b"[[cw:0123]]", b"0123456789abcdef"):
        assert classify(case(), View(stdout=LEFT), View(stdout=literal)) == "clear"


def test_invariant_drift_and_actual_decision_flips_remain_separate_from_strict():
    pair = case([FAIL], [FAIL.model_copy(update={"text": "FAIL #2"})], "invariant")
    a = View(stdout=b"same " + LEFT)
    assert classify(pair, a, a) == "clear"
    assert classify(pair, a, View(stdout=b"same " + RIGHT)) == "clear"
    assert classify(pair, a, a, (False, True)) == "invariant_break"
    assert (
        classify(pair, a, View(stdout=b"a completely different observation")) == "invariant_break"
    )
    assert classify(pair, a, a.model_copy(update={"exit_code": 2})) == "invariant_break"


class NonMonotone:
    """Visibility collapses at 3, 6, 9 lines, but not at adjacent sizes."""

    name = "non_monotone"

    def __init__(self, handles):
        self.handles = handles
        self.calls = []

    def run(self, text, question=""):
        self.calls.append((text, question))
        if len(text.splitlines()) % 3:
            return View(stdout=text.encode())
        marker = LEFT if text.startswith("result=FAIL") else RIGHT
        return View(stdout=marker if self.handles else b"summary")


@pytest.mark.parametrize("handles,grade", [(False, "strict"), (True, "canonical")])
def test_synchronous_ddmin_replays_trials_and_proves_local_not_global_minimum(handles, grade):
    noise = [Event(text=f"context {i}") for i in range(8)]
    pair = case([FAIL, *noise], [PASS, *noise])
    adapter = NonMonotone(handles)
    result = minimize(pair, adapter)
    assert result.final.grade == grade
    assert result.elapsed_ms >= 0
    indices = list(range(9))
    replay = NonMonotone(handles)
    observe(pair, replay)
    for step in result.attempts:
        assert step.elapsed_ms >= 0 and step.removed
        assert set(step.removed) <= set(indices)
        trial = [i for i in indices if i not in step.removed]
        if 0 in trial:
            reduced = select(pair, trial)
            assert (reduced.truth("a"), reduced.truth("b")) == (True, False)
            assert step.reason == observe(reduced, replay).grade
        else:
            assert step.reason == "oracle"
        assert step.accepted == (step.reason == grade)
        if step.accepted:
            indices = trial
        assert len(indices) == step.remaining
    assert adapter.calls == replay.calls
    assert indices == result.kept
    assert result.steps == [step.removed for step in result.attempts if step.accepted]
    assert len(indices) == 6
    assert observe(select(pair, indices[:3]), adapter).grade == grade
    for i in indices[1:]:
        assert observe(select(pair, [j for j in indices if j != i]), adapter).grade == "clear"
    verify(pair, adapter, result)
    with pytest.raises(ValueError, match="unstable"):
        verify(pair, get_filter("identity"), result)


def test_minimizer_preserves_direction_and_rejects_nonminimal_claim():
    pair = case([FAIL, PASS], [PASS, FAIL], rule="last")
    adapter = get_filter("error_grep")
    result = minimize(pair, adapter)
    assert result.kept == [1]
    assert result.final.grade == "strict"
    with pytest.raises(ValueError, match="not locally minimal"):
        verify(pair, adapter, result.model_copy(update={"kept": [0, 1]}))
    with pytest.raises(ValueError, match="unstable"):
        verify(pair, adapter, result.model_copy(update={"kept": [0]}))
    with pytest.raises(ValueError):
        minimize(pair, get_filter("identity"))
    single = minimize(case(), adapter)
    assert single.kept == [0] and not single.steps
    verify(case(), adapter, single)


@pytest.mark.parametrize("tail", [True, False])
def test_clip_does_not_split_unicode_or_exceed_actual_token_budget(tail):
    text = "🦋重试 e\u0301 /build/工作区\t📌\n错误💥"
    assert count("") == 0
    assert clip(text, 0, tail) == ""
    assert clip(text, count(text), tail) == text
    for n in range(1, count(text)):
        part = clip(text, n, tail)
        assert count(part) <= n
        assert (text.endswith if tail else text.startswith)(part)
