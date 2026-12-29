"""One immutable archive per run. Validation never starts the server or generates text."""

import json
from datetime import datetime, timezone
from pathlib import Path

from ..corpus.synthetic import pairs
from ..freeze import TAG, provenance
from ..tokens import TOKENIZER_SHA256, tokenizer
from .protocol import infer, schedule, validate
from .server import SAMPLING, WEIGHTS_SHA256, connect
from .stats import RESAMPLES, SEED, summarize


def jobs_for(pilot: bool) -> list:
    items = pairs("dev" if pilot else "blind")
    if pilot:
        chosen = sorted({p.template for p in items})[:5]
        items = [p for p in items if p.template in chosen]
    jobs = schedule(items)
    if len(jobs) != (100 if pilot else 400):
        raise ValueError("incomplete schedule")
    return jobs


def check_archive(data: dict, pilot: bool = False) -> None:
    if (
        data["freeze"] != provenance()
        or data["tag"] != TAG
        or data["pilot"] != pilot
        or data["tokenizer_sha256"] != TOKENIZER_SHA256
        or data["seed"] != SEED
        or data["resamples"] != RESAMPLES
    ):
        raise ValueError("source, tokenizer or split mismatch")
    info = data["server"]
    if info["sha256"] != WEIGHTS_SHA256 or info["sampling"] != SAMPLING:
        raise ValueError("wrong weights or generation settings")
    if info["owned"] and not info["stopped"]:
        raise ValueError("server shutdown not confirmed")
    for i, (row, job) in enumerate(zip(data["rows"], jobs_for(pilot), strict=True)):
        validate(row, job, i == 0)
        for turn in row["turns"]:
            if turn["response"].get("model", info["model"]) != info["model"]:
                raise ValueError("response model mismatch")
    if data["summary"] != summarize(data["rows"]):
        raise ValueError("reported statistics do not match raw responses")


def run(
    output: Path,
    check: bool,
    pilot: bool = False,
    model: str | None = None,
    base_url: str | None = None,
    weights: Path | None = None,
    server: Path | None = None,
    device: str = "Vulkan0",
) -> None:
    target = output / ("dev_pilot.json" if pilot else "real_llm_results.json")
    if check:
        data = json.loads(target.read_text(encoding="utf-8"))
        check_archive(data, pilot)
        print(f"{len(data['rows'])} paired first responses checked, including every follow-up")
        return
    if target.exists():
        raise FileExistsError("Archive already exists. Use --check or choose a new --output.")
    output.mkdir(parents=True, exist_ok=True)
    digest = provenance()
    jobs = jobs_for(pilot)
    partial = target.with_suffix(".jsonl.part")
    rows = []
    started = datetime.now(timezone.utc).isoformat()
    with (
        partial.open("x", encoding="utf-8") as ledger,
        connect(model, base_url, weights, server, device) as session,
    ):
        for sample in ("ERROR worker=1002 timeout\n", "检验 🧪 [×40] 001: /a/b.py"):
            ids = tokenizer().encode(sample, add_special_tokens=False).ids
            if ids != session.tokenize(sample):
                raise ValueError("GGUF and bundled tokenizer do not agree")
        for i, (pair, side, name) in enumerate(jobs):
            row = infer(session, pair, side, name, i == 0)
            rows.append(row)
            ledger.write(json.dumps(row, ensure_ascii=False) + "\n")
            ledger.flush()
            if i == 0 or (i + 1) % 20 == 0:
                print(
                    f"{i + 1}/{len(jobs)} first responses, "
                    f"{sum(len(r['turns']) - 1 for r in rows)} reads",
                    flush=True,
                )
    data = {
        "tag": TAG,
        "freeze": digest,
        "tokenizer_sha256": TOKENIZER_SHA256,
        "started": started,
        "finished": datetime.now(timezone.utc).isoformat(),
        "pilot": pilot,
        "server": session.info,
        "seed": SEED,
        "resamples": RESAMPLES,
        "rows": rows,
        "summary": summarize(rows),
    }
    check_archive(data, pilot)
    target.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    partial.unlink()
    print(json.dumps(data["summary"], ensure_ascii=False))
