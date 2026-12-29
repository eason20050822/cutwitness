"""Experiment provenance independent of absolute paths, checkout CRLF and detached HEADs."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TAG = "v1-filter-freeze"


def files() -> dict[str, str]:
    paths = [ROOT / name for name in ("models.py", "tokens.py", "qwen-tokenizer.json.gz")]
    for sub in ("corpus", "filters", "eval", "witness"):
        paths.extend(p for p in (ROOT / sub).rglob("*") if p.suffix in {".py", ".json"})
    paths.extend([ROOT / "cpu.py", ROOT / "freeze.py"])
    return {
        p.relative_to(ROOT).as_posix(): hashlib.sha256(
            p.read_bytes() if p.suffix == ".gz" else p.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        for p in sorted(paths)
    }


def provenance() -> str:
    expected = json.loads((ROOT / "freeze.json").read_text(encoding="utf-8"))
    actual = files()
    if expected != actual:
        changed = sorted(
            p for p in expected.keys() | actual.keys() if expected.get(p) != actual.get(p)
        )
        raise ValueError(f"frozen benchmark sources changed: {changed}")
    return hashlib.sha256(json.dumps(actual, sort_keys=True).encode()).hexdigest()
