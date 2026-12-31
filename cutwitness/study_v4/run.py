"""Acquisition bound to the public tag. Offline verification never starts a process on the GPU."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from time import perf_counter

from ..eval.server import _EXE, MODEL, SAMPLING, WEIGHTS_SHA256, _locate, connect
from ..freeze import ROOT
from ..study.run import utc
from ..study_v3.lock import gpu_lease
from ..study_v3.protocol import query
from ..study_v3.run import (
    PROBES,
    WARMUP,
    store,
    validate_turn,
)
from ..study_v3.run import metadata as previous
from ..study_v3.run import sources as old_sources
from ..tokens import tokenizer
from . import N_BOOT, SEED, TAG, capture, cpu, protocol, stats

ARCHIVES = {
    "v3_cpu.json": "9119ca031515c90f7228e7c3d65a6cc2b1d27bd174fc298ed29bb163345af1b9",
    "v3_llm.json": "6d20942798795dfaf50e335ce9d9f77b420ca678340597e3f3f8185e98cb0fbc",
    "v3_device_mismatch.jsonl": "b0411b900ce98ebbd5d5b8fd0f6d9abce791bc258f138189d377b198660470db",
}
HISTORY = Path("benchmarks/v4_historical_cpu.json")


def sources():
    paths = [ROOT.parent / "docs" / "PROTOCOL_V4.md", ROOT.parent / HISTORY]
    for folder in ("study_v4", "synthesis/generic"):
        paths.extend(p for p in (ROOT / folder).glob("*") if p.suffix in (".py", ".json"))
    return {
        **old_sources(),
        **{
            p.relative_to(ROOT.parent).as_posix(): p.read_bytes().replace(b"\r\n", b"\n")
            for p in paths
        },
    }


def verify_tag():
    commit = subprocess.check_output(["git", "rev-parse", TAG + "^{commit}"], text=True).strip()
    for name, raw in sources().items():
        if subprocess.check_output(["git", "show", commit + ":" + name]) != raw:
            raise ValueError(f"changed frozen source: {name}")
    return commit


def metadata(commit, corpus):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("expected commit hash")
    for name, digest in ARCHIVES.items():
        if capture.digest((Path("benchmarks") / name).read_bytes()) != digest:
            raise ValueError("changed v3 archive: " + name)
    return dict(
        tag=TAG,
        commit=commit,
        seed=SEED,
        resamples=N_BOOT,
        previous=previous(),
        archives=ARCHIVES,
        sources={name: capture.digest(raw) for name, raw in sources().items()},
        corpus=capture.digest(corpus.read_bytes()),
    )


def device(server):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(("LLAMA_", "HF_", "OPENAI_", "GGML_", "LLM_", "CUTWITNESS_"))
    }
    proc = subprocess.run(
        [str(_locate(server, "CUTWITNESS_SERVER", _EXE)), "--list-devices"],
        check=True,
        capture_output=True,
        env=env,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    devices = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    found = re.search(r"(?m)^\s*(Vulkan\d+):[^\r\n]*RTX 5060\b", devices)
    if not found:
        raise ValueError("RTX 5060 unavailable")
    return found[1]


def token_checks():
    return {s: tokenizer().encode(s, add_special_tokens=False).ids for s in PROBES}


def check_llm(data, meta, jobs):
    info = data["server"]
    if (
        data["metadata"] != meta
        or info["model"] != MODEL
        or info["sampling"] != SAMPLING
        or info["sha256"] != WEIGHTS_SHA256
        or not info["owned"]
        or not info["stopped"]
        or info["exit_code"] != 0
        or "RTX 5060" not in info["device"]
        or not info["startup_ms"] > 0
        or datetime.fromisoformat(data["finished"]) <= datetime.fromisoformat(data["started"])
        or data["token_checks"] != token_checks()
        or data["warmup"]["messages"] != WARMUP
    ):
        raise ValueError("protocol, tokenizer or device mismatch")
    seen = set()
    validate_turn(data["warmup"], seen)
    for job, row in zip(jobs, data["rows"], strict=True):
        anchor = row.get("anchor", {})
        turn = anchor.get("turn")
        ms = anchor.get("prep_ms", 0)
        if any(not math.isfinite(x) or x < 0 for x in (row["prep_ms"], ms)) or (
            turn and turn["elapsed_ms"] < ms
        ):
            raise ValueError("invalid branch timing")
        for t in row["turns"] + ([turn] if turn else []):
            validate_turn(t, seen)
        if row != protocol.derive(job, row["turns"], row["prep_ms"], turn, ms):
            raise ValueError("prompt or ledger mismatch")
    if data["summary"] != stats.summary(data["rows"]):
        raise ValueError("paired statistics mismatch")
    print(
        f"{len(jobs)} initial sessions, {len(seen) - 1} measured responses + warm-up verified",
        flush=True,
    )


def acquire(path, meta, jobs, weights, server):
    if path.exists() or os.environ.get("CUTWITNESS_BASE_URL"):
        raise ValueError("use a fresh output and an owned local server")
    part = path.with_suffix(".jsonl.part")
    data = dict(metadata=meta, rows=[])
    with (
        part.open("x", encoding="utf-8", newline="\n") as log,
        gpu_lease(ROOT.parent.parent / ".gpu_infer.lock"),
        connect(MODEL, None, weights, server, device(server)) as session,
    ):
        if "RTX 5060" not in session.info["device"]:
            raise ValueError("device changed before inference")
        data.update(started=utc(), token_checks={s: session.tokenize(s) for s in PROBES})
        if data["token_checks"] != token_checks():
            raise ValueError("live tokenizer mismatch")
        print(session.info["device"], flush=True)
        data["warmup"] = query(session, WARMUP, perf_counter())
        log.write(json.dumps(data["warmup"], ensure_ascii=False) + "\n")
        log.flush()
        for i, job in enumerate(jobs, 1):
            row = protocol.measure(job, session)
            data["rows"].append(row)
            log.write(json.dumps(row, ensure_ascii=False) + "\n")
            log.flush()
            if i % 40 == 0 or i in (1, len(jobs)):
                print(f"Study v4: {i}/{len(jobs)}", flush=True)
    data.update(server=session.info, finished=utc())
    print("Server stopped and GPU lease released. Replaying.", flush=True)
    data["summary"] = stats.summary(data["rows"])
    check_llm(data, meta, jobs)
    store(path, data)
    part.unlink()


def run(output, check, study="all", weights=None, server=None):
    corpus = output / capture.DATA.name
    cpu_path = output / "v4_cpu.json"
    llm_path = output / "v4_llm.json"
    try:
        if not check:
            commit = verify_tag()
            output.mkdir(parents=True, exist_ok=True)
        else:
            commit = json.loads(cpu_path.read_bytes())["metadata"]["commit"]
        if study in ("all", "cpu"):
            if cpu.historical() != json.loads(HISTORY.read_bytes()):
                raise ValueError("historical study or dev certificate changed")
            print("Dev certificate and 264 historical CPU pairs verified", flush=True)
            if not check and not corpus.exists():
                capture.collect(commit, corpus)
        pairs = capture.load(corpus, commit)
        meta = metadata(commit, corpus)
        cpu_record = dict(metadata=meta, new=cpu.evaluate(pairs, 5))
        if check or study == "llm":
            if json.loads(cpu_path.read_bytes()) != cpu_record:
                raise ValueError("new CPU results or capture changed")
        else:
            store(cpu_path, cpu_record)
        print("30 CLI pairs, raw streams, event tables and 17 budgets verified", flush=True)
        if study in ("all", "llm"):
            jobs = protocol.schedule(pairs)
            if check:
                check_llm(json.loads(llm_path.read_bytes()), meta, jobs)
            else:
                acquire(llm_path, meta, jobs, weights, server)
    except (KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        raise ValueError(f"invalid archive or failed command: {exc}") from exc
