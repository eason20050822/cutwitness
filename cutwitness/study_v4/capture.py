"""Sealed, controlled CLI fixtures. Verification needs neither toolchains nor a network."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import random
import shutil
import subprocess
import tarfile
import tempfile
import threading
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..models import Event, Pair
from . import TAG

DATA = Path("benchmarks/real_blind_v4.json")
# Two concrete alternatives with equal cardinality. A decoy swap holds the histogram fixed.
TOOLS = {
    "ruff": ("py", "F401", "F821", "import math", "print(mango)"),
    "tsc": ("ts", "TS2322", "TS2304", "export const fox: string = 7;", "export const fox = mango;"),
    "gcc": (
        "c",
        "unused-variable",
        "unused-label",
        "void f(void){int unused;}",
        "void f(void){unused: return;}",
    ),
    "rg": ("ini", "true", "false", "allow_upload=true", "allow_upload=false"),
    "tar": ("txt", ".txt", ".csv", "", ""),
    "curl": ("html", "200", "404", "", ""),
}
CODES = {"ruff": 1, "tsc": 2, "gcc": 0, "rg": 0, "tar": 0, "curl": 0}
BASE = {
    "ruff": [
        "ruff",
        "check",
        "--isolated",
        "--no-cache",
        "--output-format",
        "concise",
        "--select",
        "F401,F821",
    ],
    "tsc": ["node", "<typescript>/bin/tsc", "--noEmit", "--pretty", "false", "--skipLibCheck"],
    "gcc": [
        "gcc",
        "-fsyntax-only",
        "-Wall",
        "-fdiagnostics-color=never",
        "-fno-diagnostics-show-caret",
    ],
    "rg": ["rg", "--no-config", "--color", "never", "--sort", "path", "-nH", "^allow_upload="],
    "tar": ["tar", "-tf", "payload.tar"],
    "curl": [
        "curl",
        "-q",
        "--silent",
        "--show-error",
        "--noproxy",
        "*",
        "--max-time",
        "5",
        "--write-out",
        "%{url.path} HTTP %{response_code}\n",
    ],
}


def plans(commit):
    rng = random.Random(int(commit[:16], 16))
    for tool, (ext, left, right, *_) in TOOLS.items():
        for k in range(5):
            n = 30 + 6 * k
            slot = rng.randrange(k * n // 5, (k + 1) * n // 5)
            other = rng.choice([j for j in range(n) if j != slot])
            prefix = rng.choice(["lunar", "frost", "reef", "fjord", "cedar", "terra"])
            files = [f"{prefix}{k}{i:03}.{ext}" for i in range(n)]
            target = files[slot]
            positive = rng.choice([left, right])
            if tool == "tar":
                target = "assets/" + target.removesuffix(".txt") + positive
            if tool == "curl":
                target = "/" + target
            q = {
                "ruff": f"Does Ruff report {positive} in {target}?",
                "tsc": f"Does {target} have TypeScript error {positive}?",
                "gcc": f"Is there an -W{positive} warning for {target}?",
                "rg": f"Is allow_upload set to {positive} in {target}?",
                "tar": f"Is {target} listed in the archive?",
                "curl": f"Did GET {target} return HTTP {positive}?",
            }[tool]
            labels = [left, right] * (n // 2)
            rng.shuffle(labels)
            if labels[slot] == labels[other]:
                other = rng.choice([j for j in range(n) if labels[j] != labels[slot]])
            swapped = labels.copy()
            swapped[slot], swapped[other] = swapped[other], swapped[slot]
            yield dict(
                id=f"new-{tool}-{k + 1}",
                tool=tool,
                files=files,
                slot=slot,
                decoy=other,
                states=[labels, swapped],
                question=q,
                target=target,
                positive=positive,
            )


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@contextmanager
def local_http(folder):
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(folder))) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        thread.start()
        try:
            yield "http://127.0.0.1:" + str(server.server_port)
        finally:
            server.shutdown()
            thread.join()


def command(p):
    tool = p["tool"]
    if tool == "tar":
        return BASE[tool]
    if tool == "curl":
        return BASE[tool] + [v for name in p["files"] for v in ("-o", "<null>", "<origin>/" + name)]
    return BASE[tool] + p["files"]


def inputs(folder, p, side):
    tool = p["tool"]
    ext, left, _, a, b = TOOLS[tool]
    rows = list(zip(p["files"], p["states"][side], strict=True))
    if tool == "tar":
        with tarfile.open(folder / "payload.tar", "w", format=tarfile.USTAR_FORMAT) as archive:
            for name, state in rows:
                item = tarfile.TarInfo("assets/" + name.removesuffix("." + ext) + state)
                item.size = 2
                archive.addfile(item, io.BytesIO(b"x\n"))
        return
    for name, state in rows:
        if tool == "curl" and state == "404":
            continue
        body = "served" if tool == "curl" else a if state == left else b
        (folder / name).write_bytes((body + "\n").encode())


def expected_line(p, name, state, line):
    kind = p["tool"]
    if kind == "tar":
        return line == "assets/" + name.removesuffix(".txt") + state
    if kind == "curl":
        return line == "/" + name + " HTTP " + state
    if kind == "rg":
        return line == name + ":1:allow_upload=" + state
    if kind == "gcc":
        return line.startswith(name + ":") and ("[-W" + state + "]") in line
    prefix = name + ("(" if kind == "tsc" else ":")
    return line.startswith(prefix) and (" " + state + (":" if kind == "tsc" else " ")) in line


def truth_events(p, side, lines):
    result = []
    for j, (name, state) in enumerate(zip(p["files"], p["states"][side], strict=True)):
        ids = [i for i, line in enumerate(lines) if expected_line(p, name, state, line)]
        if len(ids) != 1:
            raise ValueError(f"{p['id']}: expected one verified observation for {name} {state}")
        result.append(
            dict(
                line=ids[0],
                subject=lines[ids[0]]
                if p["tool"] == "tar"
                else "/" + name
                if p["tool"] == "curl"
                else name,
                state=state,
                target=j == p["slot"],
                truth=j == p["slot"] and state == p["positive"],
            )
        )
    return result


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def decode(row):
    return tuple(base64.b64decode(row[k], validate=True) for k in ("stdout", "stderr"))


def stream(p, raw):
    stdout, stderr = raw
    if p["tool"] == "gcc":
        stdout, stderr = stderr, stdout
    if not stdout or stderr:
        raise ValueError("expected one nonempty output channel")
    return stdout.decode("utf-8").splitlines()


def launch(args, cwd):
    cmd = [
        v.replace("<typescript>", str(Path("frontend/node_modules/typescript").resolve())).replace(
            "<null>", os.devnull
        )
        for v in args
    ]
    cmd[0] = shutil.which(cmd[0]) or cmd[0]
    result = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        timeout=45,
        shell=False,
        env=dict(os.environ, LANG="C", LC_ALL="C", NO_COLOR="1"),
    )
    return result.stdout, result.stderr, result.returncode


def capture(p, side):
    from contextlib import nullcontext

    with tempfile.TemporaryDirectory(prefix="cw4-") as tmp:
        folder = Path(tmp)
        inputs(folder, p, side)
        with local_http(folder) if p["tool"] == "curl" else nullcontext("") as origin:
            args = [s.replace("<origin>", origin) for s in command(p)]
            a, b, code = launch(args, folder)
            repeat = launch(args, folder)
    if (a, b, code) != repeat or code != CODES[p["tool"]]:
        raise ValueError(f"non-repeatable or failed CLI: {p['id']} (code {code})")
    facts = truth_events(p, side, stream(p, (a, b)))
    return dict(
        stdout=base64.b64encode(a).decode(),
        stderr=base64.b64encode(b).decode(),
        exit_code=code,
        events=facts,
        replica=[digest(repeat[0]), digest(repeat[1]), repeat[2]],
    )


def collect(commit, target):
    from ..study_v3.run import store

    if target.exists():
        raise FileExistsError("capture target already exists")
    versions = {}
    for name, cmd in BASE.items():
        args = (cmd[:2] if name == "tsc" else cmd[:1]) + ["--version"]
        a, b, code = launch(args, Path.cwd())
        if code:
            raise ValueError(f"{name} unavailable")
        versions[name] = (a or b).decode().splitlines()[0]
    records = []
    for p in plans(commit):
        print(p["id"], flush=True)
        records.append(dict(plan=p, argv=command(p), sides=[capture(p, s) for s in (0, 1)]))
    doc = dict(tag=TAG, commit=commit, versions=versions, encoding="base64", records=records)
    validate(doc, commit)
    store(target, doc)


def validate(doc, commit):
    if (
        doc["tag"] != TAG
        or doc["commit"] != commit
        or doc["encoding"] != "base64"
        or set(doc["versions"]) != set(TOOLS)
    ):
        raise ValueError("capture identity mismatch")
    result = []
    for rec, plan in zip(doc["records"], plans(commit), strict=True):
        if rec["plan"] != plan or rec["argv"] != command(plan) or len(rec["sides"]) != 2:
            raise ValueError("fixture or cohort drift")
        streams = []
        for i, side in enumerate(rec["sides"]):
            raw = decode(side)
            if side["exit_code"] != CODES[plan["tool"]] or side["replica"] != [
                digest(x) for x in raw
            ] + [side["exit_code"]]:
                raise ValueError("command status or raw stream changed")
            lines = stream(plan, raw)
            events = truth_events(plan, i, lines)
            if events != side["events"] or len({e["line"] for e in events}) != len(events):
                raise ValueError("truth table mismatch")
            mapping = {e["line"]: e for e in events}
            streams.append(
                [
                    Event(
                        text=line,
                        subject=mapping[j]["subject"],
                        state=mapping[j]["state"],
                        relevant=mapping[j]["target"],
                    )
                    if j in mapping
                    else Event(text=line, relevant=False)
                    for j, line in enumerate(lines)
                ]
            )
        item = Pair(
            id=plan["id"],
            template=plan["id"].removeprefix("new-"),
            suite="real",
            split="real",
            kind="flip",
            question=plan["question"],
            target=plan["target"],
            positive=plan["positive"],
            rule="any",
            a=streams[0],
            b=streams[1],
            source=doc["versions"][plan["tool"]],
        )
        if item.truth("a") != (plan["states"][0][plan["slot"]] == plan["positive"]):
            raise ValueError("oracle direction")
        result.append(item)
    return result


def load(path, commit):
    return validate(json.loads(path.read_bytes()), commit)
