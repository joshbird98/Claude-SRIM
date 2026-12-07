"""The performance recorder: steps, freezes and the report file."""

import json
import time


def test_steps_freezes_and_report(tmp_path):
    from strata import diagnostics as D

    with D.span("test: a step", n=3):
        time.sleep(0.02)
    D.mark("gui: window shown")
    D.start_watchdog()
    D.beat()
    t_end = time.time() + 0.8
    while time.time() < t_end:  # busy, as a slow redraw would be: no heartbeat for 0.8 s
        sum(i * i for i in range(2000))
    D.beat()
    fz = []
    for _ in range(100):  # the watchdog closes the freeze when it sees the next heartbeat
        fz += D.take_new_freezes()
        if fz:
            break
        time.sleep(0.02)
        D.beat()
    assert fz, "the freeze was not noticed"
    f = max(fz, key=lambda x: x["s"])
    assert 0.5 < f["s"] < 3
    assert "test_steps_freezes_and_report" in json.dumps(f["stacks"])  # where the window's thread was
    assert D.freeze_line(f).startswith("The window did not respond for")

    out = D.write_report(tmp_path / "report.txt")
    text = out.read_text(encoding="utf-8")
    assert "STRATA performance report" in text and "test: a step" in text and "#1  at" in text
    raw = json.loads(text.rsplit("\n", 2)[-2])  # the last line is the raw data
    assert raw["system"]["strata"] and any(s[2] == "test: a step" for s in raw["spans"])


def test_reports_folder_can_be_moved(tmp_path, monkeypatch):
    from strata import diagnostics as D

    monkeypatch.setenv("STRATA_REPORTS_DIR", str(tmp_path / "r"))
    p = D.write_report()
    assert p.parent == tmp_path / "r" and p.name.startswith("strata-performance-") and p.suffix == ".txt"


def test_import_timing(monkeypatch):
    import builtins
    import sys

    from strata import diagnostics as D

    old = builtins.__import__
    monkeypatch.setattr(D, "IMPORT_MIN_S", 0.0)
    try:
        builtins.__import__ = D._timed_import
        sys.modules.pop("wave", None)
        import wave  # noqa: F401  (a small standard module)
    finally:
        builtins.__import__ = old
    rec = [r for r in D._imports if r[3] == "wave"]
    assert rec and rec[-1][1] >= rec[-1][2] >= 0  # total >= self
