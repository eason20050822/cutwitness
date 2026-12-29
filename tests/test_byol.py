import json
import runpy
import sys
from xml.etree import ElementTree as ET

import pytest

from cutwitness.byol import Logs, align, inspect_logs, observe_logs, render
from cutwitness.ci import annotation
from cutwitness.cli import main
from cutwitness.corpus.synthetic import pairs
from cutwitness.filters import get_filter
from cutwitness.models import View


def fixture(tmp_path, left=b"ok\nA\r\nok\n", right=b"ok\nextra\nB\r\nok\n"):
    a, b = tmp_path / "a & b.log", tmp_path / "b.log"
    a.write_bytes(left)
    b.write_bytes(right)
    return ["check-pair", "--a", str(a), "--b", str(b), "--question", "Status <tag>?"]


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("", "tail"),
        ("a\r\nb\n", "a\nb\n"),
        ("ok\nB", "ok\nB\n"),
        ("x\nz", "a\nx\nz"),
        ("a\nb\nc\nd\n", "a\nc\n"),
        ("重复\n" * 5000, "重复\n" * 4000 + "1\n" + "重复\n" * 1000),
    ],
)
def test_alignment_roundtrip(a, b):
    units = align((a, b))
    assert render(units, list(range(len(units)))) == (a, b)
    assert any(a != b for a, b in units)


def test_minimality_rechecks_both_raw_difference_and_filter():
    p = pairs()[0]
    logs = Logs(
        a=View(stdout=p.raw("a").encode()), b=View(stdout=p.raw("b").encode()), question=p.question
    )
    adapter = get_filter("rtk_log_ref")
    result = inspect_logs(logs, adapter, True)
    kept = result["reduction"]["kept"]
    assert len(kept) == 3
    units = align(logs.inputs())
    for i in range(len(kept)):
        trial = render(units, kept[:i] + kept[i + 1 :])
        assert observe_logs(logs, adapter, trial).grade != "strict"


def test_full_delivery_and_replay(tmp_path, capsys):
    args = fixture(tmp_path, b"<script>wrong()</script>\nA\r\n", b"B\n")
    directory = tmp_path / "export"
    xml = directory / "test.xml"
    assert (
        main(
            [
                *args,
                "--filter",
                "error_grep",
                "--export-ci",
                str(directory),
                "--github-annotations",
                "--junit-xml",
                str(xml),
            ]
        )
        == 1
    )
    output = capsys.readouterr().out
    assert "::error title=CutWitness Strict Collision::" in output
    assert "wrong()" not in output
    root = ET.parse(xml).getroot()
    assert root.attrib["failures"] == "1"
    assert root.find("testcase/failure").attrib["type"] == "StrictCollision"
    report = (directory / "report.html").read_text(encoding="utf-8")
    assert "<script>" not in report and "&lt;script&gt;" in report
    assert "␍" in report and "Status &lt;tag&gt;?" in report
    path = directory / "witness.json"
    witness = json.loads(path.read_text(encoding="utf8"))
    assert witness["example"]["expected"]["truth"] is None
    assert len(witness["reduction"]["kept"]) == 1
    assert Logs.model_validate(witness["pair"]).a.stdout.endswith(b"A\r\n")
    test = runpy.run_path(str(directory / "test_cutwitness_regression.py"))
    with pytest.raises(AssertionError):
        test["test_distinguishable_outputs"]()
    assert main(["shrink", "--witness", str(path), "--filter", "identity"]) == 0
    assert json.loads(capsys.readouterr().out)["observation"]["grade"] == "clear"


def test_stderr_exit_and_identical_inputs_are_not_collisions(tmp_path):
    args = fixture(tmp_path) + ["--filter", "error_grep", "--shrink"]
    f = tmp_path / "err"
    f.write_bytes(b"\xff!")
    assert main([*args, "--stderr-a", str(f)]) == 0
    assert main([*args, "--exit-b", "-1"]) == 0
    assert (
        main([*args, "--stderr-a", str(f), "--stderr-b", str(f), "--exit-a", "9", "--exit-b", "9"])
        == 1
    )
    assert main([*fixture(tmp_path, b"", b""), "--filter", "identity"]) == 0
    assert main([*fixture(tmp_path, b"ok", b""), "--filter", "error_grep", "--shrink"]) == 1


def test_external_canonical_preserves_warning(tmp_path, capsys):
    script = tmp_path / "handles.py"
    script.write_text(
        "import hashlib,sys\nprint('[[cw:'+hashlib.sha256(sys.stdin.buffer.read()).hexdigest()[:16]+']]')",
        encoding="utf8",
    )
    cmd = f'"{sys.executable}" "{script}"'
    xml = tmp_path / "out.xml"
    assert (
        main(
            [
                *fixture(tmp_path),
                "--cmd",
                cmd,
                "--filter-version",
                "test-rev",
                "--export-ci",
                str(tmp_path),
                "--junit-xml",
                str(xml),
                "--github-annotations",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "canonical" in out and "::error" not in out
    assert ET.parse(xml).getroot().attrib["failures"] == "0"
    data = json.loads((tmp_path / "witness.json").read_text(encoding="utf8"))
    assert data["filter"]["version"] == "test-rev"
    assert data["reduction"]["final"]["grade"] == "canonical"
    test = runpy.run_path(str(tmp_path / "test_cutwitness_regression.py"))
    with pytest.raises(AssertionError):
        test["test_distinguishable_outputs"]()


def test_audit_junit_includes_clear_and_blocking(tmp_path, capsys):
    xml = tmp_path / "ci" / "results.xml"
    assert (
        main(
            [
                "audit",
                "--filter",
                "rtk_log_ref",
                "--split",
                "dev",
                "--junit-xml",
                str(xml),
                "--github-annotations",
            ]
        )
        == 1
    )
    root = ET.parse(xml).getroot()
    assert len(root.findall("testcase")) == 80
    failures = root.findall("testcase/failure")
    assert 0 < len(failures) < 80
    assert capsys.readouterr().out.count("::error title=") == len(failures)
    assert annotation("x%\n::warning::y\r").endswith("x%25%0A::warning::y%0D")


def test_junit_error_and_path_protection(tmp_path):
    args = fixture(tmp_path)
    xml = tmp_path / "out.xml"
    assert main([*args, "--cmd", "missing-cw-binary-42", "--junit-xml", str(xml)]) == 3
    assert ET.parse(xml).find("testcase/error") is not None
    with pytest.raises(SystemExit):
        main([*args, "--filter", "identity", "--junit-xml", args[2]])
    assert (tmp_path / "a & b.log").read_bytes() == b"ok\nA\r\nok\n"
