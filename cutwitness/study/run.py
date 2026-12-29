"""Live Study v2 acquisition and independent, network-free archive replay."""

import hashlib
import json
import math
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from ..eval import protocol as v1
from ..eval.server import MODEL, SAMPLING, WEIGHTS_SHA256, connect
from ..eval.stats import RESAMPLES
from ..freeze import provenance
from ..tokens import TOKENIZER_SHA256, tokenizer
from .protocol import SEED, derive, follow, initial, schedule
from .stats import real_summary, recovery_summary

TAG = "v2-study-freeze"
TARGETS = {"real": "v2_real_captures_llm.json", "recovery": "v2_recovery_llm.json"}
V1 = {
    "cpu": "af17f9c7054e9aa2621199a53a166721060ac2c9e0f878094c1fdf4b21b410f4",
    "dev_pilot": "9e9a4f716d4fc8603c48a113edbdbfc40d0149d3c1130baef385f51789d83b5b",
    "example": "45c842b42da1d92bd2bf8808014c4e84bd8e3a9b42179af0aec04f60d2f7a03f",
    "real_llm_results": "41b365360bd1ed31f7dcbf9105f6720f948a1f957c605b9eb9638613cf60446b",
}


def utc():
    return datetime.now(timezone.utc).isoformat()


def metadata(study):
    for name, expected in V1.items():
        if hashlib.sha256(Path(f"benchmarks/{name}.json").read_bytes()).hexdigest() != expected:
            raise ValueError(f"modified v1 archive: {name}")
    sources = [*Path(__file__).parent.glob("*.py"), Path("docs/PROTOCOL_V2.md")]
    digests = {
        p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() for p in sources
    }
    return dict(
        study=study,
        tag=TAG,
        sources=digests,
        v1=V1,
        freeze=provenance(),
        tokenizer_sha256=TOKENIZER_SHA256,
        seed=SEED,
        resamples=RESAMPLES,
    )


def sampling(study):
    return {**SAMPLING, "max_tokens": 96 if study == "real" else 24}


def query(session, messages, start):
    payload = dict(model=MODEL, messages=messages, **session.info["sampling"])
    response = session._client.post("/v1/chat/completions", json=payload)
    response.raise_for_status()
    return dict(
        messages=messages,
        response=response.json(),
        elapsed_ms=round((perf_counter() - start) * 1000, 3),
    )


def measure(study, session, job, index):
    turns = [query(session, initial(study, job), perf_counter())]
    start = perf_counter()
    _, _, messages = follow(study, job, v1.content(turns[0]))
    if messages:
        turns.append(query(session, messages, start))
    return derive(study, job, turns, index)


def summary(study, rows):
    return (real_summary if study == "real" else recovery_summary)(rows)


def check_archive(data, study):
    if data["metadata"] != metadata(study):
        raise ValueError("source or protocol mismatch")
    info = data["server"]
    if (
        info["model"] != MODEL
        or info["sampling"] != sampling(study)
        or info["sha256"] != WEIGHTS_SHA256
        or not info["owned"]
        or not info["stopped"]
        or info["exit_code"] != 0
        or info["startup_ms"] <= 0
    ):
        raise ValueError("server attestation mismatch")
    jobs = schedule(study)
    seen = set()
    for i, (job, row) in enumerate(zip(jobs, data["rows"], strict=True)):
        turns = row["turns"]
        if not turns or row != derive(study, job, turns, i):
            raise ValueError(f"ledger mismatch at {i}")
        for turn in turns:
            raw = turn["response"]
            if (
                not math.isfinite(turn["elapsed_ms"])
                or turn["elapsed_ms"] <= 0
                or raw["model"] != MODEL
                or raw["id"] in seen
                or not 0 < raw["usage"]["completion_tokens"] <= sampling(study)["max_tokens"]
            ):
                raise ValueError(f"invalid or duplicate response at {i}")
            seen.add(raw["id"])
    if data["summary"] != summary(study, data["rows"]):
        raise ValueError("summary mismatch")


def verify_tag():
    paths = ["cutwitness/study", "docs/PROTOCOL_V2.md"]
    proc = subprocess.run(["git", "diff", "--exit-code", "--quiet", TAG, "--", *paths])
    if proc.returncode:
        raise ValueError(f"checkout differs from {TAG}")
    source = Path(__file__).parent
    for p in source.glob("*.py"):
        if p.read_bytes().replace(b"\r\n", b"\n") != subprocess.check_output(
            ["git", "show", f"{TAG}:cutwitness/study/{p.name}"]
        ):
            raise ValueError(f"unfrozen source: {p.name}")


def acquire(study, target, weights, server, device):
    verify_tag()
    if os.environ.get("CUTWITNESS_BASE_URL"):
        raise ValueError("v2 requires an owned local llama-server")
    if target.exists():
        raise FileExistsError(f"{target} exists. Use --check or a fresh --output.")
    target.parent.mkdir(parents=True, exist_ok=True)
    jobs = schedule(study)
    data = dict(metadata=metadata(study), started=utc(), rows=[])
    part = target.with_suffix(".jsonl.part")
    with (
        part.open("x", encoding="utf-8") as log,
        connect(MODEL, None, weights, server, device) as session,
    ):
        session.info["sampling"] = sampling(study)
        for probe in ("[×40] ERROR worker=1001\n", "引用 🧪 EVIDENCE: /jobs/001"):
            if tokenizer().encode(probe, add_special_tokens=False).ids != session.tokenize(probe):
                raise ValueError("tokenizer mismatch")
        for i, job in enumerate(jobs):
            row = measure(study, session, job, i)
            data["rows"].append(row)
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            if i == 0 or (i + 1) % 20 == 0:
                print(f"{study} {i + 1}/{len(jobs)}", flush=True)
    data.update(finished=utc(), server=session.info, summary=summary(study, data["rows"]))
    check_archive(data, study)
    with target.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        out.write("\n")
    part.unlink()
    return data


def run(output, check, study="all", weights=None, server=None, device="Vulkan0"):
    for key, name in TARGETS.items():
        if study not in ("all", key):
            continue
        target = output / name
        if check:
            data = json.loads(target.read_text(encoding="utf-8"))
            check_archive(data, key)
        else:
            data = acquire(key, target, weights, server, device)
        requests = sum(len(row["turns"]) for row in data["rows"])
        print(f"{target}: {len(data['rows'])} cases, {requests} responses verified", flush=True)
