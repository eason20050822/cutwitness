"""Read the separately captured output pairs. No network or live process needed."""

import json
from importlib.resources import files

from cutwitness.models import Event, Pair


def _events(rows: list[str], line: int, subject: str, state: str) -> list[Event]:
    # The label belongs only to the annotated row. Removing it removes its evidence.
    return [
        Event(text=text, subject=subject, state=state)
        if index == line
        else Event(text=text, relevant=False)
        for index, text in enumerate(rows, start=1)
    ]


def pairs() -> list[Pair]:
    captures = files(__package__).joinpath("captures.json").read_text(encoding="utf8")
    result = []
    for capture in json.loads(captures):
        name = capture["name"]
        line, target = capture["line"], capture["target"]
        left, right = capture["facts"]
        result.append(
            Pair(
                id=f"real-{name}",
                template=name,
                suite="real",
                split="real",
                kind="flip",
                question=capture["question"],
                target=target,
                positive=capture["positive"],
                rule="any",
                a=_events(capture["a"], line, target, left),
                b=_events(capture["b"], line, target, right),
                source=f"{capture['version']} · {capture['command']}",
            )
        )
    return result
