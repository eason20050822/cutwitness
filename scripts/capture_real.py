"""Recapture the real-output cohort. Never import filters or load benchmark results."""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WORK = Path(__file__).resolve().parents[1] / ".local" / "capture"
ENV = {
    **os.environ,
    "NO_COLOR": "1",
    "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "LC_ALL": "C",
    "PYTHONUTF8": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
}
ENV.pop("FORCE_COLOR", None)
ENV.pop("PYTEST_ADDOPTS", None)


def run(root: Path, *cmd: str, stdin: str = "", code: int = 0, **env: str) -> str:
    exe = shutil.which(cmd[0])
    if exe is None:
        raise FileNotFoundError(cmd[0])
    result = subprocess.run(
        [exe, *cmd[1:]],
        cwd=root,
        env=ENV | env,
        input=stdin,
        capture_output=True,
        timeout=45,
        text=True,
        encoding="utf8",
    )
    if result.returncode != code:
        raise RuntimeError(f"{cmd[0]} exited with {result.returncode}: {result.stderr[:500]}")
    return result.stdout


def capture(
    name: str,
    version: str,
    command: str,
    question: str,
    target: str,
    positive: str,
    negative: str,
    results: list[str],
    *,
    exit_code: int | None = 0,
) -> dict:
    """Only accept a one-row change matching the independently prescribed observations."""
    rows = [result.splitlines() for result in results]
    diffs = [i for i, (a, b) in enumerate(zip(*rows, strict=True)) if a != b]
    if len(diffs) != 1:
        raise ValueError(f"{name}: unexpected differing rows {diffs}")
    i = diffs[0]
    facts = [positive, negative] if int(name[-1]) % 2 else [negative, positive]
    for log, fact in zip(rows, facts, strict=True):
        if fact not in log[i]:
            raise ValueError(f"{name}: expected {fact!r} in {log[i]!r}")
        if re.search(r"(?i)[A-Z]:[\\/]|/Users/|/home/|@|127\.0\.0\.1|\\AppData\\", "\n".join(log)):
            raise ValueError(f"{name}: review for identifying data")
    return {
        "name": name,
        "version": version,
        "command": command,
        "exit_code": exit_code,
        "question": question,
        "target": target,
        "positive": positive,
        "facts": facts,
        "line": i + 1,
        "a": rows[0],
        "b": rows[1],
        "sha256": [hashlib.sha256(("\n".join(ls) + "\n").encode()).hexdigest() for ls in rows],
    }


def pytest_logs(root: Path):
    version = run(root, "pytest", "--version").strip()
    args = ["-q", "--tb=short", "-rN", "-p", "no:cacheprovider", "--color=no"]
    for index, (name, actual, alternative, expected) in enumerate(
        [
            ("status", "502", "503", "200"),
            ("row_count", "108", "109", "112"),
            ("retry_limit", "8", "9", "6"),
            ("quota", "4100", "5100", "6000"),
        ],
        1,
    ):
        fixture = (
            "import os\nimport pytest\n\n"
            "@pytest.mark.parametrize('batch', range(10))\n"
            "def test_batch(batch):\n    assert batch % 2 == 0\n\n"
            f"def test_{name}():\n    value = int(os.environ['OBSERVED'])\n"
            f"    assert value == {expected}\n\n"
            "@pytest.mark.parametrize('bucket', range(10))\n"
            "def test_bucket(bucket):\n    assert bucket < 5\n"
        )
        filename = f"test_{name}.py"
        (root / filename).write_text(fixture, encoding="utf8")
        results = []
        for value in (actual, alternative):
            out = run(root, "pytest", *args, filename, code=1, OBSERVED=value)
            results.append(re.sub(r"\bin \d+\.\d+s\b", "in <seconds>s", out))
        yield capture(
            f"pytest-{index}",
            version,
            "pytest " + " ".join([*args, filename]),
            f"Did test_{name} observe {actual if index % 2 else alternative}?",
            f"test_{name}",
            actual if index % 2 else alternative,
            alternative if index % 2 else actual,
            results,
            exit_code=1,
        )


def sqlite_logs(root: Path):
    version = "SQLite " + run(root, "sqlite3", "--version").split()[0]
    for index, (table, definition, value) in enumerate(
        [
            ("jobs", "job_id integer primary key", "41{}"),
            ("cart", "price integer check(price >= 0)", "-52{}"),
            ("hosts", "code text unique", "'db{}'"),
            ("items", "parent_id integer references parents(id)", "63{}"),
        ],
        1,
    ):
        results = []
        for changed in (False, True):
            sql = [
                ".log stdout",
                "pragma foreign_keys=on;",
                "create table parents(id integer primary key);",
                f"create table {table}({definition});",
            ]
            for n in range(30):
                v = value.format(89 if changed and n == 15 else n + 10)
                stmt = f"insert into {table} values({v});"
                sql.append(stmt)
                if index in (1, 3):
                    sql.append(stmt)
            results.append(
                run(root, "sqlite3", "-batch", ":memory:", stdin="\n".join(sql) + "\n", code=1)
            )
        actual, alternative = value.format(25), value.format(89)
        positive, negative = (actual, alternative) if index % 2 else (alternative, actual)
        yield capture(
            f"sqlite-{index}",
            version,
            "sqlite3 -batch :memory: (.log stdout)",
            f"Did SQLite abort an insert of {positive} into {table}?",
            table,
            positive,
            negative,
            results,
            exit_code=1,
        )


def git_logs(root: Path):
    version = run(root, "git", "--version").strip()
    for index, (args, target, positive, negative, question) in enumerate(
        [
            (
                "diff --cached --name-status",
                "pkg/12",
                "12/cache.py",
                "12/cache.rb",
                "Is pkg/12/cache.py staged?",
            ),
            (
                "diff --cached --numstat",
                "pkg/12/cache.py",
                "2\t0\t",
                "1\t0\t",
                "Does pkg/12/cache.py have two staged insertions?",
            ),
            (
                "diff --cached --raw",
                "pkg/12/cache.py",
                "100755",
                "100644",
                "Is the staged mode of pkg/12/cache.py executable (100755)?",
            ),
            (
                "log --format=%s",
                "ticket-12",
                "reopen",
                "closed",
                "Is ticket-12 marked reopen in the commit log?",
            ),
        ],
        1,
    ):
        results = []
        for v in (0, 1):
            repo = root / f"git{index}{v}"
            repo.mkdir()

            def git(*argv: str) -> str:
                return run(
                    repo,
                    "git",
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=ci@example.invalid",
                    "-c",
                    "core.autocrlf=false",
                    *argv,
                )

            git("init", "-q")
            for n in range(24):
                if index == 4:
                    op = "reopen" if n == 12 and v else "closed"
                    git("commit", "--allow-empty", "-qm", f"{op} ticket-{n:02}")
                else:
                    extension = "rb" if index == 1 and n == 12 and v else "py"
                    path = repo / "pkg" / f"{n:02}" / f"cache.{extension}"
                    path.parent.mkdir(parents=True)
                    repeats = 2 if index == 2 and n == 12 and v else 1
                    path.write_bytes(b"from functools import cache\n" * repeats)
            if index != 4:
                git("add", "pkg")
                if index == 3 and not v:
                    git("update-index", "--chmod=+x", "pkg/12/cache.py")
            results.append(git(*args.split()))
        yield capture(
            f"git-{index}", version, f"git {args}", question, target, positive, negative, results
        )


def vite_logs(root: Path, vite: Path):
    version = (
        f"npm {run(root, 'npm', '--version').strip()} / "
        + run(root, "node", str(vite), "--version").split()[0]
    )
    project = root / "web"
    project.mkdir()
    package = {
        "name": "fixture",
        "private": True,
        "scripts": {"build": f'node "{vite.as_posix()}" build'},
    }
    (project / "package.json").write_text(json.dumps(package), encoding="utf8")
    config = """import { readdirSync } from 'node:fs'
export default {
  build: { rollupOptions: { input: readdirSync('pages').map(p => 'pages/' + p) } }
}
"""
    (project / "vite.config.mjs").write_text(config, encoding="utf8")
    pages = project / "pages"
    pages.mkdir()
    for index, (group, first, second) in enumerate(
        [
            ("shop", "checkout", "wishlist"),
            ("admin", "settings", "accounts"),
            ("auth", "password", "callback"),
            ("docs", "tutorial", "overview"),
        ],
        1,
    ):
        results = []
        for leaf in (first, second):
            for n in range(25):
                name = leaf if n == 11 else f"page{n:04}"
                (pages / f"{group}-{n:02}-{name}.html").write_text(
                    f"<!doctype html><title>{group}</title><p>{'X' * (n * 89 + 20)}</p>",
                    encoding="utf8",
                )
            out = run(project, "npm", "run", "--silent", "build")
            results.append(re.sub(r"\b\d+(?:\.\d+)?\s*(?:ms|s)\b", "<duration>", out))
            for page in pages.glob("*.html"):
                page.unlink()
        positive, negative = (first, second) if index % 2 else (second, first)
        yield capture(
            f"vite-{index}",
            version,
            "npm run --silent build (vite build)",
            f"Did Vite emit {group}-11-{positive}.html?",
            group,
            positive,
            negative,
            results,
        )


def service_logs(root: Path, nginx: Path | None):
    """Read only the access channel. Both services bind exclusively to loopback."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    if nginx is not None:
        tool = "nginx"
        version = subprocess.run(
            [str(nginx), "-v"], cwd=root, text=True, capture_output=True, check=True
        ).stderr.strip()
        (root / "logs").mkdir()
        (root / "temp").mkdir()
        config = f"""daemon off;
master_process off;
events {{ worker_connections 128; }}
http {{
    log_format local '$remote_addr "$request" $status $body_bytes_sent';
    access_log access.log local;
    server {{
        listen 127.0.0.1:{port};
        root site;
    }}
}}
"""
        (root / "nginx.conf").write_text(config, encoding="utf8")
        prefix = [str(nginx), "-p", ".", "-c", "nginx.conf"]
        launch = prefix
        cases = [
            ("assets", ".css", 200, 404),
            ("images", ".svg", 404, 200),
            ("reports", ".html", 200, 404),
            ("bundles", ".js", 404, 200),
        ]
    else:
        import fastapi
        import uvicorn

        tool = "fastapi"
        version = f"FastAPI {fastapi.__version__}, Uvicorn {uvicorn.__version__}"
        app = """from fastapi import FastAPI, HTTPException
app = FastAPI()

@app.get('/orders/{item}')
def order(item: int):
    return {'order': item}

@app.get('/invoices/{item}')
def invoice(item: int):
    if item > 8000:
        raise HTTPException(404, 'Missing invoice')
    return {'invoice': item}

@app.post('/jobs/{item}', status_code=201)
def job(item: int):
    return {'job': item}

@app.get('/records/{item}')
def record(item: int):
    if item > 8000:
        raise HTTPException(409, 'Revision conflict')
    return {'record': item}
"""
        (root / "api.py").write_text(app, encoding="utf8")
        launch = [
            sys.executable,
            "-m",
            "uvicorn",
            "api:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-use-colors",
        ]
        cases = [
            ("orders", "", 422, 200),
            ("invoices", "", 404, 200),
            ("jobs", "", 405, 201),
            ("records", "", 409, 200),
        ]

    borders = []
    count = 26
    with (root / "stdout.log").open("wb") as out, (root / "stderr.log").open("wb") as err:
        process = subprocess.Popen(launch, cwd=root, stdout=out, stderr=err, env=ENV)
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError((root / "stderr.log").read_text(errors="replace"))
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.05)
            else:
                raise TimeoutError(f"{tool} did not start")
            for index, (group, suffix, positive, negative) in enumerate(cases, 1):
                for arm in (0, 1):
                    wanted = positive if arm == (index - 1) % 2 else negative
                    for n in range(count):
                        middle = n == 13
                        identifier = str(7400 + n)
                        if middle and wanted in (404, 409) and nginx is None:
                            identifier = "8413"
                        if middle and wanted == 422:
                            identifier = "X413"
                        uri = f"/{group}/{identifier}{suffix}"
                        if nginx is not None:
                            path = root / "site" / group / f"{identifier}{suffix}"
                            path.parent.mkdir(parents=True, exist_ok=True)
                            if wanted == 200 if middle else n % 4 != 0:
                                path.write_bytes(b"available\n")
                            elif path.exists():
                                path.unlink()
                        method = "GET"
                        if group == "jobs" and (not middle or wanted == 201):
                            method = "POST"
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
                        try:
                            conn.request(method, uri, headers={"Connection": "close"})
                            response = conn.getresponse()
                            response.read()
                            if middle and response.status != wanted:
                                raise RuntimeError(
                                    f"{tool}: got HTTP {response.status}, expected {wanted}"
                                )
                        finally:
                            conn.close()
                borders.append((group, positive, negative))
        finally:
            if process.poll() is None:
                if nginx is not None:
                    subprocess.run(
                        [*prefix, "-s", "quit"], cwd=root, capture_output=True, timeout=5
                    )
                else:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    access_log = root / ("access.log" if nginx else "stdout.log")
    log = re.sub(r"127\.0\.0\.1(?::\d+)?", "<client>", access_log.read_text(encoding="utf8"))
    rows = log.splitlines()
    if len(rows) != count * len(cases) * 2:
        raise ValueError(f"{tool}: expected {count * len(cases) * 2} rows, got {len(rows)}")
    for idx, (group, positive, negative) in enumerate(borders, 1):
        start = (idx - 1) * count * 2
        outputs = ["\n".join(rows[pos : pos + count]) for pos in (start, start + count)]
        yield capture(
            f"{tool}-{idx}",
            version,
            "nginx access_log" if nginx else "uvicorn api:app (access log)",
            f"Was there an HTTP {positive} response under /{group}/ for the request ending 413{cases[idx - 1][1]}?",
            group,
            str(positive),
            str(negative),
            outputs,
            exit_code=None,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nginx", type=Path, required=True, help="Path to the nginx executable")
    parser.add_argument("--vite", type=Path, required=True, help="Path to vite/bin/vite.js")
    parser.add_argument("--output", type=Path, default=WORK / "fresh.json")
    args = parser.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    samples = []
    for generator, extra in [
        (pytest_logs, ()),
        (vite_logs, (args.vite.resolve(),)),
        (git_logs, ()),
        (sqlite_logs, ()),
        (service_logs, (None,)),
        (service_logs, (args.nginx.resolve(),)),
    ]:
        with tempfile.TemporaryDirectory(dir=WORK) as tmp:
            for case in generator(Path(tmp), *extra):
                print(f"{case['name']}  {len(case['a'])} rows  {case['version']}", flush=True)
                samples.append(case)
    args.output.write_text(
        json.dumps(samples, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
    )


if __name__ == "__main__":
    main()
