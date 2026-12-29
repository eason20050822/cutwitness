"""Template-free deletion on a fixed alignment of the two original logs."""

from difflib import SequenceMatcher
from itertools import zip_longest
from time import perf_counter

from pydantic import Field

from . import __version__
from .exporter import filter_spec
from .filters import Filter
from .models import Record, View
from .witness import Observation, canonical
from .witness.ddmin import Attempt, Reduction

SCHEMA = "cutwitness/byol-v2"
Unit = tuple[str, str]


class Logs(Record):
    question: str = Field(min_length=1)
    a: View
    b: View

    def inputs(self) -> Unit:
        # Decode only here. Path.read_text would silently normalize CRLF.
        return self.a.stdout.decode("utf-8"), self.b.stdout.decode("utf-8")


def align(inputs: Unit) -> list[Unit]:
    """Keep insertion/deletion slots. Trim identical ends before matching repetitive logs."""
    a, b = (s.splitlines(keepends=True) for s in inputs)
    start, n, m = 0, len(a), len(b)
    while start < min(n, m) and a[start] == b[start]:
        start += 1
    while min(n, m) > start and a[n - 1] == b[m - 1]:
        n -= 1
        m -= 1
    units = list(zip(a[:start], b[:start], strict=True))
    matches = SequenceMatcher(None, a[start:n], b[start:m], autojunk=max(n, m) - start > 4000)
    for _, i, j, k, end in matches.get_opcodes():
        units.extend(
            zip_longest(a[start + i : start + j], b[start + k : start + end], fillvalue="")
        )
    units.extend(zip(a[n:], b[m:], strict=True))
    return units


def render(units: list[Unit], kept: list[int]) -> Unit:
    return ("".join(units[i][0] for i in kept), "".join(units[i][1] for i in kept))


def observe_logs(logs: Logs, adapter: Filter, inputs: Unit) -> Observation:
    """Only stdout passes through the filter. Captured stderr and status remain visible."""
    a, b = (adapter.run(text, logs.question) for text in inputs)
    grade = "clear"
    if (
        inputs[0] != inputs[1]
        and logs.a.stderr == logs.b.stderr
        and logs.a.exit_code == logs.b.exit_code
    ):
        if a.visible() == b.visible():
            grade = "strict"
        elif canonical(a) == canonical(b):
            grade = "canonical"
    return Observation(a=a, b=b, grade=grade)


def minimize(logs: Logs, adapter: Filter, original: Observation, units: list[Unit]) -> Reduction:
    """Test chunk complements until no single aligned deletion preserves the same grade."""
    start = perf_counter()
    kept = list(range(len(units)))
    attempts: list[Attempt] = []
    parts = 2
    while len(kept) > 1:
        for i in range(parts):
            then = perf_counter()
            lo, hi = i * len(kept) // parts, (i + 1) * len(kept) // parts
            removed = kept[lo:hi]
            trial = kept[:lo] + kept[hi:]
            raw = render(units, trial)
            reason = "identical"
            if raw[0] != raw[1] and any(units[k][0] != units[k][1] for k in trial):
                candidate = observe_logs(logs, adapter, raw)
                reason = candidate.grade
                if reason == original.grade:
                    kept = trial
            accepted = reason == original.grade
            attempts.append(
                Attempt(
                    removed=removed,
                    remaining=len(kept),
                    accepted=accepted,
                    reason=reason,
                    elapsed_ms=(perf_counter() - then) * 1000,
                )
            )
            if accepted:
                parts = min(len(kept), max(2, parts - 1))
                break
        else:
            if parts == len(kept):
                break
            parts = min(len(kept), 2 * parts)
    final = observe_logs(logs, adapter, render(units, kept))
    if final.grade != original.grade:
        raise ValueError("unstable filter: collision lost on replay")
    return Reduction(
        kept=kept, attempts=attempts, final=final, elapsed_ms=(perf_counter() - start) * 1000
    )


def inspect_logs(logs: Logs, adapter: Filter, shrink: bool, version: str | None = None) -> dict:
    inputs = logs.inputs()
    original = observe_logs(logs, adapter, inputs)
    reduction = None
    example = inputs
    if shrink and original.grade in ("strict", "canonical"):
        units = align(inputs)
        reduction = minimize(logs, adapter, original, units)
        example = render(units, reduction.kept)
    return {
        "schema": SCHEMA,
        "version": __version__,
        "filter": filter_spec(adapter, version),
        "stream_encoding": "base64url",
        "pair": logs.model_dump(mode="json"),
        "observation": original.model_dump(mode="json"),
        "reduction": reduction.model_dump(mode="json") if reduction else None,
        "example": {
            "question": logs.question,
            "input": {"a": example[0], "b": example[1]},
            "expected": {"relation": "distinguishable", "truth": None},
            "grade": original.grade,
        },
    }
