"""Hand-computable protocol and scoring fixtures. No service or dataset is accessed."""

from collections import Counter

import pytest

from cutwitness.eval import protocol
from cutwitness.eval.stats import ARMS, interval, p95, summarize
from cutwitness.models import Event, Pair
from cutwitness.tokens import count


def example(kind="flip", suffix="0", size=2):
    info = [Event(text=f"context {i}") for i in range(size)]
    positive = Event(text="red failed", subject="red", state="failed")
    other = (
        Event(text="red passed", subject="red", state="passed")
        if kind == "flip"
        else Event(text="red failed later", subject="red", state="failed")
    )
    return Pair(
        id=f"held-{kind}-{suffix}",
        template="synthetic-unit",
        suite="logs",
        split="dev",
        kind=kind,
        question="Did red fail?",
        target="red",
        positive="failed",
        rule="any",
        a=[positive, *info],
        b=[other, *info],
    )


def test_schedule_pairs_each_arm_and_does_not_leak_oracle():
    pool = [example(kind, suffix) for kind in ("flip", "invariant") for suffix in ("0", "1")]
    jobs = protocol.schedule(pool)
    assert len(jobs) == 2 * 2 * len(ARMS)
    assert jobs == protocol.schedule(pool[::-1])
    assert Counter((p.kind, side, arm) for p, side, arm in jobs) == Counter(
        (kind, side, arm) for arm in ARMS for kind in ("flip", "invariant") for side in ("a", "b")
    )
    assert len({p.id for p, _, _ in jobs}) == 2
    messages = protocol.request(pool[0], "filtered")
    assert messages == protocol.request(pool[2], "filtered")
    assert pool[0].id not in str(messages) and pool[0].raw("a") not in str(messages)


def turn(messages, reply, prompt, completion):
    return {
        "messages": messages,
        "elapsed_ms": 1,
        "response": {
            "choices": [{"message": {"content": reply}}],
            "usage": {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "total_tokens": prompt + completion,
            },
        },
    }


def test_recovery_transcript_recomputes_usage_history_and_detects_tampering():
    pair = example(size=100)
    view = pair.raw("a")
    assert count(view) > 384
    first = "READ red"
    evidence, follow = protocol.recovery(pair, "a", first)
    assert 0 < count(evidence) <= 128
    messages = protocol.request(pair, view)
    second = [
        *messages,
        {"role": "assistant", "content": first},
        {"role": "user", "content": follow},
    ]
    turns = [turn(messages, first, 500, 3), turn(second, "yes.", 640, 2)]
    job = (pair, "a", "identity")
    row = protocol.derive(*job, turns, view, evidence, False, 3)
    protocol.validate(row, job, False)
    assert not row["first_correct"] and row["correct"] and not row["over_budget"]
    assert row["tokens"] == 1145
    assert row["read_tokens"] == count(evidence)
    overflow = protocol.derive(pair, "a", "rtk_log_ref", turns, view, evidence, False, 3)
    assert overflow["over_budget"] and overflow["answer"] and not overflow["correct"]
    for change in ({"truth": False}, {"tokens": 642}, {"turns": turns[:1]}, {"turns": turns * 2}):
        with pytest.raises(ValueError):
            protocol.validate({**row, **change}, job, False)
    second.pop()
    with pytest.raises(ValueError, match="recovery mismatch"):
        protocol.validate(row, job, False)


def test_usage_and_answer_edges():
    bad = turn([], "YES", 5, 2)
    bad["response"]["usage"]["total_tokens"] = 99
    with pytest.raises(ValueError):
        protocol.usage(bad)
    assert protocol.answer(" No. ") is False
    assert protocol.answer("yes or no") is None
    assert protocol.answer("READ red") is None
    assert protocol.recovery(example(), "a", "YES") is None
    assert protocol.recovery(example(), "a", "READ") is None


def ledger():
    """Two equally weighted clusters; answers vary while facts stay paired."""
    facts = [True, False, True, True] * 2
    overrides = {
        "identity": {0: False},
        "head_tail": {0: False, 4: None, 6: False},
        "field_aware_v1": {7: False},
        "rtk_log_ref": {},
        "context_mode_ref": dict.fromkeys(range(8)),
    }
    rows = []
    for arm in ARMS:
        for i, truth in enumerate(facts):
            answer = overrides[arm].get(i, truth)
            over = arm == "rtk_log_ref" and i == 0
            read = arm == "head_tail" and i == 2
            good = answer == truth and not over
            rows.append(
                {
                    "filter": arm,
                    "template": f"t{i // 4}",
                    "id": f"pair{i // 2}",
                    "side": "ab"[i % 2],
                    "kind": "flip" if i % 4 < 2 else "invariant",
                    "truth": truth,
                    "answer": answer,
                    "correct": good,
                    "first_correct": good and not read,
                    "over_budget": over,
                    "tokens": 18 if read else 11,
                    "turns": [{}] * (2 if read else 1),
                    "cold": i == 0,
                    "elapsed_ms": 100 if i == 0 else i,
                }
            )
    return rows


def test_summary_keeps_all_denominators_and_accounts_for_full_failures():
    stats = summarize(ledger())
    head = stats["head_tail"]
    assert (head["n"], head["pairs"], head["correct"]) == (8, 4, 5)
    assert (head["first_exact"], head["exact"]) == (0, 1 / 4)
    assert head["reads"] == head["transitions"]["wrong_right"] == 1
    assert head["tokens_per_correct"] == 95 / 5
    assert head["invalid"] == 1
    assert head["invariant_break"] == 1 / 2 and head["wrong_assertion"] == 2 / 8
    assert head["full_also_wrong"] == 1 and head["lost_vs_full"] == 2
    assert stats["field_aware_v1"]["recovered_vs_full"] == 1
    assert stats["context_mode_ref"]["tokens_per_correct"] is None
    assert stats["context_mode_ref"]["invalid"] == 8
    assert stats["rtk_log_ref"]["raw_exact"] == 1
    assert stats["rtk_log_ref"]["exact"] == 3 / 4
    assert (head["p95_ms"], head["warm_p95_ms"]) == (100, 7)
    assert p95(list(range(1, 21))) == 19


def test_paired_bootstrap_preserves_constant_delta_across_heterogeneous_templates():
    rows = ledger()
    stats = summarize(rows)
    assert stats == summarize(rows[::-1])
    assert interval([0.25]) == [0.25, 0.25]
    # Head scores [0.5, 0], field scores [1, 0.5]. Both pairs in a template
    # must be resampled together and the two arms must use identical draws.
    assert stats["head_tail"]["ci"] == [0, 0.5]
    assert stats["head_tail"]["delta_ci"] == [0, 0]
    assert stats["field_aware_v1"]["ci"] == [0.5, 1]
    assert stats["field_aware_v1"]["delta"] == 0.5
    assert stats["field_aware_v1"]["delta_ci"] == [0.5, 0.5]


def test_missing_mismatched_or_unbalanced_records_cannot_be_scored():
    rows = ledger()
    for change in ("template", "id", "side", "kind", "truth"):
        with pytest.raises(ValueError):
            summarize([{**rows[0], change: "different"}, *rows[1:]])
    for subset in (rows[:-1], [*rows, rows[0]], [r for r in rows if r["kind"] == "flip"]):
        with pytest.raises(ValueError):
            summarize(subset)
