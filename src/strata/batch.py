"""Batch runs: parameter sweeps and lists of jobs, with a combined summary and report.

A sweep is an ordinary job file with a ``[sweep]`` table listing the values to try::

    [sweep]
    "ion.energy_keV" = [10, 20, 50, 100, 200]
    "ion.species" = ["B", "P", "As"]
    combine = "product"     # every combination (default); "zip" pairs the lists

Parameter names are paths into the job: ``ion.energy_keV``, ``ion.angle_deg``,
``ion.species``, ``simulation.ions``, ``target.0.thickness`` (first layer),
``target.1.elements.0.Ed`` and so on.

Each run is written to its own folder with the usual outputs and report; the batch
folder gets ``batch_summary.csv``, ``batch_summary.xlsx`` (with charts),
``batch_summary.json`` and ``batch_report.html``.
"""

from __future__ import annotations

import copy
import csv
import itertools
import json
import math
import queue
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from .model import Job

PARAM_LABELS = {
    "ion.energy_keV": "Energy (keV)",
    "ion.species": "Ion",
    "ion.angle_deg": "Angle (deg)",
    "ion.mass": "Ion mass (u)",
    "simulation.ions": "Ions",
    "simulation.mode": "Mode",
    "simulation.seed": "Seed",
}

METRICS = [
    {"key": "rp_nm", "label": "Projected range", "unit": "nm"},
    {"key": "drp_nm", "label": "Range straggling", "unit": "nm"},
    {"key": "lat_nm", "label": "Lateral straggling", "unit": "nm"},
    {"key": "vac", "label": "Vacancies per ion", "unit": ""},
    {"key": "sibling_nm", "label": "Median sibling distance", "unit": "nm"},
    {"key": "sputter", "label": "Sputtering yield", "unit": "atoms/ion"},
    {"key": "back_pct", "label": "Backscattered", "unit": "%"},
    {"key": "trans_pct", "label": "Transmitted", "unit": "%"},
    {"key": "peak_conc", "label": "Peak concentration", "unit": "atoms/cm³"},
    {"key": "peak_dpa", "label": "Peak dpa", "unit": ""},
]


class Sweep(BaseModel):
    """Values to try for one or more job parameters."""

    model_config = ConfigDict(extra="forbid")
    parameters: Dict[str, List[Any]] = Field(description="Parameter path -> list of values, e.g. {'ion.energy_keV': [10, 50]}")
    combine: Literal["product", "zip"] = Field("product", description="product: every combination; zip: pair the lists")
    name: Optional[str] = None


class BatchJob(Job):
    """A job file with an optional sweep (the schema of a batch file)."""

    sweep: Optional[Sweep] = None


def param_label(path: str) -> str:
    if path in PARAM_LABELS:
        return PARAM_LABELS[path]
    m = re.fullmatch(r"target\.(\d+)\.(\w+)", path)
    if m:
        return f"Layer {int(m.group(1)) + 1} {m.group(2)}"
    m = re.fullmatch(r"target\.(\d+)\.elements\.(\d+)\.(\w+)", path)
    if m:
        return f"Layer {int(m.group(1)) + 1} element {int(m.group(2)) + 1} {m.group(3)}"
    return path


# ----------------------------------------------------------------------------- reading
def _parse_sweep(raw) -> Optional[Sweep]:
    if raw is None:
        return None
    raw = dict(raw)
    params = dict(raw.pop("parameters", {}) or {})
    combine = raw.pop("combine", "product")
    name = raw.pop("name", None)
    for k, v in raw.items():  # bare "ion.energy_keV" = [...] keys
        params[k] = v
    for k, v in params.items():
        if not isinstance(v, list) or not v:
            raise ValueError(f"sweep parameter '{k}' must be a non-empty list of values")
    if not params:
        raise ValueError("the [sweep] table lists no parameters")
    return Sweep(parameters=params, combine=combine, name=name)


def read_batch_file(path) -> tuple:
    """Return (job dict without the sweep, Sweep or None) for a .toml/.json/TRIM.IN file.

    ``path`` may also be a dict in the same form as a batch file (a job with an optional
    ``sweep`` entry).
    """
    if isinstance(path, dict):
        data = copy.deepcopy(path)
        return data, _parse_sweep(data.pop("sweep", None))
    p = Path(path)
    name = p.name.lower()
    if name.endswith(".toml"):
        from .io import toml_loads

        data = toml_loads(p.read_text(encoding="utf-8"))
    elif name.endswith(".json"):
        data = json.loads(p.read_text(encoding="utf-8"))
    else:
        from .io import load_job

        return load_job(p).model_dump(mode="json", exclude_none=True), None
    sweep = _parse_sweep(data.pop("sweep", None))
    return data, sweep


# ----------------------------------------------------------------------------- expanding
def _set_path(d: dict, path: str, value):
    keys = re.split(r"[.\[\]]+", path.strip("."))
    keys = [k for k in keys if k != ""]
    cur = d
    for i, k in enumerate(keys):
        last = i == len(keys) - 1
        if isinstance(cur, list):
            idx = int(k)
            if idx >= len(cur):
                raise ValueError(f"'{path}': index {idx} out of range")
            if last:
                cur[idx] = value
            else:
                cur = cur[idx]
        else:
            if k == "target" and isinstance(cur.get(k), dict) and "layers" in cur[k]:
                cur[k] = cur[k]["layers"]
            if last:
                cur[k] = value
            else:
                if k not in cur:
                    cur[k] = {}
                cur = cur[k]


def _fmt_val(v) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


def _short(path: str, v) -> str:
    s = _fmt_val(v)
    if path == "ion.energy_keV":
        return f"{s}keV"
    if path == "ion.angle_deg":
        return f"{s}deg"
    if path == "ion.species":
        return s
    tail = path.split(".")[-1]
    return f"{tail}{s}"


def run_id(i: int, params: dict) -> str:
    desc = "_".join(_short(k, v) for k, v in params.items())
    desc = re.sub(r"[^A-Za-z0-9_.+-]+", "-", desc)[:36].rstrip("-.")  # short: inside a library folder (see
    return f"{i:03d}_{desc}" if desc else f"{i:03d}"  # library.INNER_PATH), every path must stay under 260


def expand(base: dict, sweep: Optional[Sweep]) -> list:
    """List of (params, Job) for every run of a sweep (one run if there is no sweep)."""
    if sweep is None:
        return [({}, Job.model_validate(base))]
    keys = list(sweep.parameters)
    lists = [sweep.parameters[k] for k in keys]
    if sweep.combine == "zip":
        n = {len(v) for v in lists}
        if len(n) != 1:
            raise ValueError("combine = 'zip' needs every sweep list to have the same length")
        combos = list(zip(*lists))
    else:
        combos = list(itertools.product(*lists))
    out = []
    user_title = base.get("title", "")
    for combo in combos:
        d = copy.deepcopy(base)
        d.pop("title", None)
        params = dict(zip(keys, combo))
        for k, v in params.items():
            _set_path(d, k, v)
        job = Job.model_validate(d)
        if user_title:
            job.title = f"{user_title} ({', '.join(f'{param_label(k)} {_fmt_val(v)}' for k, v in params.items())})"
        out.append((params, job))
    return out


# ----------------------------------------------------------------------------- running
def _metrics(res, fluence_cm2=None) -> dict:
    rs = res.range_stats
    fr = res.fractions
    cascade = res.job.simulation.mode in ("full", "monolayer")
    m = {
        "rp_nm": rs["projected"]["mean"] / 10.0 if rs["projected"]["n"] else None,
        "drp_nm": rs["projected"]["std"] / 10.0 if rs["projected"]["n"] else None,
        "skewness": rs["projected"]["skewness"] if rs["projected"]["n"] > 2 else None,
        "kurtosis": rs["projected"]["kurtosis"] if rs["projected"]["n"] > 2 else None,
        "lat_nm": rs["lateral_straggling"] / 10.0 if rs["projected"]["n"] else None,
        "radial_nm": rs["radial"]["mean"] / 10.0 if rs["projected"]["n"] else None,
        "vac": res.damage()["vacancies_per_ion"],
        "sputter": res.sputtering()["total_yield"] if cascade else None,
        "back_pct": 100 * fr["backscattered"],
        "trans_pct": 100 * fr["transmitted"],
        "peak_conc": None,
        "peak_dpa": None,
    }
    if getattr(res, "is_molecular", False):
        # range numbers are for the first species of the formula; damage is per molecule
        st = res.sibling_stats()
        if st:
            m["sibling_nm"] = next(iter(st.values()))["median_nm"]
    if fluence_cm2:
        from .output.tables import dpa_profile

        ions = res.profile(f"ions_{res.fragments[0].species}") if getattr(res, "is_molecular", False) \
            else res.profile("ions")
        m["peak_conc"] = float((ions.values * fluence_cm2).max())
        m["peak_dpa"] = float(dpa_profile(res, fluence_cm2).max())
    for k, v in m.items():
        if isinstance(v, float) and not math.isfinite(v):
            m[k] = None
    return m


def _batch_title(plan, params, sweep_names) -> str:
    if sweep_names:
        return sweep_names[0]
    ions, targets = [], []
    for _, job in plan:
        sym = job.ion.resolved()["symbol"]
        if sym not in ions:
            ions.append(sym)
        t = " / ".join(L.name for L in job.target)
        if t not in targets:
            targets.append(t)
    head = f"{', '.join(ions[:6])}{', ...' if len(ions) > 6 else ''} into {targets[0] if len(targets) == 1 else 'several targets'}"
    if params:
        return f"{head}: {', '.join(param_label(p).split(' (')[0].lower() for p in params)} sweep"
    return f"{head}: {len(plan)} runs"


class BatchResult:
    def __init__(self, outdir: Path, runs: list, params: list, title: str):
        self.outdir = outdir
        self.runs = runs  # list of dicts
        self.params = params
        self.title = title
        self.planned = len(runs)

    def summary(self) -> dict:
        return {"title": self.title, "output_directory": str(self.outdir.resolve()), "parameters": self.params,
                "runs": [{k: v for k, v in r.items() if k not in ("profile", "saved")} for r in self.runs]}


def plan_batch(sources) -> tuple:
    """Expand batch sources into ([(params, Job), ...], [sweep names])."""
    if not isinstance(sources, (list, tuple)):
        sources = [sources]
    plan = []
    sweep_names = []
    for src in sources:
        if isinstance(src, Job):
            plan.append(({}, src))
            continue
        base, sweep = read_batch_file(src)
        if sweep and sweep.name:
            sweep_names.append(sweep.name)
        plan += expand(base, sweep)
    return plan, sweep_names


class _Writer:
    """Writes each finished run's files in one background thread while the next run simulates.

    At most one finished run waits while another is being written, so a batch holds no more than
    three runs' results in memory. A failed write is raised in the batch's own thread at the next
    hand-over (or at the end), so the batch stops with that error as it did before.
    """

    def __init__(self):
        self._q = queue.Queue(maxsize=1)
        self._error = None
        self._pending = []  # run numbers handed over and not yet written
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self._work, daemon=True, name="strata-batch-save")
        self._t.start()

    def _work(self):
        while True:
            item = self._q.get()
            if item is None:
                return
            i, fn = item
            try:
                if self._error is None:
                    fn()
            except BaseException as e:  # noqa: BLE001 - handed to the batch thread
                self._error = e
            finally:
                with self._lock:
                    self._pending.remove(i)

    def put(self, i, fn):
        self.check()
        with self._lock:
            self._pending.append(i)
        self._q.put((i, fn))  # waits while a run is already waiting to be written

    def pending(self) -> list:
        with self._lock:
            return list(self._pending)

    def check(self):
        if self._error is not None:
            e, self._error = self._error, None
            raise e

    def close(self):
        """Wait for the files still being written (without raising: see check)."""
        self._q.put(None)
        self._t.join()


def run_batch(sources, outdir=None, ions=None, threads=None, seed=None, formats=None, fluence_cm2=None,
              log=None, progress=None, stop_event=None, on_run_start=None, on_run_done=None,
              live_factory=None, on_run_saved=None, on_status=None) -> BatchResult:
    """Run every job of one or more batch files (or Job objects, or batch dicts) and write the combined outputs.

    ``stop_event`` (a ``threading.Event``) stops the batch: the run in progress is abandoned
    and the summary covers the runs that finished. ``on_run_start(i, n, job)`` and
    ``on_run_done(i, n, run)`` report each run (as soon as it is simulated);
    ``on_run_saved(i, n, run)`` follows once its files are written, which happens in the
    background while the next run simulates. ``on_status(text)`` says what the batch is doing
    after the last run (writing the last files, then the summary). ``live_factory()`` may
    return a :class:`strata.core.runner.LiveTally` for each run (for live plots).
    """
    from . import run as run_job
    from .output import write_outputs

    if not isinstance(sources, (list, tuple)):
        sources = [sources]
    plan, sweep_names = plan_batch(sources)
    if not plan:
        raise ValueError("nothing to run")
    first = sources[0]
    if outdir is None:
        stem = Path(first).with_suffix("").name if isinstance(first, (str, Path)) else "strata"
        outdir = f"{stem}_batch"
    outdir = Path(outdir)
    (outdir / "runs").mkdir(parents=True, exist_ok=True)
    params = []
    for p, _ in plan:
        for k in p:
            if k not in params:
                params.append(k)
    title = _batch_title(plan, params, sweep_names)
    _keep_sources(sources, outdir)
    fmts = formats or ["json", "csv", "srim", "report"]
    runs = []
    t_batch = time.time()
    writer = _Writer()

    def save(res, rdir, fl, rec, i):
        write_outputs(res, rdir, fmts, fl)
        rec["saved"] = True
        if on_run_saved:
            on_run_saved(i, len(plan), rec)

    try:
        for i, (p, job) in enumerate(plan, start=1):
            upd = {}
            if ions:
                upd["ions"] = ions
            if threads is not None:
                upd["threads"] = threads
            if seed is not None:
                upd["seed"] = seed
            if upd:
                from .model import with_changes

                title = job.title
                job = with_changes(job, simulation=upd)
                job.title = title
            rid = run_id(i, p) if p else f"{i:03d}_{re.sub(r'[^A-Za-z0-9_.+-]+', '-', job.title)[:36].rstrip('-.')}"
            rdir = outdir / "runs" / rid
            if stop_event is not None and stop_event.is_set():
                break
            if log:
                log(f"[{i}/{len(plan)}] {job.title}  ({job.simulation.ions} ions)")
            if on_run_start:
                on_run_start(i, len(plan), job)
            res = run_job(job, progress=progress, stop_event=stop_event,
                          live=live_factory() if live_factory else None)
            if stop_event is not None and stop_event.is_set() and res.n_ions < job.simulation.ions:
                if log:
                    log("        stopped; this run is not saved")
                break
            fl = fluence_cm2 or job.output.fluence_cm2
            met = _metrics(res, fl)
            rec = {
                "id": rid, "title": job.title, "params": p,
                "label": ", ".join(f"{param_label(k)} {_fmt_val(v)}" for k, v in p.items()) or job.title,
                "ion": job.ion.species if job.ion.is_molecule else job.ion.resolved()["symbol"],
                "energy_keV": job.ion.energy_keV, "mode": job.simulation.mode,
                "target": " / ".join(L.name for L in job.target),
                "metrics": met, "ions": res.n_ions, "time_s": round(res.elapsed_s, 3), "folder": f"runs/{rid}",
                "report": f"runs/{rid}/report.html" if "report" in fmts else None,
                "profile": {"depth_nm": (res.depth_A / 10.0).tolist(), "ions": res.profile("ions").values.tolist()},
                "saved": False,
            }
            runs.append(rec)
            if log:
                rp = met["rp_nm"]
                log(f"        done in {res.elapsed_s:.1f} s" + (f"; Rp = {rp:,.4g} nm" if rp else ""))
            if on_run_done:
                on_run_done(i, len(plan), rec)
            writer.put(i, lambda res=res, rdir=rdir, fl=fl, rec=rec, i=i: save(res, rdir, fl, rec, i))
            del res  # the writer holds it until its files are written
        left = writer.pending()
        if left and on_status:
            on_status("Writing the files of the last run…" if len(left) == 1 else
                      f"Writing the files of the last {len(left)} runs…")
    finally:
        writer.close()  # the runs that finished are always written, even if the batch stopped or failed
    writer.check()
    batch = BatchResult(outdir, runs, params, title)
    batch.planned = len(plan)
    if runs:
        if on_status:
            on_status("Writing the batch summary, workbook and report…")
        write_batch_outputs(batch, time.time() - t_batch)
    return batch


def _keep_sources(sources, outdir: Path) -> None:
    """Copy the batch file(s) into the batch folder, so the batch can be run again later."""
    import shutil

    from .io import write_job_dict

    for k, src in enumerate(sources):
        try:
            if isinstance(src, dict):
                d = {key: v for key, v in src.items() if key != "sweep"}
                write_job_dict(outdir / ("batch.toml" if k == 0 else f"batch_{k + 1}.toml"), d, src.get("sweep"))
            elif isinstance(src, (str, Path)) and Path(src).is_file():
                dest = outdir / Path(src).name
                if not dest.exists():
                    shutil.copy2(src, dest)
        except OSError:
            pass


# ----------------------------------------------------------------------------- outputs
def _numeric(values) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values) and len(set(values)) > 1


def chart_axes(runs: list, params: list) -> tuple:
    """Pick the swept parameter for the x axis and the one that separates the lines."""
    numeric = [p for p in params if _numeric([r["params"].get(p) for r in runs])]
    np_ = numeric[0] if numeric else None
    others = [p for p in params if p != np_ and len({str(r["params"].get(p)) for r in runs}) > 1]
    if not others:
        return np_, None
    if len(others) == 1:
        return np_, others[0]
    for r in runs:
        r["params"]["group"] = ", ".join(f"{param_label(p)} {_fmt_val(r['params'].get(p))}" for p in others)
    return np_, "group"


def write_batch_outputs(batch: BatchResult, elapsed_s: float = 0.0) -> None:
    from . import __version__
    from .report import write_batch_report

    out = batch.outdir
    runs = batch.runs
    params = batch.params
    used = [m for m in METRICS if any(r["metrics"].get(m["key"]) not in (None, 0, 0.0) for r in runs)
            or m["key"] in ("rp_nm", "vac")]
    # CSV
    with open(out / "batch_summary.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["run"] + params + [f"{m['label']} ({m['unit']})" if m["unit"] else m["label"] for m in used]
                   + ["skewness", "kurtosis", "ions", "time_s", "folder"])
        for r in runs:
            w.writerow([r["id"]] + [r["params"].get(p) for p in params]
                       + [_g(r["metrics"].get(m["key"])) for m in used]
                       + [_g(r["metrics"].get("skewness")), _g(r["metrics"].get("kurtosis")), r["ions"], r["time_s"], r["folder"]])
    # JSON
    (out / "batch_summary.json").write_text(json.dumps(batch.summary(), indent=2), encoding="utf-8")
    # XLSX
    try:
        _write_xlsx(batch, used)
    except ImportError:
        pass
    # HTML report
    np_, gp = chart_axes(runs, params)
    labels = {p: param_label(p) for p in params}
    labels["group"] = "Group"
    tiles = [{"label": "Runs", "value": str(len(runs)), "note": ", ".join(labels[p] for p in params) or "separate jobs"},
             {"label": "Total ions", "value": f"{sum(r['ions'] for r in runs):,}", "note": ""},
             {"label": "Run time", "value": f"{elapsed_s:,.1f} s", "note": f"{sum(r['time_s'] for r in runs):,.1f} s simulating"}]
    if np_:
        vals = sorted({r["params"][np_] for r in runs})
        tiles.insert(1, {"label": labels[np_], "value": f"{_fmt_val(vals[0])} – {_fmt_val(vals[-1])}", "note": f"{len(vals)} values"})
    data = {"kind": "batch", "tiles": tiles, "runs": runs, "params": [p for p in params], "param_labels": labels,
            "numeric_param": np_, "group_param": gp, "metrics": used, "version": __version__}
    sub = f"{len(runs)} runs · STRATA {__version__} · {time.strftime('%Y-%m-%d %H:%M')}"
    write_batch_report(data, out / "batch_report.html", batch.title, sub)


def _g(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.6g}"
    return v


def _write_xlsx(batch: BatchResult, used: list) -> None:
    import xlsxwriter

    out = batch.outdir
    runs = batch.runs
    params = batch.params
    wb = xlsxwriter.Workbook(str(out / "batch_summary.xlsx"), {"nan_inf_to_errors": True})
    bold = wb.add_format({"bold": True})
    ws = wb.add_worksheet("Runs")
    head = ["Run"] + [param_label(p) for p in params] + [f"{m['label']} ({m['unit']})" if m["unit"] else m["label"] for m in used] \
        + ["Skewness", "Kurtosis", "Ions", "Time (s)"]
    for j, h in enumerate(head):
        ws.write(0, j, h, bold)
        ws.set_column(j, j, max(10, min(28, len(h) + 2)))
    ws.freeze_panes(1, 1)
    for i, r in enumerate(runs, start=1):
        row = [r["id"]] + [r["params"].get(p) for p in params] + [r["metrics"].get(m["key"]) for m in used] \
            + [r["metrics"].get("skewness"), r["metrics"].get("kurtosis"), r["ions"], r["time_s"]]
        for j, v in enumerate(row):
            if v is None:
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                ws.write_number(i, j, float(v))
            else:
                ws.write(i, j, str(v))
    np_, gp = chart_axes(runs, params)
    if np_:
        # chart data: one block per group, sorted by the numeric parameter
        wd = wb.add_worksheet("Chart data")
        groups = []
        for r in runs:
            g = str(r["params"].get(gp)) if gp else ""
            if g not in groups:
                groups.append(g)
        col = 0
        blocks = []
        for g in groups:
            rr = sorted([r for r in runs if (str(r["params"].get(gp)) if gp else "") == g], key=lambda r: r["params"][np_])
            wd.write(0, col, (f"{param_label(gp)} {g}" if gp and gp != "group" else g) or "All runs", bold)
            wd.write(1, col, param_label(np_), bold)
            for j, m in enumerate(used, start=1):
                wd.write(1, col + j, m["label"], bold)
            for i, r in enumerate(rr, start=2):
                wd.write_number(i, col, float(r["params"][np_]))
                for j, m in enumerate(used, start=1):
                    v = r["metrics"].get(m["key"])
                    if v is not None:
                        wd.write_number(i, col + j, float(v))
            blocks.append((g, col, len(rr)))
            col += len(used) + 2
        wc = wb.add_worksheet("Charts")
        xs = [r["params"][np_] for r in runs]
        logx = min(xs) > 0 and max(xs) / min(xs) >= 20
        for ci, m in enumerate(used):
            ch = wb.add_chart({"type": "scatter", "subtype": "straight_with_markers"})
            for g, c0, n in blocks:
                ch.add_series({"name": g or m["label"], "categories": ["Chart data", 2, c0, 1 + n, c0],
                               "values": ["Chart data", 2, c0 + 1 + ci, 1 + n, c0 + 1 + ci],
                               "marker": {"type": "circle", "size": 6}, "line": {"width": 2}})
            ch.set_title({"name": m["label"]})
            xa = {"name": param_label(np_)}
            if logx:
                xa["log_base"] = 10
            ch.set_x_axis(xa)
            ch.set_y_axis({"name": m["unit"] or m["label"]})
            if len(blocks) == 1:
                ch.set_legend({"none": True})
            ch.set_size({"width": 560, "height": 340})
            wc.insert_chart(1 + 18 * (ci // 2), 1 + 9 * (ci % 2), ch)
    # profiles
    wp = wb.add_worksheet("Ion profiles")
    for k, r in enumerate(runs):
        c = 2 * k
        wp.write(0, c, r["id"], bold)
        wp.write(1, c, "Depth (nm)", bold)
        wp.write(1, c + 1, "(at/cm3)/(at/cm2)", bold)
        for i, (x, y) in enumerate(zip(r["profile"]["depth_nm"], r["profile"]["ions"]), start=2):
            wp.write_number(i, c, float(x))
            wp.write_number(i, c + 1, float(y))
    wb.close()
