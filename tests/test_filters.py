"""Development-only filter contracts. No evaluation or real-world samples are loaded."""

import re
import sys
from pathlib import Path

import pytest

from cutwitness.filters import NAMES, FilterError, SubprocessFilter, get_filter, reread
from cutwitness.tokens import count


def test_identity_and_literal_grep() -> None:
    raw = '  {"status":"ok","note":"eRrOr rate"}\r\nfailed\nERROR two'
    assert get_filter("identity", budget=1).run(raw).stdout == raw.encode()
    assert get_filter("error_grep").run(raw).stdout == raw.replace("failed\n", "").encode()


@pytest.mark.parametrize("name", NAMES)
def test_determinism(name: str) -> None:
    f = get_filter(name)
    raw = "".join(f"worker={n} source=文件 HTTP/200\n" for n in range(100))
    view = f.run(raw, "worker=90")
    assert view.visible() == f.run(raw, "worker=90").visible()
    assert view.stderr == b"" and view.exit_code == 0 and view.elapsed_ms >= 0
    assert f.run("").stdout == b""


@pytest.mark.parametrize("name", ["head_tail", "context_mode_ref", "field_aware_v1"])
@pytest.mark.parametrize("budget", [1, 12, 31, 384])
def test_bounded_utf8(name: str, budget: int) -> None:
    text = ("工作单元 👩🏽‍💻 finished\n" + "收到" * 22 + "\r\n") * 40
    rendered = get_filter(name, budget).run(text).stdout.decode("utf-8")
    assert count(rendered) <= budget
    assert "\ufffd" not in rendered


def test_head_tail_includes_marker_and_both_edges() -> None:
    raw = "first\n" + ("middle " * 100) + "\nlast"
    out = get_filter("head_tail", 32).run(raw).text()
    assert out.startswith("first") and "[...]" in out and out.endswith("last")
    assert count(out) <= 32


def test_rtk_loses_ownership_while_field_aware_separates_subjects() -> None:
    a = "WARN worker=1002 queue slow\n" + "ERROR worker=1001 timeout\n" * 40
    b = a.removesuffix("ERROR worker=1001 timeout\n") + "ERROR worker=1002 timeout\n"
    rtk = get_filter("rtk_log_ref")
    assert rtk.run(a).visible() == rtk.run(b).visible()
    assert "[×40] ERROR worker=1001 timeout" in rtk.run(b).text()
    fields = get_filter("field_aware_v1")
    assert fields.run(a).visible() != fields.run(b).visible()
    assert "[×39] ERROR worker=1001 timeout" in fields.run(b).text()
    assert "ERROR worker=1002 timeout" in fields.run(b).text()


def test_rtk_masks_and_no_expansion() -> None:
    rtk = get_filter("rtk-log-ref")
    assert rtk.run("ERROR").text() == "ERROR"
    raw = "".join(
        f"2026-01-01 11:00:{i:02d} ERROR /tmp/key{i}/app.log id={4000 + i} ptr=0xa{i}\n"
        for i in range(10)
    )
    output = rtk.run(raw).text()
    assert "[×10]" in output and "/tmp/key0/" in output
    assert count(output) <= count(raw)


def test_context_binds_handle_to_raw_input_and_keeps_ranked_chunk() -> None:
    raw = "start\n" * 80 + "owner needle\n" + "end\n" * 80
    f = get_filter("context_mode_ref", 64)
    one, two = [f.run(c + "\n" + raw, "needle").text() for c in ("11", "22")]
    assert "owner needle" in one
    assert one != two and one.splitlines()[1:] == two.splitlines()[1:]
    assert re.fullmatch(r"\[\[cw:[0-9a-f]{16}\]\]", one.splitlines()[0])
    assert f.run("short").text() == "short"


def test_read_from_source_not_preview() -> None:
    raw = "noise\n" * 300 + "needle value=red\n" + "noise\n" * 300
    assert "needle" not in get_filter("head_tail").run(raw).text()
    out = reread(raw, "needle", 20)
    assert "needle value=red" in out and count(out) <= 20
    assert reread("raw\n", "q") == "raw\n"
    with pytest.raises(ValueError):
        reread(raw, "needle", 129)


def test_field_aware_retains_transition_order_and_structured_status() -> None:
    f = get_filter("field_aware_v1")
    rows = [
        "job=x result=FAIL runner=11",
        "job=x result=FAIL runner=22",
        "job=y result=PASS runner=11",
        "job=x result=PASS runner=33",
        "job=x result=FAIL runner=44",
    ]
    assert f.run("\n".join(rows)).text().splitlines() == [
        "[×2] job=x result=FAIL",
        "job=y result=PASS",
        "job=x result=PASS",
        "job=x result=FAIL",
    ]
    js = '{"task":"compile","status":"okay","note":"error message"}'
    assert f.run(js, "compile status").text() == '{"task":"compile","status":"okay"}'
    assert "error message" in f.run(js, "which note").text()
    assert f.run("{malformed").text() == "{malformed"


def test_field_aware_preserves_path_identity_and_transition_boundaries() -> None:
    f = get_filter("field_aware_v1", budget=40)
    paths = ["diff a/src/util.py b/src/util.py", "diff a/tests/util.py b/tests/util.py"]
    assert f.run("\n".join(paths)).text().splitlines() == paths
    body = ["stage=test running", "stage=test pending"] * 100
    text = "\n".join(["stage=test started", *body, "stage=test passed"])
    out = f.run(text).text()
    assert "stage=test started" in out and "stage=test passed" in out
    assert count(out) <= 40


def test_black_box_preserves_bytes_and_ordinary_nonzero(tmp_path: Path) -> None:
    script = tmp_path / "echo bytes.py"
    script.write_text(
        "import sys\n"
        "sys.stdout.buffer.write(sys.stdin.buffer.read() + b'\\xff')\n"
        "sys.stderr.buffer.write(sys.argv[1].encode() + b'\\r\\n')\n"
        "sys.exit(7)\n",
        encoding="utf-8",
    )
    command = f'"{sys.executable}" "{script}" "two words"'
    view = SubprocessFilter(command).run("中文\r\n", "not forwarded")
    assert view.visible() == ("中文\r\n".encode() + b"\xff", b"two words\r\n", 7)
    assert view.elapsed_ms > 0


def test_black_box_errors_are_not_observations() -> None:
    with pytest.raises(FilterError, match="timed out"):
        SubprocessFilter(f'"{sys.executable}" -c "import time; time.sleep(5)"', 0.05).run("")
    with pytest.raises(FilterError, match="Cannot start"):
        SubprocessFilter("cutwitness-nonexistent-binary-for-unit-test").run("")
    with pytest.raises(ValueError):
        SubprocessFilter("  ")
    with pytest.raises(ValueError):
        SubprocessFilter("unused", timeout=float("nan"))
    with pytest.raises(ValueError):
        get_filter("not-a-filter")
    with pytest.raises(ValueError):
        get_filter("head_tail", 0)
