"""Black-box filters. Only the rendered text and the public question cross this boundary."""

from __future__ import annotations

import math
import os
import shlex
import subprocess
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol

from cutwitness.models import View
from cutwitness.tokens import clip, count

from .fields import field_aware
from .reference import context_mode, reread, rtk_log

__all__ = ["NAMES", "Filter", "FilterError", "SubprocessFilter", "get_filter", "reread"]
NAMES = ("identity", "head_tail", "error_grep", "rtk_log_ref", "context_mode_ref", "field_aware_v1")


class Filter(Protocol):
    @property
    def name(self) -> str: ...

    def run(self, text: str, question: str = "") -> View: ...


class FilterError(RuntimeError):
    """A filter did not run to completion and produced no usable observation."""


class SubprocessFilter:
    name = "subprocess"

    def __init__(self, command: str, timeout: float = 5) -> None:
        if not command.strip() or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Provide a command and a positive, finite timeout.")
        self.command = command
        self.timeout = timeout
        # On Windows pass the original command line to CreateProcess. POSIX shlex
        # would consume the backslashes in unquoted Windows paths.
        self._args = command if os.name == "nt" else shlex.split(command)

    def run(self, text: str, question: str = "") -> View:
        started = perf_counter()
        try:
            result = subprocess.run(
                self._args,
                input=text.encode("utf-8"),
                capture_output=True,
                shell=False,
                timeout=self.timeout,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired as exc:
            raise FilterError(f"Filter timed out after {self.timeout:g}s") from exc
        except OSError as exc:
            raise FilterError(f"Cannot start filter: {exc}") from exc
        return View(
            stdout=result.stdout,
            stderr=result.stderr,
            exit_code=result.returncode,
            elapsed_ms=(perf_counter() - started) * 1000,
        )


def _head_tail(text: str, budget: int) -> str:
    if count(text) <= budget:
        return text
    marker = "\n[...]\n"
    room = budget - count(marker)
    # Concatenation can change the tokenization at both seams.
    while room >= 0:
        head = clip(text, (room + 1) // 2) if room else ""
        tail = clip(text, room // 2, tail=True) if room >= 2 else ""
        candidate = head + marker + tail
        if count(candidate) <= budget:
            return candidate
        room -= 1
    return clip(marker, budget)


@dataclass(frozen=True)
class _Builtin:
    name: str
    budget: int

    def run(self, text: str, question: str = "") -> View:
        started = perf_counter()
        match self.name:
            case "identity":
                output = text
            case "head_tail":
                output = _head_tail(text, self.budget)
            case "error_grep":
                output = "".join(s for s in text.splitlines(keepends=True) if "error" in s.lower())
            case "rtk_log_ref":
                output = rtk_log(text)
            case "context_mode_ref":
                output = context_mode(text, question, self.budget)
            case "field_aware_v1":
                output = field_aware(text, question, self.budget)
            case _:
                raise ValueError(f"Unknown filter: {self.name}")
        return View(stdout=output.encode("utf-8"), elapsed_ms=(perf_counter() - started) * 1000)


def get_filter(name: str, budget: int = 384) -> Filter:
    name = name.replace("-", "_")
    if name not in NAMES:
        raise ValueError(f"Unknown filter {name!r}; choose from {', '.join(NAMES)}")
    if budget < 1:
        raise ValueError("Token budget must be positive.")
    return _Builtin(name, budget)
