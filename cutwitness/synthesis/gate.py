"""Read at most two unshown lines. Decisions use one log and its public question only."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from ..filters import get_filter
from ..filters.reference import _ERRORS, _normalize, scores
from ..tokens import count
from .features import OUTCOMES, anchors, fields, mentioned

ARMS = ("head_tail", "rtk_log_ref", "context_mode_ref")
MAX_READ = 96
HIGH, LOW = " [H]", " [L]"


@dataclass(frozen=True)
class Fold:
    line: int
    members: tuple[int, ...]
    shown: tuple[int, ...] = ()


@dataclass(frozen=True)
class Decision:
    view: str
    groups: list[dict]
    indices: list[int]
    extra: str
    marker_tokens: int


def _rtk(lines):
    """Mirror the frozen grouping and cap, without inferring membership from display strings."""
    groups = {"error": defaultdict(list), "warn": defaultdict(list)}
    info, other, examples = [], [], []
    shown = []
    for i, line in enumerate(lines):
        low = line.lower()
        if any(s in low for s in _ERRORS):
            groups["error"][_normalize(line)].append(i)
        elif "warn" in low or "notice" in low:
            groups["warn"][_normalize(line)].append(i)
        elif "info" in low:
            info.append(i)
        elif line.strip():
            other.append(i)
            if len(examples) < 3 and line not in examples:
                examples.append(line[:100])
                if len(line) <= 100:
                    shown.append(i)
    pos = 0
    for level, cap in (("error", 10), ("warn", 5)):
        buckets = sorted(groups[level].values(), key=len, reverse=True)
        if not buckets:
            continue
        pos += 1
        for ids in buckets[:cap]:
            if len(ids) > 1 or len(lines[ids[0]]) > 100:
                yield Fold(pos, tuple(ids), (ids[0],) if len(lines[ids[0]]) <= 100 else ())
            pos += 1
        if len(buckets) > cap:
            yield Fold(pos, tuple(sorted(i for b in buckets[cap:] for i in b)))
            pos += 1
    if info:
        yield Fold(pos, tuple(info))
        pos += 1
    if len(other) > len(shown):
        yield Fold(pos, tuple(other), tuple(shown))


def _context(lines, view, question, budget):
    # Recreate the same ranked 4-line packing, including the non-additive BPE seam check.
    chunks = ["\n".join(lines[i : i + 4]) for i in range(0, len(lines), 4)]
    rank = scores(chunks, question)
    prefix = view.split("\n", 1)[0] + "\n"
    room = budget - 24
    keep = []
    for i in sorted(range(len(chunks)), key=lambda i: (rank[i], i), reverse=True):
        price = count(chunks[i]) + bool(keep)
        if price <= room:
            keep.append(i)
            room -= price
    while keep:
        packed = prefix + "\n".join(chunks[i] for i in sorted(keep))
        if count(packed) <= budget - 24 + count(prefix):
            if view != packed:
                raise ValueError("context fold mismatch")
            break
        keep.pop()
    # If even the best chunk was clipped, exclude every already visible complete line.
    chosen = set(keep)
    visible = set(view.splitlines()[1:])
    omitted = tuple(
        i
        for i, line in enumerate(lines)
        if i // 4 not in chosen and (chosen or line not in visible)
    )
    if omitted:
        yield Fold(0, omitted)


def _folds(arm, text, view, question, lines, budget):
    if view == text:
        return
    if arm == "rtk_log_ref":
        yield from _rtk(lines)
    elif arm == "context_mode_ref":
        yield from _context(lines, view, question, budget)
    else:
        # Use offsets, not line membership. The source may itself contain "[...]".
        for m in re.finditer(r"\n\[\.\.\.\]\n", view):
            head, tail = view[: m.start()], view[m.end() :]
            if text.startswith(head) and text.endswith(tail):
                lo, hi = len(head), len(text) - len(tail)
                offset, ids = 0, []
                for i, line in enumerate(text.splitlines(keepends=True)):
                    if offset < hi and offset + len(line.rstrip("\r\n")) > lo:
                        ids.append(i)
                    offset += len(line)
                if ids:
                    yield Fold(head.count("\n") + 1, tuple(ids))
                return
        raise ValueError("cannot locate head-tail omission")


def _signals(fold, lines, question):
    """Admit a minority only when an actual subject or an explicit field matches the query."""
    docs = {i: fields(lines[i]) for i in fold.members}
    histogram = defaultdict(Counter)
    for row in docs.values():
        for key in sorted({k for k, _ in row}):
            histogram[key][tuple(v for k, v in row if k == key)] += 1
    variable = sorted(k for k, h in histogram.items() if len(h) > 1)
    ranked = []
    if variable:
        revealed = {lines[i] for i in fold.shown}
        constraints = [(k, v) for k, v in fields(question.rstrip("?.!")) if k not in OUTCOMES]
        for i, row in docs.items():
            if lines[i] in revealed or not lines[i].strip():
                continue
            if any(any(k == rk for k, _ in row) and (rk, rv) not in row for rk, rv in constraints):
                continue
            subject = anchors(row, question)
            keys = {k for k, _ in row}
            available = {
                k
                for k in keys.intersection(variable)
                if k in OUTCOMES
                or any(k == ak for ak, _ in subject)
                or mentioned(k.removesuffix("[]").lstrip("@"), question)
            }
            if not available:
                continue
            # When a question supplies a target, never promote a match on status alone.
            if not subject and (
                constraints
                or not any(
                    mentioned(k.removesuffix("[]").lstrip("@"), question)
                    or (
                        k in OUTCOMES
                        and any(mentioned(v, question) for field, v in row if field == k)
                    )
                    for k in sorted(available)
                )
            ):
                continue
            rare = min(histogram[k][tuple(v for field, v in row if field == k)] for k in available)
            outcome = sum(k in OUTCOMES and mentioned(v, question) for k, v in row)
            first = bool(re.search(r"\b(first|earliest)\b", question, re.I))
            last = bool(re.search(r"\b(last|latest|final)\b", question, re.I))
            order = -i if first else i if last else 0
            ranked.append((len(subject), order, outcome, -rare, i))
    return variable, ranked


def gate(text: str, question: str, arm: str = "rtk_log_ref", budget: int = 384) -> Decision:
    if arm not in ARMS or budget < 64:
        raise ValueError("select a supported gate base and at least 64 tokens")
    view = get_filter(arm, budget).run(text, question).text()
    lines = text.splitlines()
    output = view.split("\n")
    groups, ranked = [], []
    for fold in _folds(arm, text, view, question, lines, budget):
        keys, candidates = _signals(fold, lines, question)
        mark = HIGH if keys else LOW
        groups.append(
            dict(
                line=fold.line,
                members=list(fold.members),
                shown=list(fold.shown),
                variable=keys,
                eligible=sorted(r[-1] for r in candidates),
                mark=mark,
            )
        )
        output[fold.line] += mark
        ranked.extend(candidates)
    indices = []
    extra = ""
    ordered = re.search(r"\b(first|earliest|last|latest|final)\b", question, re.I)
    seen = {s for s in view.splitlines()} if not ordered else set()
    for *_, i in sorted(ranked, reverse=True):
        if lines[i] in seen:
            continue
        if lines[i] in (lines[j] for j in indices):
            continue
        trial = sorted([*indices, i])
        block = "\n".join(lines[j] for j in trial)
        if count(block) <= MAX_READ:
            indices, extra = trial, block
        if len(indices) == 2:
            break
    marked = "\n".join(output)
    return Decision(marked, groups, indices, extra, count(marked) - count(view))
