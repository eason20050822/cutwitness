"""Run exported tests against the captured defect and a repaired filter."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from cutwitness.corpus.synthetic import pairs
from cutwitness.exporter import bundle, pytest_source, write
from cutwitness.filters import SubprocessFilter, get_filter
from cutwitness.models import Pair, View
from cutwitness.witness import Observation, observe
from cutwitness.witness.ddmin import Reduction, minimize


def test_shrunk_witness_roundtrip_and_independent_test(tmp_path: Path):
    pair = pairs("dev")[0]
    adapter = get_filter("rtk_log_ref")
    observation = observe(pair, adapter)
    reduced = minimize(pair, adapter, observation)
    folder = tmp_path / "case"
    write(bundle(pair, adapter, observation, reduced), folder)
    record = json.loads((folder / "witness.json").read_text(encoding="utf-8"))
    assert Pair.model_validate(record["pair"]) == pair
    assert Observation.model_validate(record["observation"]) == observation
    assert Reduction.model_validate(record["reduction"]) == reduced
    assert record["example"]["expected"] == {"a": False, "b": True}
    assert len(record["example"]["input"]["a"].splitlines()) == len(reduced.kept)
    test = folder / "test_cutwitness_regression.py"
    assert "attempts" not in test.read_text(encoding="utf-8")
    (folder / "witness.json").unlink()
    # Discover it as plain pytest, with no JSON or exporter helpers alongside it.
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(test)], capture_output=True, timeout=30
    )
    assert result.returncode == 1 and b"1 failed" in result.stdout, result
    test.write_text(
        test.read_text(encoding="utf-8").replace("rtk_log_ref", "field_aware_v1"), encoding="utf-8"
    )
    runpy.run_path(str(test))["test_distinguishable_outputs"]()


def test_external_test_byte_fidelity_and_independent_fix(tmp_path: Path):
    script = tmp_path / "filter program.py"
    script.write_text(
        "import sys\nsys.stdout.buffer.write(b'\\xff')\nsys.stderr.buffer.write(b'\\x80')\n"
        "sys.exit(3)\n",
        encoding="utf-8",
    )
    pair = pairs("dev")[0]
    adapter = SubprocessFilter(f'"{sys.executable}" "{script}"', timeout=7)
    observed = observe(pair, adapter)
    data = bundle(pair, adapter, observed)
    assert Observation.model_validate(json.loads(json.dumps(data))["observation"]) == observed
    assert observed.a.visible() == (b"\xff", b"\x80", 3)
    assert data["filter"]["timeout"] == 7
    write(data, tmp_path)
    regression = runpy.run_path(str(tmp_path / "test_cutwitness_regression.py"))
    with pytest.raises(AssertionError):
        regression["test_distinguishable_outputs"]()
    script.write_text(
        "import sys\nsys.stderr.buffer.write(sys.stdin.buffer.read())\n", encoding="utf-8"
    )
    regression["test_distinguishable_outputs"]()


def test_exported_canonical_witness_still_checks_handle_equivalence(tmp_path: Path):
    pair = pairs("dev")[0]
    a = View(stdout=b"[[cw:aaaaaaaaaaaaaaaa]]")
    b = View(stdout=b"[[cw:bbbbbbbbbbbbbbbb]]")
    example = Observation(a=a, b=b, grade="canonical")
    data = bundle(pair, get_filter("context_mode_ref"), example)
    write(data, tmp_path)
    result = runpy.run_path(str(tmp_path / "test_cutwitness_regression.py"))
    assert result["normalize"](a.visible()) == result["normalize"](b.visible())


def test_invariant_cannot_be_exported_as_separation_test():
    pair = next(p for p in pairs("dev") if p.kind == "invariant")
    adapter = get_filter("identity")
    with pytest.raises(ValueError, match="opposite"):
        pytest_source(bundle(pair, adapter, observe(pair, adapter)))
