"""Schema-free query binding. Only a public question and a single channel enter here."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache

from ...tokens import count

PATH = re.compile(r"(?<![\w/\\])(?:[A-Za-z]:)?(?:[\w@.-]*[/\\])+[\w@.-]*(?:::[\w.\[\]-]+)*")
NODE = re.compile(r"\b(?:[\w./\\-]+::)+[\w.\[\]-]+|\btest_[\w-]+")
WORD = re.compile(r"[A-Za-z0-9]+(?:[_.-][A-Za-z0-9]+)*")
KV = re.compile(r"""(?<![\w.-])([\w.-]+)\s*(?:=|\[)\s*["']?([^\s,"'\]}?]+)""")
NAME = re.compile(
    r"\b(?:file|module|target|job|stage|service|pod|task|node|host|worker|shard|process|"
    r"branch|commit|container|runner|pid|package|request|daemon|user|cluster|device|"
    r"tenant|path|instance|connection from|build of|run for)\s+([\w./-]+)",
    re.I,
)
STOP = set(
    "is in the a an for to of from that with at by any ever during which where did does was has had on this last first final latest recorded marked report return have there status mode name value exit code".split()
)
GROUPS = {
    "error": "error errors exception fatal severe critical panic invalid failure failures failed fail fails failing fault crash crashed abort aborted aborts",
    "success": "success succeeded successful pass passed passes ok okay completed healthy live up accepted accept granted",
    "deny": "denied deny forbidden refused reject rejected blocked unauthorized",
    "warning": "warn warning warnings caution",
    "timeout": "timeout expired expire timed",
    "missing": "missing absent deleted removed lost leak unavailable offline down",
    "negation": "not no never false without cannot inactive disabled",
    "affirm": "yes true enabled active present",
    "skip": "skip skipped ignored",
    "change": "added modified renamed staged changed created",
}
POLARITY = {v: k for k, vs in GROUPS.items() for v in vs.split()}
STATUS = re.compile(r"(?i)(?<![\w.-])(?:[1-5]\d{2}|[A-Z]{1,5}\d{3,6}|[0-7]{6})(?![\w.-])")
NUMBER = re.compile(
    r"(?i)\b(?:exit(?: code)?|rc|status|code|mode|http|result|equal to|return)\W+(-?\d+)\b"
)
LABEL = re.compile(
    r"(?i)\b(?:exit|rc|returncode|status|code|mode|result|decision|state|severity|level|outcome|action|health)\b[^\w\n-]{1,6}([-\w.]+)"
)
IP = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")


@dataclass(frozen=True)
class Query:
    kind: str
    entity: str
    actions: tuple[str, ...]
    order: str
    suffix: str = ""
    key: str = ""


def states(line: str) -> tuple[str, ...]:
    vals = [m[0] for m in WORD.finditer(line) if m[0].lower() in POLARITY]
    vals.extend(m[0] for m in STATUS.finditer(line))
    vals.extend(m[1] for m in NUMBER.finditer(line))
    vals.extend(m[1] for m in LABEL.finditer(line) if m[1].lower() not in STOP)
    return tuple(dict.fromkeys(vals))


@lru_cache(maxsize=2048)
def parse(question: str) -> Query:
    q = question.rstrip(" ?!.")
    order = (
        "first"
        if re.search(r"\b(?:first|earliest)\b", q, re.I)
        else ("last" if re.search(r"\b(?:last|latest|final)\b", q, re.I) else "any")
    )
    choices = []

    def add(rank, kind, value):
        if value.lower() not in STOP and len(value) <= 160 and value.strip("./\\"):
            choices.append((rank, len(value), kind, value))

    for m in re.finditer(r"""[\x60'"]([^\x60'"\n]{1,160})[\x60'"]""", q):
        if not STATUS.fullmatch(m[1]) and m[1].lower() not in POLARITY:
            add(90, "quoted", m[1])
    for m in NODE.finditer(q):
        add(100, "node", m[0])
    for m in PATH.finditer(q):
        if not m[0].lower().startswith("http/"):
            add(95, "path", m[0])
    for m in IP.finditer(q):
        add(92, "ip", m[0])
    for m in KV.finditer(q):
        if not re.fullmatch("status|rc|exit|code|result|level|state|mode", m[1], re.I):
            add(85, "binding", m[2])
    for m in NAME.finditer(q):
        if m[1].lower() not in POLARITY:
            add(78, "named", m[1])
    for m in WORD.finditer(q):
        word = m[0]
        if re.search(r"\.[A-Za-z][\w-]*$", word):
            add(80, "file", word)
        elif any(c.isdigit() for c in word) or "_" in word or "-" in word:
            if STATUS.fullmatch(word) or (word.isdigit() and len(word) < 3):
                continue
            add(70, "identifier", word)
    _, _, kind, entity = max(choices, default=(0, 0, "unknown", ""))
    ending = re.search(r"\b(?:ending|ends with|suffix)\s+[\x60'\"]?([\w.-]+)", q, re.I)
    suffix = ending[1] if ending and kind == "path" and entity.endswith("/") else ""
    actions = tuple(dict.fromkeys(a.lower() for a in states(q) if a.lower() != entity.lower()))
    key = next((m[1] for m in KV.finditer(q) if kind == "binding" and m[2] == entity), "")
    return Query(kind, entity, actions, order, suffix, key)


@lru_cache(maxsize=4096)
def pattern(entity: str):
    return re.compile(r"(?<![\w.-])" + re.escape(entity) + r"(?![\w.-])")


def matches(q: Query, line: str) -> bool:
    if not q.entity:
        return False
    if q.key:
        return any(m[1] == q.key and m[2] == q.entity for m in KV.finditer(line))
    if q.kind in {"path", "node"} and "/" in q.entity:
        return any(
            m[0] == q.entity or (q.suffix and m[0].startswith(q.entity) and m[0].endswith(q.suffix))
            for m in PATH.finditer(line)
        )
    return bool(pattern(q.entity).search(line))


def leaves(obj, path="", depth=0):
    if depth > 8:
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield from leaves(value, f"{path}.{key}".strip("."), depth + 1)
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from leaves(value, f"{path}[{i}]", depth + 1)
    else:
        yield path, str(obj)


@lru_cache(maxsize=32768)
def structure(line: str):
    tags = set()
    for label, rx in (
        ("path", PATH),
        ("node", NODE),
        ("ip", IP),
        ("binding", KV),
        ("status", STATUS),
        ("verdict", LABEL),
    ):
        if rx.search(line):
            tags.add(label)
    if re.search(r"\b[0-9a-f]{7,40}\b", line, re.I):
        tags.add("revision")
    if re.search(r"(?i)\b(?:host|pid|pod|process|branch|container|node)\b", line):
        tags.add("named")
    nested = []
    if line.lstrip().startswith(("{", "[")):
        try:
            nested = list(leaves(json.loads(line)))
            tags.add("json")
        except (ValueError, RecursionError):
            pass
    facts = list(states(line))
    if facts:
        tags.add("state")
    return tuple(sorted(tags)), tuple(facts), tuple(nested)


def affinity(q: Query, line: str):
    facts = {v.lower() for v in structure(line)[1]}
    actions = set(q.actions)
    exact = sum(a in facts for a in actions)
    common = len(
        {POLARITY[a] for a in actions if a in POLARITY}
        & {POLARITY[a] for a in facts if a in POLARITY}
    )
    return exact, common


@lru_cache(maxsize=4096)
def bindings(text: str, q: Query):
    rows = [(i, line) for i, line in enumerate(text.splitlines()) if matches(q, line)]
    if q.order == "first":
        return tuple(rows[:1])
    if q.order == "last":
        return tuple(rows[-1:])
    return tuple(sorted(rows, key=lambda r: (*affinity(q, r[1]), r[0]), reverse=True))


def joint(q: Query, line: str) -> str:
    _, facts, nested = structure(line)
    values = [v for v in facts if v != q.entity]
    for path, value in nested:
        if value == q.entity or len(value) > 40:
            continue
        if value in values or re.search(
            r"(?i)(?:state|status|code|exit|level|result|valid|active|enabled)$", path
        ):
            values.append(f"{path}={value}")
    subject = q.key + "=" + q.entity if q.key else q.entity
    return subject + " | " + " ".join(dict.fromkeys(values)) if values else ""


@lru_cache(maxsize=16384)
def projection(text, question, rule):
    q = parse(question)
    found = bindings(text, q)
    if rule.startswith("literal/"):
        key = rule.split("/", 1)[1]
        found = [(i, s) for i, s in found if any(m[1] == key for m in KV.finditer(s))]
    parts = []
    for i, line in found:
        if rule == "presence":
            fact = q.entity
        elif rule == "joint":
            fact = joint(q, line)
        elif rule == "untyped":
            fact = line.strip() if not joint(q, line) else ""
        elif rule == "polarity":
            facts = [v for v in structure(line)[1] if v.lower() in POLARITY]
            fact = q.entity + " | " + " ".join(facts) if facts else ""
        else:
            fact = line.strip()
        if fact and count(fact) <= 64 and fact not in parts:
            parts.append(fact)
        if len(parts) == 2:
            break
    return tuple(parts)
