"""Complete synthetic holdout and captured-tool audit, with a separate ranking per split."""

from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from .corpus import real_world, synthetic
from .filters import NAMES, get_filter
from .freeze import TAG, provenance
from .models import Pair
from .tokens import count
from .witness import observe
from .witness.ddmin import minimize, verify


def dataset() -> list[Pair]:
    blind = synthetic.pairs("blind")
    real = real_world.pairs()
    manifest = Counter((p.template, p.kind) for p in blind)
    templates = {p.template for p in blind}
    if len(templates) != 20 or any(
        manifest[t, "flip"] != 6 or manifest[t, "invariant"] != 2 for t in templates
    ):
        raise ValueError("incomplete blind split")
    if len(real) < 20 or len({p.id for p in blind + real}) != len(blind + real):
        raise ValueError("missing captures or duplicate IDs")
    return blind + real


def audit_case(pair: Pair, verify_minima: bool = False) -> dict:
    raw = [pair.raw("a"), pair.raw("b")]
    inputs = [count(s) for s in raw]
    runs = {}
    for name in NAMES:
        adapter = get_filter(name)
        seen = observe(pair, adapter)
        saved = 1 - (count(seen.a.text()) + count(seen.b.text())) / max(1, sum(inputs))
        result = {
            "grade": seen.grade,
            "saved": saved,
            "observation": seen.model_dump(mode="json"),
        }
        if seen.grade in ("strict", "canonical"):
            reduction = minimize(pair, adapter, seen)
            if verify_minima:
                verify(pair, adapter, reduction)
            result["reduction"] = reduction.model_dump(mode="json")
        runs[name] = result
    return {
        "id": pair.id,
        "split": pair.split,
        "kind": pair.kind,
        "lines": len(pair.a),
        "tokens": inputs,
        "runs": runs,
        "pair_sha256": hashlib.sha256(pair.model_dump_json().encode()).hexdigest(),
    }


def summary(cases: list[dict]) -> dict:
    matrix = {}
    for split in ("blind", "real"):
        group = [c for c in cases if c["split"] == split]
        matrix[split] = {}
        for name in NAMES:
            runs = [c["runs"][name] for c in group]
            grades = Counter(r["grade"] for r in runs)
            factors = [
                c["lines"] / len(r["reduction"]["kept"])
                for c, r in zip(group, runs)
                if "reduction" in r
            ]
            matrix[split][name] = {
                "pairs": len(group),
                "flips": sum(c["kind"] == "flip" for c in group),
                "strict": grades["strict"],
                "canonical": grades["canonical"],
                "drift": grades["invariant_break"],
                "saved": mean(r["saved"] for r in runs),
                "shrink": mean(factors) if factors else None,
            }
    return matrix


def stable(obj):
    if isinstance(obj, dict):
        return {k: stable(v) for k, v in obj.items() if k != "elapsed_ms"}
    if isinstance(obj, list):
        return [stable(v) for v in obj]
    return obj


def fingerprint(data: dict) -> str:
    payload = json.dumps(stable(data), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(payload).hexdigest()


def load(output: Path) -> dict:
    data = json.loads((output / "cpu.json").read_text(encoding="utf-8"))
    if data["freeze"] != provenance() or data["summary"] != summary(data["cases"]):
        raise ValueError("stale CPU evidence")
    return data


def run(output: Path, check: bool, verify_minima: bool = False) -> None:
    started = time.perf_counter()
    digest = provenance()
    pairs = dataset()
    workers = max(1, min(6, (os.cpu_count() or 2) - 1))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        cases = list(pool.map(audit_case, pairs, [verify_minima] * len(pairs), chunksize=2))
    data = {
        "tag": TAG,
        "freeze": digest,
        "summary": summary(cases),
        "cases": cases,
        "elapsed_ms": (time.perf_counter() - started) * 1000,
    }
    if check:
        if fingerprint(load(output)) != fingerprint(data):
            raise ValueError("CPU evidence differs, including the reduction path")
    else:
        output.mkdir(parents=True, exist_ok=True)
        (output / "cpu.json").write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )
    print(f"CPU {len(pairs)} pairs, {len(NAMES)} filters, {data['elapsed_ms'] / 1000:.2f}s")
    for split, group in data["summary"].items():
        for name, r in group.items():
            print(
                f"{split:6} {name:18} strict {r['strict']:3}/{r['flips']}   "
                f"canonical {r['canonical']:3}   saved {r['saved']:6.1%}"
            )
