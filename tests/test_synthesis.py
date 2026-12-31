"""Only development and hand-built private inputs are touched by these tests."""

import json
import runpy
import subprocess
import sys

import pytest

from cutwitness.byol import Logs
from cutwitness.cli import main
from cutwitness.corpus.synthetic import pairs
from cutwitness.filters import get_filter
from cutwitness.models import View
from cutwitness.study_v3.cpu import train
from cutwitness.synthesis import NAME, Patched, PreservationPatch, frozen
from cutwitness.synthesis.engine import Example, synthesize
from cutwitness.synthesis.features import signatures
from cutwitness.synthesis.gate import ARMS, HIGH, LOW, gate
from cutwitness.tokens import count
from cutwitness.witness import observe


@pytest.mark.parametrize(
    "a,b,key",
    [
        ("latency=short", "latency=long", "latency"),
        ('{"task":"a"}', '{"task":"b"}', "task"),
        ("HTTP/200", "HTTP/503", "@http"),
        ('"GET / HTTP/1.1" 404', '"GET / HTTP/1.1" 500', "@http"),
        ("api/src.py:2", "cli/src.py:2", "@path"),
        ("host-1234", "host-9876", "@host"),
        ("build[dev]", "build[prod]", "build[]"),
        ("test_x.py::test_ping", "test_x.py::test_pong", "@test"),
    ],
)
def test_signatures(a, b, key):
    assert key in signatures(a, b)
    assert signatures(a + " trace=8888", a + " trace=7777") == set()


def test_frozen_dev_frontier():
    cert = train()
    assert cert["search"]["tested"] == 2 ** len(cert["search"]["order"])
    assert cert["search"]["exhaustive"]
    assert cert["selected"]["strict"] == 0
    for a, b in zip(cert["pareto"], cert["pareto"][1:]):
        assert a["tokens"] < b["tokens"] and a["strict"] > b["strict"]
    for r in cert["rounds"]:
        assert r["chosen"] in {key for w in r["counterexamples"] for key in w["candidates"]}
        assert all(w["diff"] for w in r["counterexamples"])
    for p in pairs("dev"):
        assert observe(p, frozen()).grade != "strict"


def case(a, b, question="Has region=east ever failed?"):
    return Example(
        "local", Logs(question=question, a=View(stdout=a.encode()), b=View(stdout=b.encode()))
    )


def test_no_blind_training():
    dev = pairs("dev")[0]
    for split in ("real", "blind"):
        with pytest.raises(ValueError, match="development"):
            synthesize(
                [Example("x", dev.model_copy(update={"split": split}))], get_filter("identity")
            )


def test_no_fallback_or_private_values():
    sample = case("region=north", "region=east")
    base = get_filter("error_grep")
    repaired = synthesize([sample], base)
    assert repaired["selected"]["rules"] == ["region"]
    assert synthesize([sample], base, max_extra=0)["selected"]["strict"] == 1
    assert synthesize([case("opaque-a", "opaque-b")], base)["selected"]["strict"] == 1
    assert synthesize([sample], base, limit=1)["selected"]["strict"] == 1
    with pytest.raises(ValueError):
        PreservationPatch(base="identity", rules=[".*"])


def test_external_command_and_generated_cases(tmp_path):
    # Explicit, trusted executable. Suppress stdout, keep the exit status and stderr.
    program = tmp_path / "fold.py"
    program.write_text("import sys\nsys.stdin.read()\nsys.stderr.write('fold')\nsys.exit(7)\n")
    argv = [sys.executable, str(program)]
    if sys.platform == "win32":
        cmd = subprocess.list2cmdline(argv)
    else:
        import shlex

        cmd = shlex.join(argv)
    a, b = tmp_path / "a", tmp_path / "b"
    a.write_bytes(b"region=north\n")
    b.write_bytes(b"region=east\n")
    args = [
        "check-pair",
        "--a",
        str(a),
        "--b",
        str(b),
        "--question",
        "Has region=east failed?",
        "--cmd",
        cmd,
    ]
    origin = tmp_path / "original"
    assert main([*args, "--export-ci", str(origin)]) == 1
    witness = origin / "witness.json"
    raw = json.loads(witness.read_bytes())
    raw["filter"]["command"] = "untrusted and unused"
    witness.write_text(json.dumps(raw), encoding="utf8")
    folder = tmp_path / "repair"
    assert (
        main(["synthesize", "--cmd", cmd, "--witness", str(witness), "--output", str(folder)]) == 0
    )
    patch = folder / "patch.json"
    assert "east" not in patch.read_text() and "command" not in patch.read_text()
    assert main([*args, "--patch", str(patch)]) == 0
    spec = runpy.run_path(str(folder / "test_cutwitness_regression.py"))
    for row in spec["CASES"]:
        spec["test_preservation"](row)
    assert len(spec["CASES"]) == 2
    assert (folder / "pareto.svg").is_file()
    assert main(["synthesize", "--filter", "identity", "--output", str(folder)]) == 3


def test_apply_single_log_with_patch_and_stdin(tmp_path, capsysbinary):
    patch = tmp_path / "rules.json"
    patch.write_text(PreservationPatch(base="error_grep", rules=["region"]).model_dump_json())
    log = tmp_path / "trace.log"
    log.write_bytes(b"region=east\r\n")
    assert (
        main(
            [
                "apply",
                "--filter",
                "error_grep",
                "--input",
                str(log),
                "--question",
                "region=east?",
                "--patch",
                str(patch),
            ]
        )
        == 0
    )
    assert capsysbinary.readouterr().out == b"\n[keep]\nregion=east"
    raw = b"first\r\nsecond\x00\n"
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from cutwitness.cli import main;raise SystemExit(main())",
            "apply",
            "--filter",
            "identity",
            "--question",
            "ok?",
        ],
        input=raw,
        capture_output=True,
        check=True,
    )
    assert proc.stdout == raw and proc.stderr == b""


def test_channels_and_different_base():
    class Shell:
        name = "shell"

        def run(self, text, question):
            return View(stdout=b"head", stderr=b"stderr", exit_code=9)

    patch = PreservationPatch(base="shell", rules=("worker",), limit=12)
    with pytest.raises(ValueError, match="base"):
        Patched(get_filter("identity"), patch)
    out = Patched(Shell(), patch).run("worker=1015\nworker=1016\n", "worker=1016?")
    assert b"1016" in out.stdout and out.stderr == b"stderr" and out.exit_code == 9
    assert count(out.text()) <= count("head") + 12


def test_unknown_witness_and_unstable():
    class Counter:
        name = "random"
        n = 0

        def run(self, text, q):
            self.n += 1
            return View(stdout=str(self.n).encode())

    with pytest.raises(ValueError, match="unstable"):
        synthesize([case("x", "z")], Counter())


def test_gate_minorities_and_abstention(tmp_path, capsys):
    q = "Did worker=1002 emit ERROR?"
    common = "ERROR worker=1001 timeout\n" * 40
    assert gate(common, q).groups[0]["mark"] == LOW
    log = common + "ERROR worker=1002 timeout\n"
    d = gate(log, q)
    assert d.indices == [40] and d.extra == "ERROR worker=1002 timeout"
    assert d.groups[0]["mark"] == HIGH and 2 <= d.marker_tokens <= 5
    assert not gate(log, "Did worker=1009 emit ERROR?").extra
    assert not gate("INFO worker=1002 runner=44\nINFO worker=1002 runner=45\n", q).extra
    f = tmp_path / "data"
    f.write_text(log, encoding="utf8")
    assert main(["gate", "--input", str(f), "--question", q]) == 0
    assert json.loads(capsys.readouterr().out)["indices"] == [40]


@pytest.mark.parametrize("arm", ARMS)
def test_gate_original_only_and_bounded(arm):
    assert all(2 <= count(t) <= 5 for t in (HIGH, LOW))
    for p in pairs("dev")[:32]:
        text = p.raw("a")
        d = gate(text, p.question, arm)
        assert count(d.extra) <= 96 and len(d.indices) <= 2
        assert d.extra == "\n".join(text.splitlines()[i] for i in d.indices)
        assert all(
            any(g["mark"] == HIGH and i in g["eligible"] for g in d.groups) for i in d.indices
        )
        assert d.marker_tokens == count(d.view) - count(
            get_filter(arm).run(text, p.question).text()
        )


def test_gate_long_lines_and_duplicate_marker():
    q = "Was worker=1002 present?"
    text = "INFO worker=1001\n" + "INFO worker=1002" + " extra" * 120
    assert not gate(text, q).extra
    source = "first\n[...]\n" + "worker=1001\n" * 300 + "end"
    d = gate(source, q, "head_tail")
    assert "[...]\n" in d.view and d.view.count("[L]") == 1
    assert main(["audit", "--split", "dev", "--filter", NAME]) == 0
