"""Compare the whole observation, never the elapsed time or a display string."""

import re
from difflib import SequenceMatcher

from ..models import Grade, Pair, Record, View

# Deliberately narrow. A worker ID, a path and a request ID are evidence.
_HANDLE = re.compile(rb"\[\[cw:[a-f0-9]{16}\]\]")


def canonical(v: View) -> tuple[bytes, bytes, int]:
    symbols: dict[bytes, bytes] = {}

    def rename(m: re.Match[bytes]) -> bytes:
        return symbols.setdefault(m[0], f"\x00h{len(symbols)}\x00".encode())

    def channel(raw: bytes) -> bytes:
        return _HANDLE.sub(rename, raw.replace(b"\x00", b"\x00z"))

    return channel(v.stdout), channel(v.stderr), v.exit_code


def classify(pair: Pair, a: View, b: View, decisions: tuple[bool, bool] | None = None) -> Grade:
    if pair.truth("a") != pair.truth("b"):
        if a.visible() == b.visible():
            return "strict"
        return "canonical" if canonical(a) == canonical(b) else "clear"
    if decisions is not None and decisions[0] != decisions[1]:
        return "invariant_break"
    x, y = canonical(a), canonical(b)
    if x == y:
        return "clear"
    # A diagnostic heuristic only. Do not call textual drift an observed model error.
    if x[2] != y[2] or any(
        left != right
        and SequenceMatcher(None, left.split(), right.split(), autojunk=False).ratio() < 0.5
        for left, right in zip(x[:2], y[:2])
    ):
        return "invariant_break"
    return "clear"


class Observation(Record):
    a: View
    b: View
    grade: Grade


def observe(pair: Pair, adapter) -> Observation:
    a = adapter.run(pair.raw("a"), pair.question)
    b = adapter.run(pair.raw("b"), pair.question)
    return Observation(a=a, b=b, grade=classify(pair, a, b))
