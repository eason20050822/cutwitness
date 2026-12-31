"""Command line interface. Only a command explicitly passed on the CLI may execute."""

import argparse
import json
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass
from html import escape
from pathlib import Path

import httpx

from . import __version__
from .ci import Case, publish
from .filters import NAMES, Filter, SubprocessFilter, get_filter
from .models import Pair, Side, View
from .synthesis import NAME, Patched, PreservationPatch, frozen
from .synthesis.generic import NAME as GENERIC
from .synthesis.generic import Generic, Program
from .witness import Observation, observe
from .witness.ddmin import Reduction, minimize, select

EXIT_HELP = (
    "Exit codes: 0 clean or warnings, 1 strict witness, 2 usage, 3 run/check error, 130 interrupt."
)
COLLISIONS = ("strict", "canonical")


@dataclass(frozen=True)
class Finding:
    pair: Pair
    obs: Observation
    reduction: Reduction | None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cutwitness", description="Audit a tool-output compressor.", epilog=EXIT_HELP
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="action", required=True)
    for command, summary in [
        ("audit", "Compare paired inputs and fail on byte-identical conflicting evidence."),
        ("check-pair", "Compare two UTF-8 logs without a template or assumed truth labels."),
        ("shrink", "Replay the original pair and minimize it using the selected filter."),
        ("synthesize", "Repair a compressor using dev cases or private witnesses."),
        ("apply", "Render a single UTF-8 log, passing through filter stdout, stderr and status."),
        ("gate", "Inspect fold markers and the selected raw lines without a model."),
        ("bench-v3", "Measure the frozen repair and selective recovery, or replay offline."),
        ("bench-v4", "Verify generalization and anchored readback or run a frozen study."),
        ("bench-cpu", "Run the deterministic CPU benchmark without a model."),
        ("bench-llm", "Run local Qwen inference or verify the recorded responses offline."),
        ("bench-v2", "Run or verify evidence-first and paired host readback studies."),
        ("export-demo", "Prepare the dataset for Pages and the single-file viewer."),
    ]:
        sub = commands.add_parser(
            command,
            help=summary,
            description=summary,
            epilog=EXIT_HELP
            if command != "apply"
            else "Returns the filter status. Input and setup errors return 3.",
        )
        if command == "gate":
            from .synthesis.gate import ARMS

            sub.add_argument("--filter", choices=ARMS, default="rtk_log_ref")
            sub.add_argument("--input", type=Path, required=True, help="UTF-8 raw log")
            sub.add_argument("--question", required=True)
            sub.add_argument(
                "--anchored", action="store_true", help="Inspect v4 decisions on the unmarked view."
            )
            sub.add_argument(
                "--first", choices=("YES", "NO", "READ"), help="Initial answer for --anchored."
            )
            continue
        if command in {"audit", "shrink", "check-pair", "synthesize", "apply"}:
            choices = sub.add_mutually_exclusive_group(required=True)
            choices.add_argument(
                "--filter",
                type=lambda s: s.replace("-", "_"),
                choices=NAMES if command == "synthesize" else (*NAMES, NAME, GENERIC),
                help="Built-in filter.",
            )
            choices.add_argument(
                "--cmd",
                help="Trusted executable and arguments. Raw UTF-8 stdin, no implicit shell.",
            )
            if command == "apply":
                sub.add_argument("--input", type=Path, help="UTF-8 log file. Default: stdin.")
                sub.add_argument(
                    "--question", required=True, help="Public question used by the projection."
                )
                sub.add_argument(
                    "--patch", type=Path, help="Apply a preservation patch to the specified base."
                )
                sub.add_argument(
                    "--timeout", type=float, default=5.0, help="Seconds per external invocation."
                )
                continue
            sub.add_argument(
                "--filter-version",
                metavar="REV",
                help="Record a release, revision or digest for --cmd in JSON and pytest exports.",
            )
            sub.add_argument(
                "--timeout", default=5.0, type=float, help="Seconds per invocation (5)."
            )
            if command == "synthesize":
                sub.add_argument(
                    "--generic",
                    action="store_true",
                    help="Replay dev-only structural synthesis and leave-one-format-out validation (RTK).",
                )
                source = sub.add_mutually_exclusive_group()
                source.add_argument("--split", choices=["dev"], help="Development only (default).")
                source.add_argument(
                    "--witness",
                    action="append",
                    type=Path,
                    default=[],
                    help="Private witness.json, repeatable. Replaces dev.",
                )
                sub.add_argument(
                    "--limit",
                    type=int,
                    default=64,
                    help="Hard patch increment per view (default 64).",
                )
                sub.add_argument(
                    "--max-extra-tokens",
                    type=float,
                    default=64,
                    help="Mean increment budget for choosing a frontier point.",
                )
                sub.add_argument(
                    "--output",
                    type=Path,
                    required=True,
                    help="Fresh directory for patch, curve and tests.",
                )
                continue
            sub.add_argument(
                "--patch", type=Path, help="Apply a synthesized patch.json to the specified base."
            )
            sub.add_argument(
                "--export-ci",
                type=Path,
                metavar="DIR",
                help="Minimize and save witness.json and test_cutwitness_regression.py. "
                "The first strict case goes in DIR, additional cases in subdirectories.",
            )
            if command in {"audit", "check-pair"}:
                sub.add_argument(
                    "--junit-xml", type=Path, metavar="FILE", help="Save JUnit results."
                )
                sub.add_argument(
                    "--github-annotations",
                    action="store_true",
                    help="Print a GitHub Actions error per strict collision.",
                )
                sub.add_argument("--shrink", action="store_true", help="Minimize each collision.")
                sub.add_argument(
                    "--report-html", type=Path, metavar="FILE", help="Offline HTML report."
                )
            if command == "check-pair":
                for side in ("a", "b"):
                    sub.add_argument(
                        "--" + side, type=Path, required=True, help="Raw UTF-8 stdout file."
                    )
                    sub.add_argument(
                        "--stderr-" + side, type=Path, help="Pass-through stderr file."
                    )
                    sub.add_argument(
                        "--exit-" + side, type=int, default=0, help="Source status (0)."
                    )
                sub.add_argument(
                    "--question",
                    required=True,
                    help="Public question. No oracle or semantic labels are inferred.",
                )
            elif command == "audit":
                sub.add_argument(
                    "--suite",
                    default="all",
                    choices=("all", "logs", "ci", "files", "jsonl", "real"),
                    help="Default all includes real captures on the blind split only.",
                )
                sub.add_argument(
                    "--split",
                    choices=("dev", "blind"),
                    default="blind",
                    help="Synthetic split (default blind). Use dev before freezing filters.",
                )
                sub.add_argument("--pair", metavar="ID", help="Limit the suite to one pair ID.")
            else:
                sub.add_argument(
                    "--witness",
                    required=True,
                    type=Path,
                    metavar="FILE",
                    help="Input witness.json. Writes JSON to stdout unless --export-ci is set.",
                )
            continue
        sub.add_argument(
            "--check", action="store_true", help="Verify existing files without overwriting them."
        )
        if command.startswith("bench-"):
            sub.add_argument(
                "--output", type=Path, default=Path("benchmarks"), help="Benchmark directory."
            )
        if command == "bench-cpu":
            sub.add_argument(
                "--verify-minima", action="store_true", help="Recheck each single-row deletion."
            )
        if command == "bench-v2":
            sub.add_argument("--study", choices=("all", "real", "recovery"), default="all")
        if command == "bench-llm":
            sub.add_argument("--pilot", action="store_true", help="Use development cases only.")
            sub.add_argument("--model", help="Model alias used for chat completions.")
            sub.add_argument("--base-url", help="Existing loopback OpenAI-compatible service URL.")
        if command in ("bench-v3", "bench-v4"):
            sub.add_argument("--study", choices=("all", "cpu", "llm"), default="all")
        if command == "bench-v4":
            sub.add_argument("--weights", type=Path)
            sub.add_argument("--server", type=Path)
        if command in ("bench-llm", "bench-v2", "bench-v3"):
            sub.add_argument("--weights", type=Path, help="Path to pinned Q4_K_M GGUF.")
            sub.add_argument("--server", type=Path, help="Path to llama-server executable.")
            sub.add_argument("--device", default="Vulkan0", help="llama.cpp device (none for CPU).")
    return parser


def _color(label: str, code: int, *, error: bool = False) -> str:
    stream = sys.stderr if error else sys.stdout
    if not stream.isatty() or "NO_COLOR" in os.environ:
        return label
    return f"\033[{code}m{label}\033[0m"


def _pairs(args: argparse.Namespace) -> list[Pair]:
    from .corpus.synthetic import pairs

    selected = [] if args.suite == "real" else pairs(args.split)
    if args.split == "blind" and args.suite in {"all", "real"}:
        from .corpus.real_world import pairs as real_pairs

        selected.extend(real_pairs())
    result = [
        p
        for p in selected
        if args.suite in ("all", p.suite) and (args.pair is None or p.id == args.pair)
    ]
    if not result:
        raise ValueError("no matching pair in this split and suite")
    return result


def _summary(group: list[Finding]) -> str:
    counts = Counter(row.obs.grade for row in group)
    return (
        f"{group[0].pair.split}  pairs={len(group)}  strict={counts['strict']}  "
        f"canonical={counts['canonical']}  invariant_break={counts['invariant_break']}  "
        f"clear={counts['clear']}"
    )


_STYLE = """
:root{color-scheme:dark;font:15px/1.6 system-ui;background:#0f1217;color:#e4ebf5}
body{margin:auto;max-width:1380px;padding:3vw}h1{letter-spacing:-.04em}
details{border-top:1px solid #39404e;padding:10px 0}summary{cursor:pointer}
code,pre{font:13px/1.55 ui-monospace,monospace}code{color:#b7c7db}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
article{min-width:0}pre{background:#181f29;margin:6px 0;padding:10px;overflow:auto}
mark{background:#663823;color:#ffeadb}b{color:#5ad5c2}.strict{color:#ff927d}
.canonical,.invariant_break{color:#ebc276}
@media(max-width:640px){section{grid-template-columns:1fr}code{overflow-wrap:anywhere}}
"""


def _column(pair: Pair, side: Side, view: View) -> str:
    inputs = []
    for i, (left, right) in enumerate(zip(pair.a, pair.b, strict=True), 1):
        text = escape(left.text if side == "a" else right.text)
        line = f"{i:4}  {text}"
        inputs.append(f"<mark>{line}</mark>" if left.text != right.text else line)
    raw = "\n".join(inputs)
    stdout, stderr = (
        escape(data.decode("utf-8", "backslashreplace")) for data in (view.stdout, view.stderr)
    )
    return (
        f"<article>{side.upper()} · truth {pair.truth(side)}<pre>{raw}</pre>"
        f"<code>stdout · {len(view.stdout)} B · exit {view.exit_code} · {view.elapsed_ms:.2f} ms</code>"
        f"<pre>{stdout}</pre><code>stderr · {len(view.stderr)} B</code><pre>{stderr}</pre></article>"
    )


def _comparison(pair: Pair, obs: Observation) -> str:
    return f"<section>{_column(pair, 'a', obs.a)}{_column(pair, 'b', obs.b)}</section>"


def _report(path: Path, name: str, summaries: list[str], findings: list[Finding]) -> None:
    html = [
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>CutWitness · {escape(name)}</title><style>{_STYLE}</style>"
        f"<body><h1>CutWitness / {escape(name)}</h1>",
        *(f"<p><code>{line}</code></p>" for line in summaries),
        "<p>Strict compares stdout, stderr and exit code. Canonical ignores handles. "
        "Invariant break flags view drift. This audit does not run a model.</p>",
    ]
    for row in findings:
        p, obs, result = row.pair, row.obs, row.reduction
        html.append(
            f'<details><summary><b class="{obs.grade}">{obs.grade}</b> · '
            f"{escape(p.id)} · {escape(p.question)}</summary>"
        )
        if result:
            html.append(
                f"<h3>ddmin · {len(p.a)} → {len(result.kept)} rows · "
                f"{len(result.attempts)} attempts · {result.elapsed_ms:.2f} ms</h3>"
            )
            html.append(_comparison(select(p, result.kept), result.final))
            html.append("<h3>Original</h3>")
        html.append(_comparison(p, obs) + "</details>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(html) + "</body></html>", encoding="utf-8")


def _inspect(pair: Pair, adapter: Filter, shrink: bool) -> Finding:
    obs = observe(pair, adapter)
    result = minimize(pair, adapter, obs) if shrink and obs.grade in COLLISIONS else None
    return Finding(pair, obs, result)


def _audit(args: argparse.Namespace, adapter: Filter) -> int:
    findings = [
        _inspect(pair, adapter, args.shrink or args.export_ci is not None) for pair in _pairs(args)
    ]
    findings.sort(key=lambda r: (*COLLISIONS, "invariant_break", "clear").index(r.obs.grade))
    summaries = [
        _summary([r for r in findings if r.pair.split == split])
        for split in dict.fromkeys(r.pair.split for r in findings)
    ]
    for i, row in enumerate(findings):
        grade = row.obs.grade
        if grade == "clear":
            break
        status = _color(grade, 31 if grade == "strict" else 33)
        length = f"  {len(row.pair.a)} -> {len(row.reduction.kept)} rows" if row.reduction else ""
        print(f"{status}  {row.pair.id}{length}")
        if args.export_ci and row.reduction:
            from .exporter import bundle, write

            folder = args.export_ci
            if i:
                # Package each extra case so pytest can collect same-named test files.
                slug = re.sub(r"[^a-zA-Z0-9_]", "_", row.pair.id)
                folder = folder / f"cw_{i:03}_{slug}"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "__init__.py").touch(exist_ok=True)
            data = bundle(
                row.pair, adapter, row.obs, row.reduction, command_version=args.filter_version
            )
            write(data, folder)
    if args.report_html:
        _report(args.report_html, adapter.name, summaries, findings)
    if args.junit_xml or args.github_annotations:
        cases = [
            Case(row.pair.id, row.obs, len(row.reduction.kept) if row.reduction else None)
            for row in findings
        ]
        publish(adapter.name, cases, args.junit_xml, args.github_annotations)
    print(_color(adapter.name, 36), *summaries, sep="\n")
    return int(findings[0].obs.grade == "strict")


def _check_pair(args: argparse.Namespace, adapter: Filter, replay: dict | None = None) -> int:
    from .byol import Logs, align, inspect_logs
    from .exporter import write
    from .log_report import write_html

    if replay is None:

        def read(path: Path, stderr: Path | None, code: int) -> View:
            return View(
                stdout=path.read_bytes(),
                stderr=stderr.read_bytes() if stderr else b"",
                exit_code=code,
            )

        logs = Logs(
            question=args.question.strip(),
            a=read(args.a, args.stderr_a, args.exit_a),
            b=read(args.b, args.stderr_b, args.exit_b),
        )
    else:
        logs = Logs.model_validate(replay["pair"])
    shrink = replay is not None or args.shrink or bool(args.export_ci)
    data = inspect_logs(logs, adapter, shrink, args.filter_version)
    obs = Observation.model_validate(data["observation"])
    reduced = data["reduction"]
    remaining = len(reduced["kept"]) if reduced else None
    html = getattr(args, "report_html", None)
    if reduced and args.export_ci:
        write(data, args.export_ci)
        html = html or args.export_ci / "report.html"
    if html:
        write_html(html, data)
    if replay is None:
        label = f"{args.a.name} vs {args.b.name}"
        publish(
            adapter.name, [Case(label, obs, remaining)], args.junit_xml, args.github_annotations
        )
        size = f"  {len(align(logs.inputs()))} -> {remaining} aligned units" if reduced else ""
        print(
            _color(obs.grade, 31 if obs.grade == "strict" else 36),
            f"BYOL  {adapter.name}{size}  truth=unlabelled",
        )
        if logs.a.visible() == logs.b.visible():
            print("identical inputs: no source difference to test")
    elif not args.export_ci:
        print(json.dumps(data, ensure_ascii=True))
    return int(obs.grade == "strict")


def _shrink(args: argparse.Namespace, adapter: Filter) -> int:
    from .byol import SCHEMA
    from .exporter import bundle, write

    raw = json.loads(args.witness.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or "pair" not in raw:
        raise ValueError("missing pair in witness JSON")
    if raw.get("schema") == SCHEMA:
        return _check_pair(args, adapter, raw)
    pair = Pair.model_validate(raw["pair"])
    row = _inspect(pair, adapter, True)
    if row.reduction is None:
        print(f"{adapter.name}: no collision on replay", file=sys.stderr)
        return 0
    data = bundle(pair, adapter, row.obs, row.reduction, command_version=args.filter_version)
    if args.export_ci:
        write(data, args.export_ci)
    else:
        print(json.dumps(data, ensure_ascii=True))
    print(f"{row.obs.grade}  {len(pair.a)} -> {len(row.reduction.kept)} rows", file=sys.stderr)
    return int(row.obs.grade == "strict")


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.action == "audit" and args.split == "dev" and args.suite == "real":
        parser.error("--suite real cannot be used with --split dev")
    if args.action == "check-pair":
        inputs = {p.resolve() for p in (args.a, args.b, args.stderr_a, args.stderr_b) if p}
        targets = [path for path in (args.report_html, args.junit_xml) if path]
        if args.export_ci:
            targets.extend(
                args.export_ci / p for p in ("test_cutwitness_regression.py", "witness.json")
            )
            if not args.report_html:
                targets.append(args.export_ci / "report.html")
        outputs = {p.resolve() for p in targets}
        if inputs & outputs or len(outputs) != len(targets):
            parser.error("provide distinct report paths that do not overwrite the logs")
    if (
        args.action in ("audit", "shrink", "check-pair", "synthesize")
        and args.filter_version is not None
    ):
        if args.cmd is None or not args.filter_version.strip():
            parser.error("--filter-version requires --cmd and a nonempty revision")
    try:
        if args.action in ("audit", "shrink", "check-pair", "synthesize", "apply"):
            adapter = (
                SubprocessFilter(args.cmd, args.timeout)
                if args.cmd is not None
                else frozen()
                if args.filter == NAME
                else Generic()
                if args.filter == GENERIC
                else get_filter(args.filter)
            )
            if args.action == "synthesize":
                if args.generic:
                    from .synthesis.generic.learn import export

                    return export(args, adapter)
                from .synthesis.export import run

                return run(args, adapter)
            if args.patch:
                if args.filter in (NAME, GENERIC):
                    parser.error("select the unpatched base when passing --patch")
                spec = json.loads(args.patch.read_bytes())
                if isinstance(spec, dict) and spec.get("schema_id") == "cutwitness/generic-v2":
                    if adapter.name != "rtk_log_ref":
                        parser.error("generic v2 patches require rtk_log_ref")
                    adapter = Generic(Program.model_validate(spec))
                else:
                    adapter = Patched(adapter, PreservationPatch.load(args.patch))
            if args.action == "apply":
                if not args.question.strip():
                    parser.error("provide a nonempty public question")
                source = args.input.read_bytes() if args.input else sys.stdin.buffer.read()
                result = adapter.run(source.decode("utf-8"), args.question)
                sys.stdout.buffer.write(result.stdout)
                sys.stderr.buffer.write(result.stderr)
                return result.exit_code
            entry = {"audit": _audit, "check-pair": _check_pair, "shrink": _shrink}
            return entry[args.action](args, adapter)
        if args.action == "gate":
            from dataclasses import asdict

            from .synthesis.gate import gate
            from .tokens import count

            if not args.question.strip():
                parser.error("provide a nonempty public question")
            if bool(args.first) != args.anchored:
                parser.error("--anchored and --first must be supplied together")
            text = args.input.read_bytes().decode("utf-8")
            if args.anchored:
                from .study_v4.anchor import decide

                view = get_filter(args.filter).run(text, args.question).text()
                print(
                    json.dumps(
                        dict(
                            view=view,
                            decision=decide(text, args.question, args.filter, view, args.first),
                        )
                    )
                )
                return 0
            result = gate(text, args.question, args.filter)
            print(
                json.dumps(
                    dict(**asdict(result), read_tokens=count(result.extra)), ensure_ascii=True
                )
            )
        elif args.action == "bench-cpu":
            from .cpu import run

            run(args.output, args.check, args.verify_minima)
        elif args.action == "bench-v4":
            from .study_v4.run import run

            run(args.output, args.check, args.study, args.weights, args.server)
        elif args.action == "bench-v3":
            from .study_v3.run import run

            run(args.output, args.check, args.study, args.weights, args.server, args.device)
        elif args.action == "bench-v2":
            from .study.run import run

            run(args.output, args.check, args.study, args.weights, args.server, args.device)
        elif args.action == "bench-llm":
            from .eval.run import run

            run(
                args.output,
                args.check,
                args.pilot,
                args.model,
                args.base_url,
                args.weights,
                args.server,
                args.device,
            )
        else:
            from .demo import run

            run(args.check)
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, RuntimeError, OSError, httpx.HTTPError) as exc:
        if getattr(args, "junit_xml", None):
            try:
                publish(args.action, [], args.junit_xml, False, error=str(exc))
            except OSError as report_error:
                print(f"JUnit error: {report_error}", file=sys.stderr)
        print(_color("error", 31, error=True), exc, file=sys.stderr)
        return 3
