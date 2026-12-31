"""Immutable local acquisition and offline replay. Writes never overwrite prior evidence."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from datetime import datetime
from pathlib import Path
from time import perf_counter

from ..eval import protocol as v1
from ..eval.server import MODEL, SAMPLING, WEIGHTS_SHA256, connect
from ..freeze import ROOT, provenance
from ..study.run import V1, utc
from ..tokens import TOKENIZER_SHA256, tokenizer
from . import RESAMPLES, SEED, TAG
from .cpu import experiment, train
from .lock import gpu_lease
from .protocol import derive, measure, query, schedule
from .stats import summary

ARCHIVES = {
    **V1,
    "v2_real_captures_llm": "e784a8f53c234be40ea88c0ae9e3bd6b87c396f8f285fda52e5860c147d4314a",
    "v2_recovery_llm": "0b813433af576f6eda2d5c333fcdb54416df54632de7ebaf594aa9de74f39cad",
}
PROBES = ("[×40] ERROR worker=1001 [H]\n", "引用 🧪 [keep] task=api\n", " [L]")
WARMUP = [{"role": "user", "content": "Is two plus two four? Reply YES or NO only."}]


def sources():
    paths = [ROOT.parent / "docs" / "PROTOCOL_V3.md", ROOT / "byol.py"]
    for sub in ("synthesis", "study_v3", "study"):
        paths.extend(p for p in (ROOT / sub).glob("*") if p.suffix in (".py", ".json"))
    return {
        p.relative_to(ROOT.parent).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
        for p in sorted(paths)
    }


def verify_tag():
    for name, raw in sources().items():
        proc = subprocess.run(["git", "show", f"{TAG}:{name}"], capture_output=True)
        if proc.returncode or raw != proc.stdout:
            raise ValueError(f"source differs from {TAG}: {name}")


def metadata():
    for name, digest in ARCHIVES.items():
        if hashlib.sha256(Path(f"benchmarks/{name}.json").read_bytes()).hexdigest() != digest:
            raise ValueError(f"modified historical archive: {name}")
    return dict(
        tag=TAG,
        seed=SEED,
        resamples=RESAMPLES,
        archives=ARCHIVES,
        freeze=provenance(),
        tokenizer_sha256=TOKENIZER_SHA256,
        sources={k: hashlib.sha256(v).hexdigest() for k, v in sources().items()},
    )


def validate_turn(turn, seen):
    v1.usage(turn)
    response = turn["response"]
    if (
        not math.isfinite(turn["elapsed_ms"])
        or turn["elapsed_ms"] <= 0
        or response["model"] != MODEL
        or not response["id"]
        or response["id"] in seen
        or not 0 < response["usage"]["completion_tokens"] <= SAMPLING["max_tokens"]
        or len(response["choices"]) != 1
        or not isinstance(v1.content(turn), str)
    ):
        raise ValueError("invalid timing, sampling or duplicate completion")
    seen.add(response["id"])


def check_llm(data):
    if data["metadata"] != metadata():
        raise ValueError("protocol or archive mismatch")
    info = data["server"]
    if (
        info["model"] != MODEL
        or info["sampling"] != SAMPLING
        or info["sha256"] != WEIGHTS_SHA256
        or not info["owned"]
        or not info["stopped"]
        or info["exit_code"] != 0
        or not info["device"]
        or not info["startup_ms"] > 0
        or datetime.fromisoformat(data["finished"]) <= datetime.fromisoformat(data["started"])
    ):
        raise ValueError("server attestation mismatch")
    if data["token_checks"] != {
        s: tokenizer().encode(s, add_special_tokens=False).ids for s in PROBES
    }:
        raise ValueError("tokenizer mismatch")
    seen = set()
    if data["warmup"]["messages"] != WARMUP:
        raise ValueError("unexpected warm-up")
    validate_turn(data["warmup"], seen)
    for case, row in zip(schedule(), data["rows"], strict=True):
        if not math.isfinite(row["prep_ms"]) or row["prep_ms"] < 0:
            raise ValueError("invalid preparation latency")
        for t in row["turns"]:
            validate_turn(t, seen)
        if derive(case, row["turns"], row["prep_ms"]) != row:
            raise ValueError("ledger or prompt mismatch")
    if data["summary"] != summary(data["rows"]):
        raise ValueError("paired statistics changed")


def store(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        f.write("\n")


def acquire(path, weights, server, device):
    if os.environ.get("CUTWITNESS_BASE_URL"):
        raise ValueError("requires an owned, local server")
    jobs = schedule()
    data = dict(metadata=metadata(), rows=[])
    part = path.with_suffix(".jsonl.part")
    lease = Path.cwd().resolve().parent / ".gpu_infer.lock"
    with (
        part.open("x", encoding="utf-8", newline="\n") as log,
        gpu_lease(lease),
        connect(MODEL, None, weights, server, device) as session,
    ):
        data.update(started=utc(), token_checks={s: session.tokenize(s) for s in PROBES})
        if data["token_checks"] != {
            s: tokenizer().encode(s, add_special_tokens=False).ids for s in PROBES
        }:
            raise ValueError("server tokenizer mismatch")
        data["warmup"] = query(session, WARMUP, perf_counter())
        log.write(json.dumps(data["warmup"], ensure_ascii=False) + "\n")
        for i, job in enumerate(jobs, 1):
            row = measure(job, session)
            data["rows"].append(row)
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            if i % 20 == 0 or i in (1, len(jobs)):
                print(f"Study v3: {i}/{len(jobs)}", flush=True)
    data.update(server=session.info, finished=utc())
    print("Server stopped, lease released. Replaying the ledger.", flush=True)
    data["summary"] = summary(data["rows"])
    check_llm(data)
    store(path, data)
    part.unlink()
    return data


def run(output, check, study="all", weights=None, server=None, device="Vulkan0"):
    if not check:
        verify_tag()
        output.mkdir(parents=True, exist_ok=True)
    try:
        if study in ("all", "cpu"):
            path = output / "v3_cpu.json"
            data = dict(metadata=metadata(), **experiment())
            if check:
                if json.loads(path.read_bytes()) != data:
                    raise ValueError("CPU study or synthesis certificate changed")
            else:
                store(path, data)
            print(f"{path}: dev certificate and 264 CPU pairs verified", flush=True)
        if study in ("all", "llm"):
            path = output / "v3_llm.json"
            if study == "llm":
                train()
            if check:
                data = json.loads(path.read_bytes())
                check_llm(data)
            else:
                if path.exists():
                    raise FileExistsError("use --check or a fresh --output")
                data = acquire(path, weights, server, device)
            print(
                f"{path}: {sum(len(r['turns']) for r in data['rows'])} measured responses + 1 warm-up verified"
            )
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"malformed archive or response: {exc}") from exc
