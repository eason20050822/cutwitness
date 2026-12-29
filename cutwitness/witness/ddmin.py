"""Aligned delta debugging. The deletion domain is indices in the original event table."""

from collections.abc import Sequence
from time import perf_counter

from ..filters import Filter
from ..models import Pair, Record
from . import Observation, observe


class Attempt(Record):
    removed: list[int]
    remaining: int
    accepted: bool
    reason: str
    elapsed_ms: float


class Reduction(Record):
    kept: list[int]
    attempts: list[Attempt]
    elapsed_ms: float
    final: Observation

    @property
    def steps(self) -> list[list[int]]:
        return [a.removed for a in self.attempts if a.accepted]


def select(pair: Pair, indices: Sequence[int]) -> Pair:
    """Reconstruct through validation so the oracle is evaluated on the new rows."""
    return Pair(
        **{
            **pair.__dict__,
            "a": [pair.a[i] for i in indices],
            "b": [pair.b[i] for i in indices],
        }
    )


def minimize(pair: Pair, adapter: Filter, initial: Observation | None = None) -> Reduction:
    start = perf_counter()
    best = initial or observe(pair, adapter)
    grade = best.grade
    if grade not in ("strict", "canonical"):
        raise ValueError("only strict or canonical flip witnesses can be reduced")
    kept = list(range(len(pair.a)))
    attempts: list[Attempt] = []
    n = 2
    while len(kept) >= 2:
        # Partition into n nonempty, balanced chunks. n == len(kept) proves 1-minimality.
        for part in range(n):
            left = part * len(kept) // n
            right = (part + 1) * len(kept) // n
            trial = kept[:left] + kept[right:]
            then = perf_counter()
            removed = kept[left:right]
            verdict = "oracle"
            try:
                candidate = select(pair, trial)
            except ValueError:
                candidate = None
            if candidate is not None and candidate.truth("a") == pair.truth("a"):
                current = observe(candidate, adapter)
                verdict = current.grade
                if verdict == grade:
                    kept, best = trial, current
            attempts.append(
                Attempt(
                    removed=removed,
                    remaining=len(kept),
                    accepted=verdict == grade,
                    reason=verdict,
                    elapsed_ms=(perf_counter() - then) * 1000,
                )
            )
            if verdict == grade:
                n = min(len(kept), max(2, n - 1))
                break
        else:
            if n == len(kept):
                break
            n = min(2 * n, len(kept))
    return Reduction(
        kept=kept, attempts=attempts, elapsed_ms=(perf_counter() - start) * 1000, final=best
    )


def verify(pair: Pair, adapter: Filter, result: Reduction) -> None:
    """Independent exhaustive single-unit deletion check, also usable in CI."""
    current = select(pair, result.kept)
    expected = result.final.grade
    if (
        expected not in ("strict", "canonical")
        or current.truth("a") != pair.truth("a")
        or observe(current, adapter).grade != expected
    ):
        raise ValueError(f"unstable witness {pair.id}")
    for i in range(len(result.kept)):
        try:
            trial = select(pair, result.kept[:i] + result.kept[i + 1 :])
        except ValueError:
            continue
        if trial.truth("a") == pair.truth("a") and observe(trial, adapter).grade == expected:
            raise ValueError(f"witness {pair.id} is not locally minimal")
