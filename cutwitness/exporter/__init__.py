"""Portable witness files. The JSON is inert; only the reviewed test invokes a command."""

import json
from pathlib import Path

from .. import __version__
from ..filters import Filter, SubprocessFilter
from ..models import Pair
from ..witness import Observation
from ..witness.ddmin import Reduction, select


def filter_spec(adapter: Filter, command_version: str | None) -> dict:
    from ..synthesis import Patched
    from ..synthesis.generic import Generic

    if isinstance(adapter, Generic):
        return dict(name=adapter.name, program=adapter.program.model_dump(mode="json"))

    if isinstance(adapter, Patched):
        return dict(
            name=adapter.name,
            base=filter_spec(adapter.base, command_version),
            patch=adapter.patch.model_dump(mode="json"),
        )
    if isinstance(adapter, SubprocessFilter):
        # Never execute arbitrary --version commands while collecting evidence.
        return dict(
            name=adapter.name,
            command=adapter.command,
            timeout=adapter.timeout,
            version=command_version,
        )
    return dict(name=adapter.name, budget=getattr(adapter, "budget", 384), version=__version__)


def bundle(
    pair: Pair,
    adapter: Filter,
    obs: Observation,
    reduction: Reduction | None = None,
    *,
    command_version: str | None = None,
) -> dict:
    """Preserve original evidence, with a compact example for the regression test."""
    target = select(pair, reduction.kept) if reduction else pair
    visible = reduction.final if reduction else obs
    if target.truth("a") != pair.truth("a") or visible.grade != obs.grade:
        raise ValueError("reduction changed the witness")
    return {
        "schema": "cutwitness/v1",
        "version": __version__,
        "filter": filter_spec(adapter, command_version),
        "stream_encoding": "base64url",
        "pair": pair.model_dump(mode="json"),
        "observation": obs.model_dump(mode="json"),
        "reduction": reduction.model_dump(mode="json") if reduction else None,
        "example": {
            "question": target.question,
            "input": {"a": target.raw("a"), "b": target.raw("b")},
            "expected": {"a": target.truth("a"), "b": target.truth("b")},
            "grade": visible.grade,
        },
    }


_COMMAND = """# Review the command and run from the same working directory as the audit.
import os
import shlex
import subprocess


def view(text):
    command = FILTER["command"]
    args = command if os.name == "nt" else shlex.split(command)
    proc = subprocess.run(args, input=text.encode(), capture_output=True,
                          timeout=FILTER["timeout"], shell=False)
    return proc.stdout, proc.stderr, proc.returncode
"""

_BUILTIN = """from cutwitness.filters import get_filter


def view(text):
    adapter = get_filter(FILTER["name"], FILTER["budget"])
    return adapter.run(text, QUESTION).visible()
"""

_CANONICAL = r"""

def normalize(view):
    import re
    symbols = {}

    def rename(match):
        return symbols.setdefault(match[0], f"\x00h{len(symbols)}\x00".encode())

    def channel(raw):
        return re.sub(rb"\[\[cw:[a-f0-9]{16}\]\]", rename, raw.replace(b"\x00", b"\x00z"))

    return channel(view[0]), channel(view[1]), view[2]
"""


def pytest_source(data: dict) -> str:
    """Produce an executable red-to-green test, never a snapshot of broken behavior."""
    example, spec = data["example"], data["filter"]
    if data["schema"] == "cutwitness/byol-v2":
        if example["grade"] not in ("strict", "canonical"):
            raise ValueError("a BYOL test requires a collision")
    elif example["expected"]["a"] == example["expected"]["b"]:
        raise ValueError("a separation test requires opposite ground truth")
    visible = (data["reduction"] or {}).get("final", data["observation"])
    capture = {
        side: (visible[side]["stdout"], visible[side]["stderr"], visible[side]["exit_code"])
        for side in ("a", "b")
    }
    runner = _COMMAND if spec["name"] == "subprocess" else _BUILTIN
    if "program" in spec:
        runner = """from cutwitness.synthesis.generic import Generic, Program


def view(text):
    return Generic(Program.model_validate(FILTER["program"])).run(text, QUESTION).visible()
"""
    if "patch" in spec:
        runner = """# Review the command before use.
from cutwitness.filters import get_filter, SubprocessFilter
from cutwitness.synthesis import Patched, PreservationPatch


def view(text):
    b = FILTER["base"]
    adapter = (SubprocessFilter(b["command"], b["timeout"])
               if b["name"] == "subprocess" else get_filter(b["name"], b["budget"]))
    return Patched(adapter, PreservationPatch.model_validate(FILTER["patch"])).run(text, QUESTION).visible()
"""
    assertion = "left != right"
    if example["grade"] == "canonical":
        runner += _CANONICAL
        assertion = "normalize(left) != normalize(right)"
    return f'''"""CutWitness regression. Captured streams use base64url (stdout, stderr, status)."""
{runner}

FILTER = {spec!r}
QUESTION = {example["question"]!r}
INPUT_A = {example["input"]["a"]!r}
INPUT_B = {example["input"]["b"]!r}
EXPECTED = {example["expected"]!r}
CAPTURE = {capture!r}


def test_distinguishable_outputs():
    left, right = view(INPUT_A), view(INPUT_B)
    assert {assertion}, (QUESTION, EXPECTED, CAPTURE)
'''


def write(data: dict, folder: Path) -> None:
    """Write an isolated regression case. No import, execution or model access."""
    test = pytest_source(data)
    document = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "witness.json").write_text(document + "\n", encoding="utf-8", newline="\n")
    (folder / "test_cutwitness_regression.py").write_text(test, encoding="utf-8", newline="\n")
