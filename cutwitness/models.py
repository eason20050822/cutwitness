"""The oracle only consumes annotated events. Filters only see text and a question."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Side = Literal["a", "b"]
Grade = Literal["strict", "canonical", "invariant_break", "clear"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Event(Record):
    text: str
    subject: str = ""
    state: str = ""
    relevant: bool = True


class Pair(Record):
    id: str
    template: str
    suite: Literal["logs", "ci", "files", "jsonl", "real"]
    split: Literal["dev", "blind", "real"]
    kind: Literal["flip", "invariant"]
    question: str
    target: str
    positive: str
    rule: Literal["any", "last", "first"]
    a: list[Event] = Field(min_length=1)
    b: list[Event] = Field(min_length=1)
    source: str = ""

    def raw(self, side: Side) -> str:
        return "\n".join(e.text for e in getattr(self, side)) + "\n"

    def truth(self, side: Side) -> bool:
        rows = (e for e in getattr(self, side) if e.relevant and e.subject == self.target)
        values = [e.state == self.positive for e in rows]
        if self.rule == "any":
            return any(values)
        return bool(values and values[0 if self.rule == "first" else -1])

    @model_validator(mode="after")
    def validate_pair(self) -> "Pair":
        if len(self.a) != len(self.b) or self.raw("a") == self.raw("b"):
            raise ValueError("expected two distinct, aligned inputs")
        if (self.truth("a") != self.truth("b")) != (self.kind == "flip"):
            raise ValueError(f"oracle disagrees with declared pair kind: {self.id}")
        return self


class View(Record):
    model_config = ConfigDict(ser_json_bytes="base64", val_json_bytes="base64")
    stdout: bytes
    stderr: bytes = b""
    exit_code: int = 0
    elapsed_ms: float = Field(default=0.0, ge=0)

    def visible(self) -> tuple[bytes, bytes, int]:
        return self.stdout, self.stderr, self.exit_code

    def text(self) -> str:
        return self.stdout.decode("utf-8", "replace")
