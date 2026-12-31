"""Portable rule packs and tests. Commands come exclusively from an explicit CLI argument."""

import json
from pathlib import Path

from ..exporter import filter_spec
from ..filters import SubprocessFilter
from . import Patched, PreservationPatch
from .engine import examples, synthesize


def curve(points):
    coords = [(60 + 460 * p["saving"], 30 + 260 * (1 - p["rate"])) for p in points]
    poly = " ".join(f"{x:.2f},{y:.2f}" for x, y in coords)
    dots = "".join(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#087e74">'
        f"<title>{p['saving']:.2%} saved, {p['strict']} strict, {len(p['rules'])} rules</title></circle>"
        for (x, y), p in zip(coords, points, strict=True)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 560 350">
<title>Observed frontier: saving vs strict collisions</title>
<rect width="560" height="350" fill="#fff"/>
<path d="M60 30V290H520" fill="none" stroke="#253045"/>
<g font-family="sans-serif" font-size="13" fill="#253045">
<text x="60" y="19">Strict collision rate</text>
<text x="15" y="37">100%</text><text x="32" y="292">0%</text>
<text x="52" y="309">0%</text><text x="490" y="309">100%</text>
<text x="245" y="335">Token saving</text></g>
<polyline points="{poly}" stroke="#087e74" stroke-width="2" fill="none"/>{dots}</svg>
"""


TEST = '''"""Review BASE before running. Run from your original audit working directory."""
import json
from pathlib import Path
import pytest
from cutwitness.filters import get_filter, SubprocessFilter
from cutwitness.synthesis import Patched, PreservationPatch
from cutwitness.witness import canonical

HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
BASE = {base!r}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_preservation(case):
    base = (SubprocessFilter(BASE["command"], BASE["timeout"])
            if BASE["name"] == "subprocess" else get_filter(BASE["name"], BASE["budget"]))
    fixed = Patched(base, PreservationPatch.load(HERE / "patch.json"))
    a,b = [fixed.run(text, case["question"]) for text in case["inputs"]]
    assert canonical(a) != canonical(b), case["id"]
'''


def run(args, base):
    items = examples(args.witness)
    result = synthesize(items, base, args.limit, args.max_extra_tokens)
    choice = result["selected"]
    patch = PreservationPatch(base=base.name, rules=choice["rules"], limit=args.limit)
    fixed = Patched(base, patch)
    cases = []
    for ex in items:
        obs = ex.observe(base)
        if obs.grade != "strict" or ex.id in choice["unresolved"]:
            continue
        small, _ = ex.reduce(base, obs)
        for label, item in [("full", ex), ("min", small)]:
            if item.observe(fixed).grade != "clear":
                raise ValueError("repair did not survive independent replay")
            cases.append(
                dict(id=f"{ex.id}-{label}", question=item.pair.question, inputs=item.inputs())
            )
    folder: Path = args.output
    outputs = {
        "patch.json": patch.model_dump_json(indent=2) + "\n",
        "pareto.json": json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        "pareto.svg": curve(result["pareto"]),
        "cases.json": json.dumps(cases, ensure_ascii=False, indent=2) + "\n",
        "test_cutwitness_regression.py": TEST.format(base=filter_spec(base, args.filter_version)),
    }
    if any((folder / name).exists() for name in outputs):
        raise ValueError("choose a fresh --output directory to avoid overwriting evidence")
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in outputs.items():
        with (folder / name).open("x", encoding="utf-8", newline="\n") as f:
            f.write(body)
    for p in result["pareto"]:
        print(
            f"{'*' if p == choice else ' '} strict={p['strict']}/{result['flips']}  "
            f"saved={p['saving']:.2%}  added={p['extra_mean']:.3f} tok/view  "
            f"{', '.join(p['rules']) or '(base)'}"
        )
    if isinstance(base, SubprocessFilter):
        print("Review the command in the exported Python file before executing.")
    print(f"{folder}: {len(cases)} regression cases for repaired witnesses only.")
    return int(choice["strict"] != 0)
