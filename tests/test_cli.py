import json
import subprocess
import sys
from pathlib import Path

import pytest

from cutwitness.cli import main


def dev(*options: str) -> int:
    return main(["audit", "--split", "dev", *options])


@pytest.mark.parametrize("command", ["audit", "shrink", "bench-cpu", "bench-llm", "export-demo"])
def test_help_without_running(command, capsys):
    with pytest.raises(SystemExit) as err:
        main([command, "--help"])
    assert err.value.code == 0
    assert "Exit codes" in capsys.readouterr().out


def test_clean_identity(capsys):
    assert dev("--filter", "identity") == 0
    text = capsys.readouterr().out
    assert "pairs=80  strict=0" in text
    assert "\033[" not in text


def test_strict_roundtrip(tmp_path: Path, capsys):
    folder = tmp_path / "ci"
    html = tmp_path / "report" / "index.html"
    assert (
        dev(
            "--filter",
            "rtk-log-ref",
            "--pair",
            "d01-f0",
            "--shrink",
            "--report-html",
            str(html),
            "--export-ci",
            str(folder),
        )
        == 1
    )
    assert "strict=1" in capsys.readouterr().out
    page = html.read_text(encoding="utf-8")
    assert "<mark>" in page and "ddmin" in page and "worker=1002" in page
    assert (folder / "test_cutwitness_regression.py").is_file()
    path = folder / "witness.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    assert original["example"]["grade"] == "strict"
    assert len(original["reduction"]["kept"]) < len(original["pair"]["a"])
    args = ["shrink", "--witness", str(path), "--filter"]
    assert main([*args, "rtk_log_ref"]) == 1
    assert json.loads(capsys.readouterr().out)["example"] == original["example"]
    assert main([*args, "identity"]) == 0


def test_external_and_html_escape(tmp_path: Path):
    python_file = tmp_path / "custom filter.py"
    python_file.write_text(
        "import sys\nprint('<script>bad()</script>', file=sys.stderr)\nsys.exit(7)\n",
        encoding="utf-8",
    )
    html = tmp_path / "results.html"
    cmd = f'"{Path(sys.executable).as_posix()}" "{python_file.as_posix()}"'
    assert dev("--pair", "d01-f0", "--cmd", cmd, "--report-html", str(html)) == 1
    page = html.read_text(encoding="utf-8")
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "exit 7" in page


def test_external_revision_roundtrip(tmp_path: Path, capsys):
    cmd = f'"{Path(sys.executable).as_posix()}" -V'
    version = sys.version.split()[0]
    args = ["--cmd", cmd, "--filter-version", version]
    assert dev("--pair", "d01-f0", *args, "--export-ci", str(tmp_path)) == 1
    path = tmp_path / "witness.json"
    spec = json.loads(path.read_text(encoding="utf-8"))["filter"]
    assert spec["version"] == version
    text = (tmp_path / "test_cutwitness_regression.py").read_text(encoding="utf-8")
    assert f"FILTER = {spec!r}" in text
    capsys.readouterr()
    assert main(["shrink", "--witness", str(path), *args]) == 1
    assert json.loads(capsys.readouterr().out)["filter"] == spec


def test_canonical_never_blocks(tmp_path: Path, capsys):
    script = tmp_path / "handles.py"
    script.write_text(
        "import hashlib, sys\n"
        "print('[[cw:' + hashlib.sha256(sys.stdin.buffer.read()).hexdigest()[:16] + ']]')\n",
        encoding="utf-8",
    )
    cmd = f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"'
    assert dev("--cmd", cmd, "--pair", "d01-f0") == 0
    assert "strict=0  canonical=1" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args",
    [
        ["--filter", "identity", "--cmd", "other"],
        ["--filter", "identity", "--filter-version", "other"],
        ["--cmd", "other", "--filter-version", " "],
        ["--filter", "identity", "--suite", "real"],
        [],
    ],
)
def test_bad_usage(args):
    with pytest.raises(SystemExit) as err:
        dev(*args)
    assert err.value.code == 2


def test_execution_failure_is_not_a_collision(tmp_path: Path):
    assert dev("--filter", "identity", "--pair", "missing") == 3
    assert dev("--cmd", "cutwitness-nonexistent-binary-42", "--pair", "d01-f0") == 3
    path = tmp_path / "invalid.json"
    path.write_text("{}", encoding="utf-8")
    assert main(["shrink", "--filter", "identity", "--witness", str(path)]) == 3


def test_batch_pytest_collection(tmp_path: Path):
    assert dev("--filter", "error_grep", "--suite", "ci", "--export-ci", str(tmp_path)) == 1
    documents = list(tmp_path.rglob("witness.json"))
    assert len(documents) > 1
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count("::test_distinguishable_outputs") == len(documents)
