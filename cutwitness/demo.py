"""Rebuild the static viewer from measured traces, never from mock data."""

import base64
import gzip
import json
from pathlib import Path

from . import cpu
from .corpus.synthetic import pairs
from .eval.run import check_archive
from .exporter import bundle, pytest_source
from .filters import get_filter
from .models import Pair
from .study.run import TARGETS
from .study.run import check_archive as check_study
from .tokens import count
from .v3_viewer import viewer
from .v4_viewer import viewer as v4_viewer
from .witness import Observation, observe
from .witness.ddmin import Reduction, select


def frame(obs: Observation, kept: list[int], removed: list[int], elapsed_ms: float) -> dict:
    return {
        "kept": kept,
        "removed": removed,
        "ms": elapsed_ms,
        "visible": [obs.a.text(), obs.b.text()],
        "bytes": [len(obs.a.stdout), len(obs.b.stdout)],
        "tokens": [count(obs.a.text()), count(obs.b.text())],
    }


def sample(pair: Pair, entry: dict) -> dict:
    runs = {}
    for name, result in entry["runs"].items():
        filt = get_filter(name)
        observed = Observation.model_validate(result["observation"])
        if pair.id != entry["id"] or observed.grade != result["grade"]:
            raise ValueError("mismatched CPU data")
        kept = list(range(len(pair.a)))
        frames = [frame(observed, kept, [], 0)]
        reduction = None
        if "reduction" in result:
            reduction = Reduction.model_validate(result["reduction"])
            elapsed = 0.0
            for attempt in reduction.attempts:
                elapsed += attempt.elapsed_ms
                if attempt.accepted:
                    kept = [i for i in kept if i not in attempt.removed]
                    trial = observe(select(pair, kept), filt)
                    if trial.grade != observed.grade or len(kept) != attempt.remaining:
                        raise ValueError(f"invalid reduction frame for {pair.id}")
                    frames.append(frame(trial, kept, attempt.removed, elapsed))
            if kept != reduction.kept:
                raise ValueError("bad final frame")
        evidence = bundle(pair, filt, observed, reduction)
        runs[name] = {
            "grade": observed.grade,
            "saved": result["saved"],
            "frames": frames,
            "attempts": len(reduction.attempts) if reduction else 0,
            "elapsed_ms": reduction.elapsed_ms if reduction else 0.0,
            "witness": evidence,
            "pytest": pytest_source(evidence) if pair.kind == "flip" else "",
        }
    return {
        "id": pair.id,
        "template": pair.template,
        "suite": pair.suite,
        "split": pair.split,
        "question": pair.question,
        "kind": pair.kind,
        "source": pair.source,
        "truth": [pair.truth("a"), pair.truth("b")],
        "tokens": entry["tokens"],
        "input": [[e.text for e in side] for side in (pair.a, pair.b)],
        "runs": runs,
    }


def run(check: bool = False) -> None:
    bench = Path("benchmarks")
    raw = cpu.load(bench)
    dev = pairs()[0]
    recorded = json.loads((bench / "example.json").read_text(encoding="utf-8"))
    if cpu.fingerprint(recorded) != cpu.fingerprint(cpu.audit_case(dev, True)):
        raise ValueError("stale example trace")
    examples = [sample(dev, recorded)]
    examples.extend(
        sample(pair, case) for pair, case in zip(cpu.dataset(), raw["cases"], strict=True)
    )
    llm = json.loads((bench / "real_llm_results.json").read_text(encoding="utf-8"))
    check_archive(llm)
    studies = {}
    for key, name in TARGETS.items():
        archive = json.loads((bench / name).read_text(encoding="utf-8"))
        check_study(archive, key)
        studies[key] = archive
    v3 = viewer(bench)
    data = {
        "samples": examples,
        "matrix": raw["summary"],
        "llm": llm,
        "v2": studies,
        "v3": v3,
        "v4": v4_viewer(bench, v3["llm"]),
        "tag": raw["tag"],
        "freeze": raw["freeze"],
    }
    payload = json.dumps(
        data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()
    output = Path("frontend/src/evidence.b64")
    if check:
        restored = gzip.decompress(base64.b64decode(output.read_text(encoding="ascii")))
        if payload != restored:
            raise ValueError("viewer data differs from raw evidence")
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(
            base64.b64encode(gzip.compress(payload, compresslevel=7, mtime=0)) + b"\n"
        )
    print(
        f"viewer: {len(examples)} cases, {len(llm['rows'])} first replies, {output.stat().st_size} bytes"
    )
