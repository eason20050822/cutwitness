from pathlib import Path

import pytest

from cutwitness.cli import main
from cutwitness.synthesis.generic import Generic
from cutwitness.synthesis.generic.learn import fit
from cutwitness.synthesis.generic.slots import joint, matches, parse, structure
from cutwitness.tokens import count


@pytest.mark.parametrize(
    "q,hit,miss",
    [
        ("Did worker=4901 fail?", "ERROR worker=4901", "worker=4902 trace=4901"),
        ("Did worker=4901 fail?", "ERROR worker=4901", "worker=49011"),
        ("Did test/db.py::test_x pass?", "test/db.py::test_x PASSED", "test/db.py::test_xy FAILED"),
        ("Did module a.main fail?", "a.main failed", "a.main2 failed"),
        ("Did host 192.0.2.1 fail?", "192.0.2.1 error", "192.0.2.10 error"),
        ("Did PID 77477 stop?", "pid[77477] stop", "177477"),
        ("Did container bird-02 start?", "INFO bird-02 started", "bird-021"),
        ("Did branch fix/jet merge?", "fix/jet merged", "other/fix/jet merged"),
        ("Did commit 9daca71 fail?", "commit 9daca71", "commit 9daca710"),
        ("Was there HTTP 201 for /v1/a?", "GET /v1/a HTTP/1.1 201", "GET /v1/ab HTTP/1.1 201"),
    ],
)
def test_binding(q, hit, miss):
    assert matches(parse(q), hit)
    assert not matches(parse(q), miss)


def test_nesting_and_negation():
    q = parse("Is device mx-33 enabled?")
    row = '{"id":"mx-33","meta":{"enabled":false}}'
    assert "meta.enabled=False" in joint(q, row)
    assert "not" in structure("mx-33 not healthy")[1]
    assert not parse("Was there an error?").entity


def test_no_test_reader_or_key_memorization(monkeypatch):
    old = Path.read_bytes

    def guarded(path):
        assert "blind" not in path.parts and "real_world" not in path.parts
        return old(path)

    monkeypatch.setattr(Path, "read_bytes", guarded)
    p, c = fit()
    assert p == Generic().program and len(c["folds"]) == 9
    assert all(c["support"][r] >= 2 and "/" not in r for r in p.rules)
    assert any(k.startswith("literal/") and v == 0 for k, v in c["support"].items())
    assert len(set(i for f in c["folds"] for i in f["held_ids"])) == 90


def test_exported_program(tmp_path):
    folder = tmp_path / "output"
    assert (
        main(["synthesize", "--generic", "--filter", "rtk_log_ref", "--output", str(folder)]) == 0
    )
    assert (
        main(
            [
                "audit",
                "--split",
                "dev",
                "--filter",
                "rtk_log_ref",
                "--patch",
                str(folder / "patch.json"),
            ]
        )
        == 0
    )
    assert main(["synthesize", "--generic", "--filter", "head_tail", "--output", str(folder)]) == 3


def test_budget():
    text = "INFO job=blue state=failed\n" * 300
    model = Generic()
    q = "Did job=blue fail?"
    assert count(model.run(text, q).text()) <= count(model.base.run(text, q).text()) + 64
