"""Integrity checks for the independently captured, sanitized tool output."""

import hashlib
import json
import re
from collections import Counter
from importlib.resources import files

from cutwitness.corpus import real_world


def test_real_world_provenance():
    samples = real_world.pairs()
    assert len({sample.id for sample in samples}) == len(samples) >= 20
    assert Counter(s.template.split("-")[0] for s in samples) == {
        "pytest": 4,
        "git": 4,
        "sqlite": 4,
        "vite": 4,
        "fastapi": 4,
        "nginx": 4,
    }
    assert sum(s.truth("a") for s in samples) == len(samples) // 2
    archive = json.loads(files(real_world).joinpath("captures.json").read_text(encoding="utf8"))
    seen = set()
    for item, sample in zip(archive, samples, strict=True):
        assert sample.source and sample.split == sample.suite == "real"
        assert sample.truth("a") != sample.truth("b")
        changed = [
            n
            for n, (a, b) in enumerate(zip(sample.a, sample.b, strict=True), 1)
            if a.text != b.text
        ]
        assert changed == [item["line"]]
        for side, digest in zip(("a", "b"), item["sha256"], strict=True):
            raw = sample.raw(side)
            assert hashlib.sha256(raw.encode()).hexdigest() == digest
            assert digest not in seen
            seen.add(digest)
            assert not re.search(r"(?i)[A-Z]:[\\/]|/Users/|/home/|@|127\.0\.0\.1|\\AppData\\", raw)
            (evidence,) = [event for event in getattr(sample, side) if event.relevant]
            assert evidence.subject == sample.target and evidence.state in evidence.text
