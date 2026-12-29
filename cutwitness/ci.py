"""JUnit XML and GitHub workflow commands without dumping private log lines."""

import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

from .witness import Observation

_INVALID = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


@dataclass(frozen=True)
class Case:
    label: str
    observation: Observation
    remaining: int | None = None


def clean(s: str) -> str:
    return _INVALID.sub("\ufffd", s)


def annotation(text: str) -> str:
    safe = clean(text).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return "::error title=CutWitness Strict Collision::" + safe


def publish(
    name: str, cases: list[Case], path: Path | None, annotations: bool, error: str | None = None
) -> None:
    suite = ET.Element(
        "testsuite",
        name=clean("cutwitness." + name),
        tests=str(len(cases) + int(error is not None)),
        failures=str(sum(c.observation.grade == "strict" for c in cases)),
        errors=str(int(error is not None)),
        skipped="0",
    )
    elapsed = 0.0
    for case in cases:
        obs = case.observation
        seconds = (obs.a.elapsed_ms + obs.b.elapsed_ms) / 1000
        elapsed += seconds
        node = ET.SubElement(
            suite, "testcase", classname=clean(name), name=clean(case.label), time=f"{seconds:.6f}"
        )
        detail = f"{name} / {case.label}: {obs.grade}"
        if case.remaining is not None:
            detail += f" ({case.remaining} aligned units)"
        if obs.grade == "strict":
            ET.SubElement(
                node, "failure", type="StrictCollision", message="Byte-identical observations"
            ).text = clean(detail)
            if annotations:
                print(annotation(detail))
        else:
            ET.SubElement(node, "system-out").text = clean(detail)
    if error is not None:
        node = ET.SubElement(suite, "testcase", classname=clean(name), name="execution")
        ET.SubElement(node, "error", type="ExecutionError", message=clean(error))
    suite.set("time", f"{elapsed:.6f}")
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(suite)
        ET.ElementTree(suite).write(path, encoding="utf-8", xml_declaration=True)
