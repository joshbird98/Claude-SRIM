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


def test_session_logs_become_crash_and_hang_records(tmp_path, monkeypatch):
    from strata import diagnostics as D

    monkeypatch.setenv("STRATA_REPORTS_DIR", str(tmp_path))
    monkeypatch.setattr(D, "_previous_crashes", [])
    monkeypatch.setattr(D, "_pid_alive", lambda pid: False)  # their programs have ended
    (tmp_path / "strata-session-11.log").write_text("STRATA session log\n[ 1 s] run: simulate\nFatal Python error\n")
    (tmp_path / "strata-session-12.log").write_text("STRATA session log\n[ 1 s] session ended cleanly\n")
    (tmp_path / "strata-session-13.log").write_text("STRATA session log\nTimeout (0:00:06)!\n[ 9 s] session ended cleanly\n")
    try:
        D.start_session_log()
        D.mark("gui: window shown")
        names = sorted(p.name for p in tmp_path.iterdir())
        assert len(D.previous_crashes()) == 1 and D.previous_crashes()[0].name.startswith("strata-crash-")
        assert any(n.startswith("strata-hang-") for n in names) and "strata-session-12.log" not in names
        mine = tmp_path / f"strata-session-{__import__('os').getpid()}.log"
        assert "gui: window shown" in mine.read_text(encoding="utf-8")
    finally:
        D.end_session_log()
        import faulthandler
        import sys

        faulthandler.enable(file=sys.stderr)  # as pytest had it
    assert "session ended cleanly" in mine.read_text(encoding="utf-8")


def test_idle_watchdog_never_touches_frames(monkeypatch):
    """Frames keep their local variables alive (a QPainter kept past its paintEvent is a crash on Windows),
    so the watchdog only looks at them when the window is actually stuck."""
    import sys
    import time

    from strata import diagnostics as D

    calls = []
    real = sys._current_frames
    monkeypatch.setattr(sys, "_current_frames", lambda: calls.append(1) or real())
    s = D._Sampler()
    s.full = False
    s.me, s.main, s.last = 0, 0, time.perf_counter()
    D.beat()
    s._tick()
    assert not calls  # answering window, not recording: nothing touched
    monkeypatch.setattr(D, "_beat", [time.perf_counter() - 2.0])  # stuck for 2 s
    s.last = time.perf_counter()
    s._tick()
    assert calls and s.freeze is not None


def test_starts_with_recording_on(tmp_path):
    """STRATA_PROFILE=1 switches recording on while the module is being imported."""
    import os
    import subprocess
    import sys

    env = dict(os.environ, STRATA_PROFILE="1", STRATA_REPORTS_DIR=str(tmp_path))
    code = ("from strata import diagnostics as D; import json; D.start_session_log(); "
            "assert D.recording; D.mark('gui: window shown'); p = D.write_report(); D.end_session_log(); "
            "print(p)")
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    report = open(out.stdout.strip().splitlines()[-1], encoding="utf-8").read()
    assert "recording: every thread sampled" in report and "Session log" in report and "Imports" in report
