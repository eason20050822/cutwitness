"""Portable, local-only BYOL microscope. Logs are escaped text, never script data."""

from html import escape
from pathlib import Path

from .byol import Logs, Unit, align
from .witness import Observation

_STYLE = """
:root{color-scheme:dark;font:15px/1.6 system-ui;background:#0c0e13;color:#e9edf5}
body{max-width:1400px;margin:auto;padding:3vw}h1{letter-spacing:-.04em;margin:.4em 0}
header,label,summary{cursor:pointer}p,small{color:#a4aec3;overflow-wrap:anywhere}
code,pre{font:13px/1.6 ui-monospace,monospace}code{color:#baa9ff}h2{font-size:17px}
aside{padding:16px;background:#162a29;border:1px solid #28504c;color:#6ce5cc;border-radius:10px}
.strict{background:#28191f;color:#ff9686;border-color:#783e42}.canonical{color:#ffcd80;background:#211d19}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin:12px 0 20px}
article{min-width:0;background:#13161d;border:1px solid #2a2e38;border-radius:10px;overflow:hidden}
strong{display:block;padding:10px 14px;border-bottom:1px solid #2a2e38}
pre{overflow:auto;max-height:44vh;margin:0;padding:10px 0;tab-size:4}
.row{display:block;min-width:max-content;padding:1px 12px}
i{display:inline-block;color:#8791a9;font-style:normal;width:5ch;user-select:none}
mark{background:#423060;color:#fff}article+article mark{background:#14514d}
details{margin:10px 0}summary{color:#c9c2ff}label{display:inline-block;margin:12px 12px 0 0}
#diff:checked~div .row.same{display:none}.stream{padding:12px}.meta{margin:6px 14px}
@media(max-width:720px){section{grid-template-columns:1fr}body{padding:4vw}}
"""


def _line(s: str) -> str:
    if not s:
        return "∅"
    return escape(s).replace("\r", "␍").replace("\n", "␊").replace("\x00", "␀")


def _inputs(units: list[Unit]) -> str:
    cells = []
    for col in range(2):
        lines = []
        number = 0
        for a, b in units:
            value = (a, b)[col]
            if value:
                number += 1
            body = _line(value)
            if a != b:
                body = "<mark>" + body + "</mark>"
            lines.append(
                f'<span class="row {"same" if a == b else "changed"}">'
                f"<i>{number if value else '·'}</i>{body}</span>"
            )
        cells.append(
            f"<article><strong>原始输入 {'AB'[col]} · {number} 行</strong>"
            f"<pre>{''.join(lines)}</pre></article>"
        )
    return "<section>" + "".join(cells) + "</section>"


def _show(raw: bytes) -> str:
    text = raw.decode("utf8", "backslashreplace").replace("\x00", "␀").replace("\r", "␍")
    return f'<pre class="stream">{escape(text) if raw else "∅"}</pre>'


def _views(obs: Observation) -> str:
    cells = []
    for side, v in (("A", obs.a), ("B", obs.b)):
        cells.append(
            f"<article><strong>可见输出 {side} · {len(v.stdout)} B · exit {v.exit_code}</strong>"
            f"{_show(v.stdout)}<details class='meta'><summary>过滤器 stderr · {len(v.stderr)} B"
            f"</summary>{_show(v.stderr)}</details></article>"
        )
    return "<section>" + "".join(cells) + "</section>"


def write_html(path: Path, data: dict) -> None:
    logs = Logs.model_validate(data["pair"])
    original = Observation.model_validate(data["observation"])
    units = align(logs.inputs())
    reduced = data["reduction"]
    grade = original.grade
    message = {
        "strict": "严格碰撞 · 不同输入，完整可见输出逐字节相同",
        "canonical": "去句柄碰撞 · 仅规范化回查句柄后相同",
        "clear": "未检出碰撞" if logs.a.visible() != logs.b.visible() else "两份原始输入相同",
    }[grade]
    html = [
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>CutWitness · BYOL</title><style>{_STYLE}</style><body>"
        f"<code>CutWitness / BYOL / {escape(data['filter']['name'])}</code>"
        f"<h1>日志显微镜</h1><p>{escape(logs.question)}</p>"
        f'<aside class="{grade}"><b>{message}</b></aside>'
        "<p>只核对可区分性。未标注事实，需人工确认被删行是否影响答案。"
        "␍ 为 CR，␊ 为 LF，∅ 表示空位。原始 stderr 和退出码独立透传。</p>"
        '<input id="diff" type="checkbox"><label for="diff">仅显示输入差异</label><div>'
    ]
    if reduced:
        kept = reduced["kept"]
        html.extend(
            [
                f"<h2>局部最小 · {len(units)} → {len(kept)} 个对齐单元</h2>",
                _inputs([units[i] for i in kept]),
                _views(Observation.model_validate(reduced["final"])),
                f"<details><summary>同步缩减 · {len(reduced['attempts'])} 次尝试 · "
                f"{reduced['elapsed_ms']:.2f} ms</summary><ol>",
            ]
        )
        for step in reduced["attempts"]:
            removed = ", ".join(str(i + 1) for i in step["removed"])
            html.append(
                f"<li>试删 {removed} · {step['reason']} · 剩余 {step['remaining']} "
                f"· {step['elapsed_ms']:.2f} ms</li>"
            )
        html.append("</ol></details>")
    html.extend(
        [
            "<details open><summary>完整输入与首轮输出</summary>",
            _inputs(units),
            _views(original),
            "</details><h2>原始旁路通道</h2><section>",
        ]
    )
    for side, raw in (("A", logs.a), ("B", logs.b)):
        html.append(
            f"<article><strong>{side} · stderr {len(raw.stderr)} B · exit "
            f"{raw.exit_code}</strong>{_show(raw.stderr)}</article>"
        )
    html.append("</section></div></body></html>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(html), encoding="utf-8", newline="\n")
