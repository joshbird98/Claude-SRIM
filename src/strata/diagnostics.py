"""Where STRATA spends its time: steps, freezes and a performance report.

Two levels:

* Always on, and cheap: named steps (``with span("save: library"):``) and marks go into a
  ring buffer, and a watchdog notices when the window stops responding and notes where the
  code was. The desktop app writes a line to its Log page for every freeze.
* Recording (``strata gui --profile``, or STRATA_PROFILE=1 in the environment): a sampling
  thread also notes where every thread is every few milliseconds, every import is timed,
  and :func:`write_report` writes one text file to share.

This module uses only the standard library, so ``strata/__init__.py`` imports it first and
the import timings start before anything heavy is loaded.
"""

from __future__ import annotations

import builtins
import collections
import functools
import json
import os
import platform
import sys
import threading
import time

T0 = time.perf_counter()  # when STRATA's own code started (this module is imported first)
_WALL0 = time.time()
recording = os.environ.get("STRATA_PROFILE", "").strip() not in ("", "0")
SAMPLE_S = float(os.environ.get("STRATA_PROFILE_INTERVAL", "0.01") or 0.01)
FREEZE_S = 0.25  # the window counts as frozen when it has not answered for this long

events = collections.deque(maxlen=50000)  # (t, kind, name, thread, duration, fields)
_open = {}  # thread id -> [(name, t0)], the steps running now
_freezes = []  # finished freezes (dicts)
_new_freezes = collections.deque(maxlen=200)
_gil_waits = []  # times the sampler itself could not run (something held Python's lock)
_profile = {}  # thread name -> {stack of frame ids: seconds}
_fid = {}  # (file, function, line) -> frame id: stacks are kept as small tuples of ints
_flist = []
_imports = []  # (t, seconds, self seconds, module, thread)
_extra = {}  # facts the app adds (screen, library folder...)
_beat = [0.0]  # perf_counter of the last heartbeat from the window's thread (0 = no heartbeat yet)
_sampler = None


def now() -> float:
    """Seconds since STRATA's code started."""
    return time.perf_counter() - T0


_log_file = None  # this session's log (see start_session_log)


def log(line: str):
    """A line in this session's log: written at once, so it is there even if STRATA crashes."""
    f = _log_file
    if f is not None:
        try:
            f.write(f"[{now():9.2f} s] {line}\n")
        except Exception:
            pass


def mark(name: str, **fields):
    events.append((now(), "mark", name, threading.current_thread().name, 0.0, fields or None))
    log(name + (f" {fields}" if fields else ""))


class span:
    """Time a step: ``with span("write: xlsx"):`` or ``@span("results: show")``."""

    __slots__ = ("name", "fields", "t")

    def __init__(self, name: str, **fields):
        self.name = name
        self.fields = fields or None

    def __enter__(self):
        self.t = time.perf_counter()
        _open.setdefault(threading.get_ident(), []).append((self.name, self.t))
        return self

    def __exit__(self, *exc):
        dt = time.perf_counter() - self.t
        st = _open.get(threading.get_ident())
        if st:
            st.pop()
        events.append((self.t - T0, "span", self.name, threading.current_thread().name, dt, self.fields))
        if dt >= 0.5:
            log(f"{self.name} took {dt:.2f} s [{threading.current_thread().name}]" + (f" {self.fields}" if self.fields else ""))
        return False

    def __call__(self, f):
        name, fields = self.name, self.fields or {}

        @functools.wraps(f)
        def timed(*a, **k):
            with span(name, **fields):
                return f(*a, **k)

        return timed


def note(key: str, value):
    """A fact for the report (screen size, library folder, ...)."""
    _extra[key] = value


# ---------------------------------------------------------------------- the watchdog / sampler
def beat():
    """Called by a timer in the window's thread: the window is answering."""
    _beat[0] = time.perf_counter()


def stop_watching():
    """The window is closing: no heartbeat from now on is not a freeze."""
    _beat[0] = 0.0
    if _sampler is not None:
        _sampler.freeze = None


def start_watchdog():
    """Start watching for freezes (and, when recording, sampling every thread)."""
    global _sampler
    if _sampler is None:
        _sampler = _Sampler()
        _sampler.start()


def take_new_freezes() -> list:
    out = []
    while _new_freezes:
        out.append(_new_freezes.popleft())
    return out


def _short(path: str) -> str:
    p = path.replace("\\", "/")
    for key in ("/site-packages/", "/dist-packages/"):
        if key in p:
            return p.split(key, 1)[1]
    i = p.rfind("/strata/")
    if i >= 0:
        return p[i + 1:]
    i = p.rfind("/lib/python")
    if i >= 0:
        return p[i + 5:]
    return p if p.startswith("<") else p.rsplit("/", 1)[-1]


def _stack(frame, depth=48) -> tuple:
    out = []
    while frame is not None and len(out) < depth:
        co = frame.f_code
        out.append((co.co_filename, co.co_name, frame.f_lineno))
        frame = frame.f_back
    return tuple(reversed(out))  # outermost first


def _intern(st: tuple) -> tuple:
    out = []
    for fr in st:
        i = _fid.get(fr)
        if i is None:
            i = _fid[fr] = len(_flist)
            _flist.append(fr)
        out.append(i)
    return tuple(out)


def _label(fr) -> str:
    return f"{_short(fr[0])}:{fr[2]} {fr[1]}"


def run_event_loop(app) -> int:
    """Run Qt's event loop. While it waits for events, this is the top Python frame of the window's
    thread, which is how the sampler tells waiting from working."""
    mark("gui: event loop running")
    return app.exec()


def _idle(stack: tuple) -> bool:
    """The window's thread is waiting in Qt's event loop, not running Python."""
    return not stack or (stack[-1][1] == "run_event_loop" and stack[-1][0] == __file__)


def _thread_name(name: str) -> str:
    """'strata-sim_3' -> 'strata-sim', 'ThreadPoolExecutor-2_0' -> 'ThreadPoolExecutor'."""
    import re

    return re.sub(r"(-\d+)?(_\d+)?$", "", name) or name


class _Sampler(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name="strata-diagnostics")
        self.full = recording
        self.interval = SAMPLE_S if recording else 0.05
        self.freeze = None

    def run(self):
        self.me = threading.get_ident()
        self.main = threading.main_thread().ident
        self.last = time.perf_counter()
        while True:
            time.sleep(self.interval if (self.full or self.freeze is None) else 0.02)
            try:
                self._tick()
            except Exception:  # never let a sampling hiccup end the watching
                self.freeze = None

    def _tick(self):
        me, main = self.me, self.main
        t = time.perf_counter()
        gap, self.last = t - self.last, t
        if gap > 30:  # the computer was asleep (or the process suspended): not a freeze
            self.freeze = None
            _beat[0] = time.perf_counter() if _beat[0] else 0.0
            return
        stalled = _beat[0] > 0 and t - _beat[0] > FREEZE_S
        held = gap > max(0.1, 25 * self.interval)  # this thread could not run: Python's lock was held
        if not (self.full or stalled or held or self.freeze is not None):
            return  # nothing to look at, so no thread's frames are touched
        names = {th.ident: _thread_name(th.name) for th in threading.enumerate()}  # first: it may wait for a lock
        frames = sys._current_frames()
        stacks = {tid: _stack(f) for tid, f in frames.items() if tid != me}
        # No frame may outlive this line: a frame keeps its local variables alive, and a QPainter kept past
        # its paintEvent made Qt paint with an active painter (which can crash on Windows).
        del frames
        if self.full:
            for tid, st in stacks.items():
                prof = _profile.setdefault(names.get(tid, str(tid)), {})
                key = _intern(st)
                prof[key] = prof.get(key, 0.0) + gap
        if held:
            tops = {names.get(tid, str(tid)): [_label(fr) for fr in st[-6:]] for tid, st in stacks.items()}
            _gil_waits.append({"t": round(t - T0 - gap, 3), "s": round(gap, 3), "threads": tops})
        if stalled:
            if self.freeze is None:
                self.freeze = {"t": _beat[0] - T0, "samples": {}, "others": {}, "steps": _steps_now(names)}
            fz = self.freeze
            st = stacks.get(main, ()) if stacks else ()
            fz["samples"][st] = fz["samples"].get(st, 0.0) + gap
            for tid, ost in (stacks or {}).items():
                if tid != main:
                    nm = names.get(tid, str(tid))
                    key = tuple(_label(fr) for fr in ost[-5:])
                    d = fz["others"].setdefault(nm, {})
                    d[key] = d.get(key, 0.0) + gap
        elif self.freeze is not None:
            fz, self.freeze = self.freeze, None
            fz["s"] = max(0.0, (_beat[0] - T0) - fz["t"])
            if fz["s"] >= FREEZE_S:
                fz = _finish_freeze(fz)
                _freezes.append(fz)
                _new_freezes.append(fz)
                if fz["s"] >= 0.5:
                    log(freeze_line(fz))
                    for stk in fz.get("stacks", [])[:1]:
                        for fr in stk["frames"][-8:]:
                            log(f"    {fr}")


def _steps_now(names=None) -> dict:
    out = {}
    t = time.perf_counter()
    for tid, st in list(_open.items()):
        if st:
            nm = (names or {}).get(tid, str(tid))
            out[nm] = [f"{n} ({t - t0:.2f} s so far)" for n, t0 in list(st)]
    return out


def _finish_freeze(fz: dict) -> dict:
    total = sum(fz["samples"].values()) or 1.0
    busy = {st: w for st, w in fz["samples"].items() if not _idle(st)}
    funcs = collections.Counter()
    for st, w in busy.items():
        seen = set()
        for fr in st:
            k = (_short(fr[0]), fr[1])
            if k not in seen:
                seen.add(k)
                funcs[k] += w
    top_stacks = sorted(busy.items(), key=lambda kv: -kv[1])[:3]
    idle_share = 1 - sum(busy.values()) / total
    where = ""
    if top_stacks:
        st = top_stacks[0][0]
        mine = [fr for fr in st if _short(fr[0]).startswith("strata/") and fr[0] != __file__]
        fr = mine[-1] if mine else (st[-1] if st else None)
        if fr is not None:
            where = f"{_short(fr[0])}:{fr[2]} {fr[1]}"
            if st and st[-1] is not fr:
                where += f" (in {_short(st[-1][0])} {st[-1][1]})"
    return {
        "t": round(fz["t"], 3), "s": round(fz["s"], 3),
        "idle_share": round(idle_share, 3),
        "where": where,
        "functions": [(f"{f} {fn}", round(wt / total, 3)) for (f, fn), wt in funcs.most_common(12)],
        "steps": fz["steps"],
        "stacks": [{"share": round(w / total, 3), "frames": [_label(fr) for fr in st[-14:]]} for st, w in top_stacks],
        "others": {nm: [{"share": round(w / total, 3), "frames": list(k)}
                        for k, w in sorted(d.items(), key=lambda kv: -kv[1])[:2]]
                   for nm, d in fz["others"].items()},
    }


def freeze_line(fz: dict) -> str:
    """One line for the Log page."""
    if fz.get("idle_share", 0) > 0.6:
        why = "waiting for a busy background thread"
        for nm, lst in fz.get("others", {}).items():
            if lst and lst[0]["frames"]:
                why += f" ({nm}: {lst[0]['frames'][-1]})"
                break
    else:
        why = f"busy in {fz.get('where') or 'Qt'}"
    return f"The window did not respond for {fz['s']:.1f} s, {why}"


# ---------------------------------------------------------------------- import timing (recording only)
_orig_import = builtins.__import__
_imp = threading.local()
IMPORT_MIN_S = 0.002  # imports quicker than this are not listed


def _timed_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level == 0 and not fromlist and name in sys.modules:
        return _orig_import(name, globals, locals, fromlist, level)
    st = getattr(_imp, "stack", None)
    if st is None:
        st = _imp.stack = []
    t = time.perf_counter()
    st.append(0.0)
    try:
        return _orig_import(name, globals, locals, fromlist, level)
    finally:
        dt = time.perf_counter() - t
        child = st.pop()
        if st:
            st[-1] += dt
        if dt > IMPORT_MIN_S:
            full = name
            if level and globals:
                pkg = globals.get("__package__") or ""
                base = pkg.rsplit(".", level - 1)[0] if level > 1 else pkg
                full = f"{base}.{name}" if name else base
            _imports.append((t - T0, dt, dt - child, full, threading.current_thread().name))


def start_recording():
    global recording
    recording = True
    if builtins.__import__ is not _timed_import:
        builtins.__import__ = _timed_import
    mark("diagnostics: recording")


if recording:
    start_recording()


# ---------------------------------------------------------------------- facts about this computer
def process_started_s_ago() -> float | None:
    """Seconds between the process starting (Python itself) and STRATA's code starting."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            k = ctypes.windll.kernel32
            ft = [wintypes.FILETIME() for _ in range(4)]
            k.GetCurrentProcess.restype = wintypes.HANDLE
            k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
            k.GetProcessTimes.restype = wintypes.BOOL
            if not k.GetProcessTimes(k.GetCurrentProcess(), *[ctypes.byref(f) for f in ft]):
                return None
            c = (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
            start = c / 1e7 - 11644473600.0
        elif sys.platform.startswith("linux"):
            with open("/proc/self/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            ticks = int(fields[19])
            with open("/proc/stat") as f:
                btime = next(int(ln.split()[1]) for ln in f if ln.startswith("btime"))
            start = btime + ticks / os.sysconf("SC_CLK_TCK")
        else:
            return None
        d = _WALL0 - start
        return d if 0 <= d < 600 else None
    except Exception:
        return None


def _cpu_name() -> str:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        if sys.platform.startswith("linux"):
            with open("/proc/cpuinfo") as f:
                for ln in f:
                    if ln.startswith("model name"):
                        return ln.split(":", 1)[1].strip()
    except Exception:
        pass
    return platform.processor() or platform.machine()


def memory_info() -> tuple:
    """(total, available) physical memory in bytes; either may be None where it cannot be read."""
    total = avail = None
    try:
        if sys.platform == "win32":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MS)]
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return int(m.ullTotalPhys), int(m.ullAvailPhys)
        if sys.platform.startswith("linux"):
            info = {}
            with open("/proc/meminfo") as f:
                for line in f:
                    k, _, v = line.partition(":")
                    info[k] = int(v.split()[0]) * 1024
            return info.get("MemTotal"), info.get("MemAvailable")
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")  # macOS and other Unixes
    except Exception:
        pass
    return total, avail


def _ram_gb() -> float | None:
    total, _ = memory_info()
    return total / 2**30 if total else None


def system_info() -> dict:
    from importlib import metadata

    from . import __version__

    vers = {}
    for pkg in ("PySide6", "pyqtgraph", "numpy", "numba", "llvmlite", "pydantic", "xlsxwriter", "h5py"):
        try:
            vers[pkg] = metadata.version(pkg)
        except Exception:
            vers[pkg] = "-"
    info = {
        "strata": __version__,
        "python": sys.version.split()[0] + f" ({platform.python_implementation()}, {platform.architecture()[0]})",
        "executable": sys.executable,
        "os": platform.platform(),
        "cpu": _cpu_name(),
        "logical_cpus": os.cpu_count(),
        "ram_gb": round(_ram_gb() or 0, 1) or None,
        "packages": vers,
        "strata_folder": os.path.dirname(os.path.abspath(__file__)),
        "recording": recording,
        "sample_interval_ms": round(SAMPLE_S * 1000, 1),
    }
    info.update(_extra)
    return info


# ---------------------------------------------------------------------- the report
def reports_dir():
    from pathlib import Path

    env = os.environ.get("STRATA_REPORTS_DIR")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home())
        return Path(base) / "STRATA" / "Performance reports"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "strata" / "performance-reports"


def _fmt_s(s: float) -> str:
    return f"{s * 1000:,.0f} ms" if s < 10 else f"{s:,.1f} s"


def _span_rows():
    return [e for e in list(events) if e[1] == "span"]


_MARK_LABELS = {"engine: ready": "simulation engine ready", "charts: ready": "chart library loaded",
                "estimate: first shown": "first estimate on screen", "gui: main()": "desktop app starting"}


def report_text() -> str:
    """The performance report: what a person reads first, then the raw data as JSON."""
    started = process_started_s_ago()
    off = started or 0.0
    info = system_info()
    evs = list(events)
    lines = []
    w = lines.append
    w("STRATA performance report")
    w("=" * 25)
    w(f"Written {time.strftime('%Y-%m-%d %H:%M')} after {now():,.0f} s of use"
      f"{' (recording: every thread sampled every %.0f ms)' % (SAMPLE_S * 1000) if recording else ''}.")
    w("")
    for k in ("strata", "python", "os", "cpu", "logical_cpus", "ram_gb", "screen", "library_folder", "install"):
        if info.get(k) not in (None, ""):
            w(f"{k.replace('_', ' ').capitalize():16s} {info[k]}")
    w("Packages         " + ", ".join(f"{k} {v}" for k, v in info["packages"].items()))
    w("")

    # start-up
    w("Start-up (from the moment Windows started Python)" if sys.platform == "win32" else "Start-up (from process start)")
    w("-" * 50)
    if started is not None:
        w(f"{_fmt_s(0):>10}  Python starts")
        w(f"{_fmt_s(off):>10}  STRATA's code starts (Python and its site packages took {_fmt_s(off)})")
    for t, kind, name, th, dt, fields in evs:
        if kind == "mark" and (name.startswith(("gui:", "engine:", "estimate:", "charts:")) or "first" in name):
            if t > 120:
                break
            label = _MARK_LABELS.get(name, name[5:] if name.startswith("gui: ") else name)
            w(f"{_fmt_s(t + off):>10}  {label}" + (f"  {fields}" if fields else ""))
    w("")

    # freezes
    fz = sorted(_freezes, key=lambda f: -f["s"])
    w(f"Freezes: the window did not respond for {FREEZE_S:.2f} s or more ({len(fz)} in total)")
    w("-" * 60)
    if not fz:
        w("None.")
    for i, f in enumerate(fz[:15], 1):
        w(f"#{i}  at {f['t'] + off:,.1f} s, for {_fmt_s(f['s'])}: {freeze_line(f)[len('The window did not respond for '):]}")
        for nm, steps in f.get("steps", {}).items():
            w(f"      steps running ({nm}): " + " > ".join(steps))
        for stk in f.get("stacks", [])[:2]:
            w(f"      {stk['share']:.0%} of the time in:")
            for fr in stk["frames"][-8:]:
                w(f"          {fr}")
        for nm, lst in list(f.get("others", {}).items())[:4]:
            if lst:
                w(f"      meanwhile {nm}: {lst[0]['frames'][-1] if lst[0]['frames'] else '?'}")
    w("")

    if _gil_waits:
        w("Moments when no other Python thread could run (one thread kept Python's lock)")
        w("-" * 75)
        for g in sorted(_gil_waits, key=lambda g: -g["s"])[:10]:
            w(f"  at {g['t'] + off:,.1f} s, {_fmt_s(g['s'])}:")
            for nm, frs in list(g["threads"].items())[:4]:
                w(f"      {nm}: {frs[-1] if frs else '?'}")
        w("")

    # steps
    spans = _span_rows()
    agg = collections.OrderedDict()
    for t, _, name, th, dt, _f in spans:
        a = agg.setdefault(name, [0, 0.0, 0.0, set()])
        a[0] += 1
        a[1] += dt
        a[2] = max(a[2], dt)
        a[3].add(th)
    w("Steps (total, longest, how many)")
    w("-" * 32)
    for name, (n, tot, mx, ths) in sorted(agg.items(), key=lambda kv: -kv[1][1])[:40]:
        w(f"  {_fmt_s(tot):>10} {_fmt_s(mx):>10} {n:6d}  {name}   [{', '.join(sorted(ths))}]")
    w("")

    # runs
    runs = [e for e in spans if e[2] == "run: simulate"]
    if runs:
        w("Runs")
        w("-" * 4)
        starts = sorted(r[0] for r in runs) + [float("inf")]
        for t, _, name, th, dt, f in sorted(runs):
            nxt = min(x for x in starts if x > t)
            w(f"  at {t + off:,.1f} s: {f or ''} simulated in {_fmt_s(dt)}")
            rows = [(t2, f"{_fmt_s(dt2):>9}  {n2} [{th2}]") for t2, _, n2, th2, dt2, f2 in spans
                    if t <= t2 < min(nxt, t + 300) and n2 != "run: simulate"
                    and n2.startswith(("run:", "save:", "write:", "results:", "library:"))]
            rows += [(t2, f"{'':>9}  {n2}") for t2, kind, n2, th2, dt2, f2 in evs
                     if kind == "mark" and t <= t2 < min(nxt, t + 300) and n2.startswith(("run:", "results:"))]
            for t2, txt in sorted(rows):
                w(f"      +{t2 - t:7.2f} s  {txt}")
        w("")

    # sampled profile
    if _profile:
        w("Where the time went (sampled; 'busy' leaves out time spent waiting)")
        w("-" * 66)
        for tname, iprof in sorted(_profile.items(), key=lambda kv: -sum(kv[1].values())):
            prof = {tuple(_flist[i] for i in key): s for key, s in iprof.items()}
            busy = {st: s for st, s in prof.items() if not (tname == "MainThread" and _idle(st)) and not _waiting(st)}
            tot = sum(busy.values())
            if tot < 0.05:
                continue
            incl, selfc = collections.Counter(), collections.Counter()
            for st, s in busy.items():
                seen = set()
                for fr in st:
                    k = f"{_short(fr[0])} {fr[1]}"
                    if k not in seen:
                        seen.add(k)
                        incl[k] += s
                if st:
                    selfc[f"{_short(st[-1][0])} {st[-1][1]}"] += s
            w(f"  {tname}: busy {_fmt_s(tot)}")
            for k, s in incl.most_common(22):
                w(f"      {_fmt_s(s):>9} {s / tot:5.0%}  (self {_fmt_s(selfc.get(k, 0.0))})  {k}")
        w("")

    if _imports:
        w("Imports (slowest first; self = not counting what they import in turn)")
        w("-" * 66)
        by_pkg = collections.Counter()
        for t, dt, selfdt, mod, th in _imports:
            by_pkg[mod.split(".")[0]] += selfdt
        w("  by package: " + ", ".join(f"{p} {_fmt_s(s)}" for p, s in by_pkg.most_common(12)))
        for t, dt, selfdt, mod, th in sorted(_imports, key=lambda r: -r[1])[:30]:
            w(f"  {_fmt_s(dt):>9} (self {_fmt_s(selfdt):>8}) at {t + off:6.2f} s  {mod}  [{th}]")
        w("")

    raw = {
        "system": info, "process_started_s_before_strata": started,
        "marks": [(round(t, 4), n, th, f) for t, k, n, th, d, f in evs if k == "mark"],
        "spans": [(round(t, 4), round(d, 4), n, th, f) for t, k, n, th, d, f in evs if k == "span"][-5000:],
        "freezes": fz[:50], "gil_waits": sorted(_gil_waits, key=lambda g: -g["s"])[:50],
        "imports": [(round(t, 4), round(d, 4), round(s, 4), m, th) for t, d, s, m, th in _imports][:2000],
        "profile": {tn: [(round(s, 4), [_label(_flist[i]) for i in key[-30:]])
                         for key, s in sorted(prof.items(), key=lambda kv: -kv[1])[:300]]
                    for tn, prof in _profile.items()},
    }
    if _log_file is not None:
        try:
            _log_file.flush()
            text = open(_log_file.name, encoding="utf-8", errors="replace").read()
            w("Session log (what happened, in order; long freezes with every thread's stack)")
            w("-" * 79)
            w(text[-200_000:].rstrip())
            w("")
        except Exception:
            pass
    w("Raw data for a closer look")
    w("-" * 26)
    w(json.dumps(raw, default=str, separators=(",", ":")))
    return "\n".join(lines) + "\n"


def _waiting(st: tuple) -> bool:
    """A thread blocked on a lock, a queue or sleep (not using the CPU)."""
    if not st:
        return True
    fn = st[-1][1]
    return fn in ("wait", "_wait_for_tstate_lock", "get", "sleep", "select", "_worker", "acquire", "join") \
        or st[-1][0].endswith(("threading.py", "queue.py", "selectors.py"))


_report_path = None


def write_report(path=None):
    """Write the report; returns its path. While recording, one file per session, rewritten each time."""
    global _report_path
    from pathlib import Path

    if path is None:
        if _report_path is None or not recording:
            d = reports_dir()
            d.mkdir(parents=True, exist_ok=True)
            _report_path = d / f"strata-performance-{time.strftime('%Y-%m-%d_%H%M%S')}.txt"
        path = _report_path
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(report_text(), encoding="utf-8")
    os.replace(tmp, path)  # a crash while writing never leaves half a report
    log(f"performance report written: {path}")
    return path


# ---------------------------------------------------------------------- the session log (survives crashes)
_previous_crashes = []
HANG_DUMP_S = 6.0  # Windows says "Not responding" after 5 s


def _pid_alive(pid: int) -> bool:
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            k = ctypes.windll.kernel32
            k.OpenProcess.restype = wintypes.HANDLE
            k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return False
            code = wintypes.DWORD()
            k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            k.CloseHandle(h)
            return bool(ok) and code.value == 259  # STILL_ACTIVE
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def start_session_log():
    """Open this session's log. If STRATA then crashes, faulthandler writes every thread's Python stack
    into it; a log left by an earlier session that did not end cleanly is kept as a crash record."""
    global _log_file
    import faulthandler
    import re

    try:
        d = reports_dir()
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("strata-session-*.log"):
            m = re.search(r"-(\d+)\.log$", old.name)
            if m and int(m.group(1)) != os.getpid() and _pid_alive(int(m.group(1))):
                continue  # another STRATA that is still open
            try:
                text = old.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            when = time.strftime('%Y-%m-%d_%H%M%S', time.localtime(old.stat().st_mtime))
            if "session ended cleanly" in text[-300:]:
                if "Timeout (" in text:  # it froze for a while (faulthandler wrote the stacks), then recovered
                    os.replace(old, d / f"strata-hang-{when}.txt")
                else:
                    old.unlink(missing_ok=True)
                continue
            keep = d / f"strata-crash-{when}.txt"
            try:
                os.replace(old, keep)
                _previous_crashes.append(keep)
            except OSError:
                pass
        _log_file = open(d / f"strata-session-{os.getpid()}.log", "w", encoding="utf-8", buffering=1)
        _log_file.write(f"STRATA session log: started {time.strftime('%Y-%m-%d %H:%M:%S')}, pid {os.getpid()}, "
                        f"recording {'on' if recording else 'off'}, Python {sys.version.split()[0]}, "
                        f"{platform.platform()}\n")
        faulthandler.enable(file=_log_file, all_threads=True)
        _hook_thread_exceptions()
    except Exception:
        _log_file = None


def _hook_thread_exceptions():
    import traceback

    old = getattr(threading, "excepthook", None)

    def hook(args):
        log(f"error in thread {getattr(args.thread, 'name', '?')}:\n" + "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
        if old is not None:
            old(args)

    threading.excepthook = hook


def log_exception(exc_type, value, tb):
    import traceback

    log("error:\n" + "".join(traceback.format_exception(exc_type, value, tb)))


def arm_hang_dump():
    """Called every second from the window's thread. If that thread then stops answering for HANG_DUMP_S
    seconds, faulthandler, which needs no Python lock, writes every thread's stack into the session log."""
    if _log_file is not None:
        import faulthandler

        try:
            faulthandler.dump_traceback_later(HANG_DUMP_S, repeat=False, file=_log_file, exit=False)
        except Exception:
            pass


def disarm_hang_dump():
    import faulthandler

    try:
        faulthandler.cancel_dump_traceback_later()
    except Exception:
        pass


def end_session_log():
    global _log_file
    if _log_file is not None:
        import faulthandler

        disarm_hang_dump()
        log("session ended cleanly")
        try:
            faulthandler.disable()
            _log_file.close()
        except Exception:
            pass
        _log_file = None


def previous_crashes() -> list:
    """Crash records found at start-up: earlier sessions that did not end cleanly."""
    return list(_previous_crashes)


def relaunch_recording(argv=None) -> int:
    """Start STRATA's desktop app again in a new process with recording on; wait for it to close."""
    import subprocess

    env = dict(os.environ, STRATA_PROFILE="1")
    args = [a for a in (argv if argv is not None else sys.argv[1:]) if a != "--profile"]
    return subprocess.call([sys.executable, "-m", "strata.gui", *args], env=env)
