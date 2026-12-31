import json

import pytest

from cutwitness.cli import main
from cutwitness.filters import get_filter
from cutwitness.study_v4.anchor import continuation, decide
from cutwitness.study_v4.capture import truth_events
from cutwitness.study_v4.stats import anchored
from cutwitness.tokens import count

QUESTION = "Did worker=1002 fail?"
PAD = "INFO worker=10020 success\n" * 100


def inspect(middle, first="NO", q=QUESTION, arm="head_tail"):
    text = PAD + middle + "\n" + PAD
    return decide(text, q, arm, get_filter(arm).run(text, q).text(), first)


def test_exact_fold():
    d = inspect("ERROR host=1002 failed\nERROR worker=1002 failed\nERROR worker=10020 failed")
    assert d["indices"] == [101] and d["extra"] == "ERROR worker=1002 failed"
    assert d["tokens"] == count(d["extra"]) <= 64
    assert "only when" in continuation([], QUESTION, "NO", d)[-1]["content"]
    assert not inspect("ERROR worker=1002 failed", "YES")["extra"]
    assert not inspect("ERROR worker=10020 failed")["extra"]
    assert not inspect("INFO worker=1002 success")["extra"]


def test_no_anchor_no_visible_and_no_truncation():
    assert inspect("dropped", q="Did anything fail?")["reason"] == "unresolved_entity"
    assert inspect("ERROR worker=1002 failed", arm="rtk_log_ref")["reason"] == "no_hidden_target"
    assert inspect("worker=1002 failed" + " detail" * 90)["reason"] == "over_budget"
    assert (
        inspect(
            "worker=1002 passed\nworker=1002 failed", q="Did the first worker=1002 event fail?"
        )["reason"]
        == "already_agrees"
    )
    assert (
        inspect("worker=1002 passed\nworker=1002 failed", q="Did the last worker=1002 event fail?")[
            "extra"
        ]
        == "worker=1002 failed"
    )


def test_path_and_status():
    assert (
        inspect("/api/v1x HTTP 403\n/api/v1 HTTP 401", q="Did GET /api/v1 return 403?")["reason"]
        == "already_agrees"
    )
    assert inspect(
        "lib.py: flagged [-Wformat]\nlib.py: flagged [-Wshadow]", q="Did lib.py trigger -Wformat?"
    )["indices"] == [100]
    assert not continuation([], "q", "NO", {"extra": ""})


def test_cli(tmp_path, capsys):
    p = tmp_path / "a"
    p.write_text(PAD + "worker=1002 failed\n" + PAD, encoding="utf-8")
    assert (
        main(
            [
                "gate",
                "--anchored",
                "--first",
                "NO",
                "--question",
                QUESTION,
                "--input",
                str(p),
                "--filter",
                "head_tail",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["decision"]["indices"] == [100]


def test_truth_must_match_the_observed_diagnostic():
    plan = dict(
        id="probe", tool="ruff", files=["app.py"], states=[["F821"]], positive="F821", slot=0
    )
    with pytest.raises(ValueError, match="one verified observation"):
        truth_events(plan, 0, ["app.py:1:8: F401 unused"])
    assert truth_events(plan, 0, ["app.py:1:8: F821 missing"])[0]["truth"]


def test_anchored_never_charges_host_continuation():
    branch = dict(turn=None, prep_ms=3, decision=dict(tokens=0), correct=True, answer=True)
    row = dict(turns=["first", "expensive"], prep_ms=10, anchor=branch)
    assert anchored(row)["turns"] == ["first"] and anchored(row)["prep_ms"] == 13
    branch["turn"] = "new"
    assert anchored(row)["turns"] == ["first", "new"] and anchored(row)["prep_ms"] == 10
