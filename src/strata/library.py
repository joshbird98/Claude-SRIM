"""The STRATA library: projects, experiments and runs, kept in ordinary folders.

Layout (everything is plain files, so it can be browsed, backed up and synced as usual)::

    <library>/                       default: Documents/STRATA
        <Project>/
            strata_project.json      name, notes
            <Experiment>/
                strata_experiment.json
                2026-12-03_1142_Cr30keV_Al2O3_quick/
                    strata_run.json  what the run was: title, notes, tags, setup, key results
                    results.npz      the raw tallies, so the run can be reopened with every plot
                    job.toml, summary.json, report.html, profiles.csv, srim/ ...
                2026-12-03_1200_batch_.../   a batch: the same, plus runs/<id>/ for each run
        Deleted/                     deleted items, kept until emptied

The folders are the truth: the library is found by scanning them, so runs made by the
command line, the desktop app or a script all appear in the same place.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import diagnostics as D

FORMAT = 1
RUN_META = "strata_run.json"
PROJECT_META = "strata_project.json"
EXPERIMENT_META = "strata_experiment.json"
RAW = "results.npz"
DELETED = "Deleted"
DEFAULT_PROJECT = "Unsorted"
DEFAULT_EXPERIMENT = "General"


# ----------------------------------------------------------------------------- where the library is
def documents_dir() -> Path:
    """The user's Documents folder (the real one on Windows, even when OneDrive moves it)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    d = Path.home() / "Documents"
    return d if d.exists() else Path.home()


def config_path() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", str(Path.home()))) / "STRATA" / "config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "strata" / "config.json"


def _read_config() -> dict:
    try:
        return json.loads(config_path().read_text(encoding="utf-8"))
    except Exception:
        return {}


def library_root() -> Path:
    """$STRATA_LIBRARY, else the folder chosen in the app, else Documents/STRATA."""
    env = os.environ.get("STRATA_LIBRARY")
    if env:
        return Path(env).expanduser()
    lib = _read_config().get("library")
    if lib:
        return Path(lib).expanduser()
    return documents_dir() / "STRATA"


def set_library_root(path) -> None:
    cfg = _read_config()
    cfg["library"] = str(Path(path).expanduser())
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ----------------------------------------------------------------------------- names
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_name(name: str, n: int = 80) -> str:
    """A folder name that works on Windows, macOS and Linux."""
    s = _BAD.sub("-", str(name)).strip().strip(".").strip()
    s = re.sub(r"\s+", " ", s)[:n].rstrip(" .")
    if not s:
        s = "untitled"
    if s.upper().split(".")[0] in _RESERVED:
        s += "_"
    return s


def _slug(text: str, n: int = 50) -> str:
    s = str(text).replace("->", " ").replace("→", " ")
    s = re.sub(r"[^A-Za-z0-9.+-]+", "-", s).strip("-.")
    return s[:n].strip("-.")


def fmt_energy(e_keV: float) -> str:
    if e_keV < 1:
        return f"{e_keV * 1000:g}eV"
    if e_keV < 1000:
        return f"{e_keV:g}keV"
    return f"{e_keV / 1000:g}MeV"


_MODE_SHORT = {"quick": "quick", "full": "full", "monolayer": "mono", "ions-only": "ions"}


def auto_title(job) -> str:
    ion = job.ion.resolved()
    return f"{ion['symbol']} {job.ion.energy_keV:g} keV -> {' / '.join(L.name for L in job.target)}"


def user_label(job) -> Optional[str]:
    """The job's title if someone chose it (None when it is the automatic one)."""
    return None if not job.title or job.title == auto_title(job) else job.title


def ion_label(job) -> str:
    """'B', '28Si' when an isotope was asked for, 'D', or the molecule as typed ('13CO2')."""
    return job.ion.label


MAX_PATH = 259  # Windows, unless long paths have been switched on for the whole computer
INNER_PATH = {"run": 20, "batch": 64}  # the longest path inside a folder: srim/TRANSMIT.txt, or
# runs/<a batch run>/srim/TRANSMIT.txt


def name_limits(root, kind: str = "batch") -> tuple:
    """Longest (project, experiment, run) folder names under this library folder, so that every file of a run
    (or batch) stays within Windows' 260-character path limit even in a deep folder such as a OneDrive one.
    (The full names are kept in each folder's .json file; only the folder names are shortened.)"""
    room = MAX_PATH - len(str(Path(root).absolute())) - INNER_PATH.get(kind, 64) - 3 - 3  # separators, "_2"
    if room >= 144:
        return 40, 40, 64
    f = max(room, 72) / 144
    return max(12, int(40 * f)), max(12, int(40 * f)), max(24, int(64 * f))


def run_folder_name(job, when=None, label: Optional[str] = None, kind: str = "run", batch_title: str = "",
                    n: int = 64) -> str:
    when = when or _dt.datetime.now()
    stamp = when.strftime("%Y-%m-%d_%H%M")
    if kind == "batch":
        desc = "batch_" + _slug(batch_title or label or "sweep", 60)
    else:
        target = "-".join(_slug(L.name, 16) for L in job.target)[:40]
        desc = f"{ion_label(job)}{fmt_energy(job.ion.energy_keV)}"
        if job.ion.angle_deg:
            desc += f"_{job.ion.angle_deg:g}deg"
        desc += f"_{target}_{_MODE_SHORT.get(job.simulation.mode, job.simulation.mode)}"
        if label:
            desc += "_" + _slug(label, 40)
    return safe_name(f"{stamp}_{desc}", n)


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    k = 2
    while True:
        p = path.with_name(f"{path.name}_{k}")
        if not p.exists():
            return p
        k += 1


# ----------------------------------------------------------------------------- json helpers
def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def read_json(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}


_TEXT = ("name", "kind", "title", "notes", "created", "modified", "status", "project", "experiment", "ion", "target", "mode",
         "id", "label", "strata_version")
_NUMBER = ("energy_keV", "angle_deg", "fluence_cm2", "elapsed_s", "ions", "ions_done", "threads", "n_runs",
           "planned_runs")


def read_meta(path: Path) -> dict:
    """A library .json file, with every field the library reads in the type it expects: a file edited by
    hand or cut short (a crash while it was written) must not stop the whole library from opening."""
    m = read_json(path)
    if not isinstance(m, dict):
        return {}
    for k in _TEXT:
        if k in m and not isinstance(m[k], str):
            m[k] = "" if m[k] is None else str(m[k])
    for k in _NUMBER:
        if k in m and (isinstance(m[k], bool) or not isinstance(m[k], (int, float))):
            try:
                m[k] = float(m[k]) if m[k] is not None else None
            except (TypeError, ValueError):
                m[k] = None
    for k in ("tags", "layers", "files", "energies_keV", "runs"):
        if k in m and not isinstance(m[k], list):
            m[k] = []
    m["tags"] = [str(t) for t in m.get("tags", [])]
    m["layers"] = [str(t) for t in m.get("layers", [])]
    m["runs"] = [r for r in m.get("runs", []) if isinstance(r, dict)]
    for k in ("results", "parameters"):
        if k in m and not isinstance(m[k], dict):
            m[k] = {}
    return m


def write_json(path: Path, data: dict) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(_clean(data), indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _clean(o):
    import math

    import numpy as np

    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, (float, np.floating)):
        o = float(o)
        return o if math.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    return o


# ----------------------------------------------------------------------------- structure
@dataclass
class Entry:
    """A run or a batch in the library."""

    path: Path
    meta: dict
    project: str = ""
    experiment: str = ""

    @property
    def kind(self) -> str:
        return self.meta.get("kind", "run")

    @property
    def title(self) -> str:
        return self.meta.get("title") or self.path.name

    @property
    def created(self) -> str:
        return self.meta.get("created", "")

    @property
    def has_raw(self) -> bool:
        return (self.path / RAW).exists()

    def search_text(self) -> str:
        m = self.meta
        parts = [self.title, m.get("notes", ""), " ".join(m.get("tags", [])), m.get("ion", ""),
                 m.get("target", ""), m.get("mode", ""), self.project, self.experiment, self.path.name,
                 m.get("created", "")[:10]]
        e = m.get("energy_keV")
        if e is not None:
            parts += [f"{e:g} keV", fmt_energy(e)]
        for L in m.get("layers", []):
            parts.append(L)
        return " ".join(str(p) for p in parts).lower()

    def matches(self, query: str) -> bool:
        text = self.search_text()
        return all(tok in text for tok in query.lower().split())


@dataclass
class Experiment:
    name: str
    path: Path
    notes: str = ""
    created: str = ""
    entries: list = field(default_factory=list)


@dataclass
class Project:
    name: str
    path: Path
    notes: str = ""
    created: str = ""
    experiments: list = field(default_factory=list)


class Library:
    """Scan and organise the library under ``root``."""

    def __init__(self, root=None):
        self.root = Path(root) if root else library_root()
        self.projects: list = []
        self.deleted: list = []

    # ------------------------------------------------------------------ reading
    @D.span("library: scan")
    def scan(self, entries: bool = True) -> "Library":
        """Read the library. entries=False reads only the projects and experiments (fast, for menus)."""
        self.projects = []
        self.deleted = []
        if not self.root.exists():
            return self
        for pdir in sorted(self._dirs(self.root), key=lambda p: p.name.lower()):
            if pdir.name == DELETED:
                continue
            pm = read_meta(pdir / PROJECT_META)
            proj = Project(pm.get("name") or pdir.name, pdir, pm.get("notes", ""), pm.get("created", ""))
            for edir in sorted(self._dirs(pdir), key=lambda p: p.name.lower()):
                em = read_meta(edir / EXPERIMENT_META)
                if not em and (edir / RUN_META).exists():
                    continue  # a run directly in a project folder is not part of the layout
                exp = Experiment(em.get("name") or edir.name, edir, em.get("notes", ""), em.get("created", ""))
                for rdir in self._dirs(edir) if entries else ():
                    rm = read_meta(rdir / RUN_META)
                    if rm:
                        exp.entries.append(Entry(rdir, rm, proj.name, exp.name))
                exp.entries.sort(key=lambda e: e.created, reverse=True)
                proj.experiments.append(exp)
            self.projects.append(proj)
        ddir = self.root / DELETED
        if entries and ddir.exists():
            for meta_path in ddir.rglob(RUN_META):
                rm = read_meta(meta_path)
                if rm and not any(p.name == "runs" for p in meta_path.parents if ddir in p.parents):
                    self.deleted.append(Entry(meta_path.parent, rm, rm.get("project", ""), rm.get("experiment", "")))
        return self

    @staticmethod
    def _dirs(path: Path):
        try:
            return [p for p in path.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))]
        except OSError:
            return []

    def entries(self) -> list:
        out = [e for p in self.projects for x in p.experiments for e in x.entries]
        out.sort(key=lambda e: e.created, reverse=True)
        return out

    def project(self, name: str) -> Optional[Project]:
        return next((p for p in self.projects if p.name == name), None)

    def experiment(self, project: str, name: str) -> Optional[Experiment]:
        p = self.project(project)
        return next((x for x in p.experiments if x.name == name), None) if p else None

    def find(self, key: str) -> Optional[Entry]:
        """An entry by folder path, folder name or id (or a unique start of one)."""
        p = Path(key)
        if (p / RUN_META).exists():
            rm = read_json(p / RUN_META)
            return Entry(p.resolve(), rm, rm.get("project", ""), rm.get("experiment", ""))
        hits = [e for e in self.entries() if e.path.name == key or e.meta.get("id") == key]
        if not hits:
            hits = [e for e in self.entries() if e.path.name.startswith(key) or str(e.meta.get("id", "")).startswith(key)]
        return hits[0] if len(hits) == 1 else None

    def choices(self) -> dict:
        """{project: [experiments]} for menus."""
        return {p.name: [x.name for x in p.experiments] for p in self.projects}

    # ------------------------------------------------------------------ creating
    def ensure_project(self, name: str, notes: str = "") -> Path:
        name = name.strip() or DEFAULT_PROJECT
        p = self.project(name)
        if p is not None:
            return p.path
        path = self.root / safe_name(name, name_limits(self.root)[0])
        path.mkdir(parents=True, exist_ok=True)
        meta = read_json(path / PROJECT_META)
        if not meta:
            write_json(path / PROJECT_META, {"name": name, "notes": notes, "created": _now()})
        self.scan()
        return path

    def ensure_experiment(self, project: str, name: str, notes: str = "") -> Path:
        name = name.strip() or DEFAULT_EXPERIMENT
        x = self.experiment(project, name)
        if x is not None:
            return x.path
        ppath = self.ensure_project(project)
        path = ppath / safe_name(name, name_limits(self.root)[1])
        path.mkdir(parents=True, exist_ok=True)
        if not read_json(path / EXPERIMENT_META):
            write_json(path / EXPERIMENT_META, {"name": name, "notes": notes, "created": _now()})
        self.scan()
        return path

    def new_run_dir(self, job, project: str = "", experiment: str = "", label: Optional[str] = None,
                    kind: str = "run", batch_title: str = "") -> Path:
        """Create the folder for a new run (or batch) and return it."""
        project = project.strip() or DEFAULT_PROJECT
        experiment = experiment.strip() or DEFAULT_EXPERIMENT
        edir = self.ensure_experiment(project, experiment)
        path = _unique(edir / run_folder_name(job, label=label, kind=kind, batch_title=batch_title,
                                              n=name_limits(self.root, kind)[2]))
        path.mkdir(parents=True)
        return path

    # ------------------------------------------------------------------ changing
    def update(self, entry_or_path, **changes) -> dict:
        path = entry_or_path.path if isinstance(entry_or_path, Entry) else Path(entry_or_path)
        meta = read_json(path / RUN_META)
        meta.update(changes)
        meta["modified"] = _now()
        write_json(path / RUN_META, meta)
        if isinstance(entry_or_path, Entry):
            entry_or_path.meta = meta
        return meta

    def set_notes(self, kind: str, path: Path, notes: str) -> None:
        """Notes for a project or experiment folder."""
        f = path / (PROJECT_META if kind == "project" else EXPERIMENT_META)
        meta = read_json(f)
        meta["notes"] = notes
        meta.setdefault("name", path.name)
        write_json(f, meta)

    def move(self, entry: Entry, project: str, experiment: str) -> Path:
        dest_dir = self.ensure_experiment(project, experiment)
        if entry.path.parent.resolve() == dest_dir.resolve():
            return entry.path
        dest = _unique(dest_dir / entry.path.name)
        shutil.move(str(entry.path), str(dest))
        self.update(dest, project=project, experiment=experiment)
        entry.path = dest
        self.scan()
        return dest

    def rename_folder(self, kind: str, path: Path, new_name: str) -> Path:
        """Rename a project or experiment (its display name and its folder)."""
        new_name = new_name.strip()
        if not new_name:
            raise ValueError("the name cannot be empty")
        dest = path.with_name(safe_name(new_name))
        if dest.resolve() != path.resolve():
            if dest.exists():
                raise ValueError(f"'{dest.name}' already exists")
            path.rename(dest)
        f = dest / (PROJECT_META if kind == "project" else EXPERIMENT_META)
        meta = read_json(f)
        meta["name"] = new_name
        meta.setdefault("created", _now())
        write_json(f, meta)
        # keep the run records in step
        for rm in dest.rglob(RUN_META):
            if "runs" in rm.relative_to(dest).parts[:-1]:
                continue
            m = read_json(rm)
            m["project" if kind == "project" else "experiment"] = new_name
            write_json(rm, m)
        self.scan()
        return dest

    def delete(self, path: Path) -> Path:
        """Move a run, batch, experiment or project into the library's Deleted folder."""
        path = Path(path)
        rel = path.resolve().relative_to(self.root.resolve())
        dest = _unique(self.root / DELETED / rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(dest))
        for rm in [dest / RUN_META] if (dest / RUN_META).exists() else dest.rglob(RUN_META):
            m = read_json(rm)
            if m:
                m["deleted"] = _now()
                m.setdefault("restore_to", str(Path(*rel.parts[:2])) if len(rel.parts) >= 2 else "")
                write_json(rm, m)
        self.scan()
        return dest

    def restore(self, entry: Entry) -> Path:
        m = entry.meta
        project = m.get("project") or DEFAULT_PROJECT
        experiment = m.get("experiment") or DEFAULT_EXPERIMENT
        dest_dir = self.ensure_experiment(project, experiment)
        dest = _unique(dest_dir / entry.path.name)
        shutil.move(str(entry.path), str(dest))
        m.pop("deleted", None)
        m.pop("restore_to", None)
        write_json(dest / RUN_META, m)
        self.scan()
        return dest

    def empty_deleted(self) -> None:
        d = self.root / DELETED
        if d.exists():
            shutil.rmtree(d)
        self.scan()

    # ------------------------------------------------------------------ importing
    def import_folder(self, src, project: str, experiment: str, move: bool = False) -> Path:
        """Add an existing results folder (from 'strata run', 'strata batch' or an older save)."""
        src = Path(src)
        meta = read_json(src / RUN_META)
        if not meta:
            meta = meta_from_files(src)
        if not meta:
            raise ValueError(f"'{src}' does not look like a STRATA results folder (no summary.json or job.toml)")
        dest_dir = self.ensure_experiment(project, experiment)
        name = src.name
        if not re.match(r"\d{4}-\d{2}-\d{2}_\d{4}_", name):
            when = _parse_time(meta.get("created")) or _dt.datetime.fromtimestamp(src.stat().st_mtime)
            name = safe_name(f"{when.strftime('%Y-%m-%d_%H%M')}_{name}", 120)
        dest = _unique(dest_dir / name)
        if move:
            shutil.move(str(src), str(dest))
        else:
            shutil.copytree(src, dest)
        meta.update({"project": project or DEFAULT_PROJECT, "experiment": experiment or DEFAULT_EXPERIMENT,
                     "imported": _now(), "imported_from": str(src.resolve())})
        meta.setdefault("id", new_id())
        write_json(dest / RUN_META, meta)
        self.scan()
        return dest


def _parse_time(s):
    try:
        return _dt.datetime.fromisoformat(s)
    except Exception:
        return None


def new_id() -> str:
    return _dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


# ----------------------------------------------------------------------------- run records
def job_facts(job) -> dict:
    ion = job.ion.resolved()
    return {
        "ion": ion_label(job), "ion_mass": ion["mass"], "energy_keV": job.ion.energy_keV, "angle_deg": job.ion.angle_deg,
        "target": " / ".join(f"{L.name} {_len(L.thickness_A)}" for L in job.target),
        "layers": [L.name for L in job.target], "mode": job.simulation.mode, "ions": job.simulation.ions,
        "seed": job.simulation.seed,
    }


def _len(a):
    nm = a / 10.0
    return f"{nm / 1000:.4g} µm" if nm >= 1000 else f"{nm:.4g} nm"


def run_meta(res, project="", experiment="", label=None, notes="", tags=(), fluence_cm2=None, files=()) -> dict:
    from . import __version__
    from .batch import _metrics

    job = res.job
    m = {"strata_run": FORMAT, "kind": "run", "id": new_id(),
         "title": label or job.title, "notes": notes or getattr(job, "notes", "") or "",
         "tags": list(tags or getattr(job, "tags", []) or []),
         "created": _now(), "status": "complete" if res.n_ions >= job.simulation.ions else "stopped",
         "project": project or DEFAULT_PROJECT, "experiment": experiment or DEFAULT_EXPERIMENT}
    m.update(job_facts(job))
    m.update({"ions_done": res.n_ions, "fluence_cm2": fluence_cm2, "results": _metrics(res, fluence_cm2),
              "elapsed_s": round(res.elapsed_s, 3), "threads": res.threads, "strata_version": __version__,
              "files": [f for f in files]})
    return m


def save_run(res, folder, formats=("report", "srim", "csv", "json"), fluence_cm2=None, project="", experiment="",
             label=None, notes="", tags=()) -> dict:
    """Write a finished run into its library folder: the usual files, the raw data and the run record."""
    from .output import write_outputs

    folder = Path(folder)
    fmts = list(formats) + (["raw"] if "raw" not in formats else [])
    files = write_outputs(res, folder, fmts, fluence_cm2)
    meta = run_meta(res, project, experiment, label, notes, tags, fluence_cm2, files)
    write_json(folder / RUN_META, meta)
    return meta


def batch_meta(batch, project="", experiment="", label=None, notes="", tags=(), elapsed_s=0.0) -> dict:
    from . import __version__
    from .batch import param_label

    jobs_first = batch.runs[0] if batch.runs else {}
    return {
        "strata_run": FORMAT, "kind": "batch", "id": new_id(), "title": label or batch.title, "notes": notes,
        "tags": list(tags or []), "created": _now(),
        "status": "complete" if len(batch.runs) >= getattr(batch, "planned", len(batch.runs)) else "stopped",
        "project": project or DEFAULT_PROJECT, "experiment": experiment or DEFAULT_EXPERIMENT,
        "parameters": {p: param_label(p) for p in batch.params}, "n_runs": len(batch.runs),
        "planned_runs": getattr(batch, "planned", len(batch.runs)),
        "ions": sum(r["ions"] for r in batch.runs), "elapsed_s": round(elapsed_s, 1), "strata_version": __version__,
        "runs": [{"id": r["id"], "label": r["label"], "title": r["title"], "params": r["params"], "folder": r["folder"],
                  "results": r["metrics"]} for r in batch.runs],
        "ion": ", ".join(dict.fromkeys(str(r.get("ion", "")) for r in batch.runs)) or jobs_first.get("title", ""),
        "energies_keV": sorted({r.get("energy_keV") for r in batch.runs if r.get("energy_keV") is not None}),
        "target": ", ".join(dict.fromkeys(str(r.get("target", "")) for r in batch.runs)),
        "mode": ", ".join(dict.fromkeys(str(r.get("mode", "")) for r in batch.runs)),
    }


def meta_from_files(folder: Path) -> dict:
    """A run record rebuilt from summary.json / job.toml (for importing older results)."""
    from .io import load_job

    folder = Path(folder)
    if (folder / "batch_summary.json").exists():
        b = read_json(folder / "batch_summary.json")
        runs = b.get("runs", [])
        return {"strata_run": FORMAT, "kind": "batch", "title": b.get("title", folder.name), "notes": "", "tags": [],
                "created": _dt.datetime.fromtimestamp((folder / "batch_summary.json").stat().st_mtime).isoformat(
                    timespec="seconds"),
                "status": "complete", "n_runs": len(runs), "parameters": {p: p for p in b.get("parameters", [])},
                "runs": [{"id": r.get("id"), "label": r.get("label"), "title": r.get("title"), "params": r.get("params"),
                          "folder": r.get("folder"), "results": r.get("metrics")} for r in runs],
                "ions": sum(r.get("ions", 0) for r in runs), "ion": "", "target": "", "mode": ""}
    if not (folder / "job.toml").exists():
        return {}
    job = load_job(folder / "job.toml")
    s = read_json(folder / "summary.json")
    when = _dt.datetime.fromtimestamp((folder / "job.toml").stat().st_mtime)
    m = {"strata_run": FORMAT, "kind": "run", "title": job.title, "notes": "", "tags": [],
         "created": when.isoformat(timespec="seconds"), "status": "complete"}
    m.update(job_facts(job))
    if s:
        rs = s
        m["ions_done"] = s.get("ions")
        m["fluence_cm2"] = s.get("fluence_cm2")
        m["results"] = {
            "rp_nm": (rs.get("projected_range_A") or 0) / 10 if rs.get("projected_range_A") is not None else None,
            "drp_nm": (rs.get("straggling_A") or 0) / 10 if rs.get("straggling_A") is not None else None,
            "lat_nm": (rs.get("lateral_straggling_A") or 0) / 10 if rs.get("lateral_straggling_A") is not None else None,
            "vac": (rs.get("damage") or {}).get("vacancies_per_ion"),
            "sputter": (rs.get("sputtering") or {}).get("total_yield"),
            "back_pct": 100 * (rs.get("fractions") or {}).get("backscattered", 0),
            "trans_pct": 100 * (rs.get("fractions") or {}).get("transmitted", 0),
            "peak_conc": s.get("peak_concentration_cm3"), "peak_dpa": s.get("peak_dpa"),
        }
        m["elapsed_s"] = s.get("elapsed_s")
    return m


# ----------------------------------------------------------------------------- raw data
def _raw_arrays(res, prefix=""):
    import numpy as np

    d = res.data
    return {f"{prefix}tally": d.tally, f"{prefix}tally_sq": d.tally_sq, f"{prefix}tally_tot_sq": d.tally_tot_sq,
            f"{prefix}scal": d.scal, f"{prefix}scal_sq": d.scal_sq, f"{prefix}ion_rec": d.ion_rec.astype(np.float32),
            f"{prefix}sputtered": d.sputtered.astype(np.float32), f"{prefix}n_ions": np.array(d.n_ions),
            f"{prefix}threads": np.array(d.threads), f"{prefix}elapsed_s": np.array(d.elapsed_s),
            f"{prefix}n_chunks": np.array(d.n_chunks)}


def save_raw(res, path) -> None:
    """Everything needed to rebuild the Results object later (compressed, a few MB at most).

    A molecular run keeps every fragment's data, with keys prefixed p0_, p1_...
    """
    import numpy as np

    from . import __version__

    arrays = {"format": np.array(FORMAT), "version": np.array(__version__),
              "job_json": np.array(json.dumps(res.job.model_dump(mode="json")))}
    if getattr(res, "is_molecular", False):
        arrays["n_parts"] = np.array(len(res.parts))
        for k, part in enumerate(res.parts):
            arrays.update(_raw_arrays(part, f"p{k}_"))
    else:
        arrays.update(_raw_arrays(res))
    np.savez_compressed(path, **arrays)


def _rebuild(z, prefix, job):
    from .core.prepare import prepare
    from .core.runner import RunData
    from .results import Results

    prep = prepare(job)
    tally = z[f"{prefix}tally"]
    if tally.shape != (prep.n_rows, prep.arrays["nbins"]) or z[f"{prefix}scal"].shape[0] != prep.n_scalars:
        raise ValueError("this run was saved by a different version of STRATA and cannot be reopened; "
                         "its report and files are still in the folder")
    data = RunData(prep, 0, int(z[f"{prefix}threads"]))
    data.tally = tally.astype(float)
    data.tally_sq = z[f"{prefix}tally_sq"].astype(float)
    data.tally_tot_sq = z[f"{prefix}tally_tot_sq"].astype(float)
    data.scal = z[f"{prefix}scal"].astype(float)
    data.scal_sq = z[f"{prefix}scal_sq"].astype(float)
    data.ion_rec = z[f"{prefix}ion_rec"].astype(float)
    data.sputtered = z[f"{prefix}sputtered"].astype(float)
    data.n_ions = int(z[f"{prefix}n_ions"])
    data.elapsed_s = float(z[f"{prefix}elapsed_s"])
    data.n_chunks = int(z[f"{prefix}n_chunks"])
    return Results(data)


def load_results(folder):
    """Rebuild the Results of a saved run (folder with results.npz, or the .npz file itself)."""
    import numpy as np

    from .model import Job

    p = Path(folder)
    f = p / RAW if p.is_dir() else p
    if not f.exists():
        raise FileNotFoundError(f"no {RAW} in '{p}': this run was saved without its raw data")
    with np.load(f, allow_pickle=False) as z:
        job = Job.model_validate(json.loads(str(z["job_json"])))
        if "n_parts" in z.files:
            from .molecule import MolecularResults, fragment_job, fragments

            frags = fragments(job.ion.species, job.ion.energy_keV)
            n = int(z["n_parts"])
            parts = [_rebuild(z, f"p{k}_", fragment_job(job, frags[k], k)) for k in range(n)]
            return MolecularResults(job, frags[:n], parts)
        return _rebuild(z, "", job)


# ----------------------------------------------------------------------------- comparing setups
_SKIP = ("title", "notes", "tags", "output", "simulation.threads")


def _flatten(d, prefix="", out=None) -> dict:
    out = {} if out is None else out
    if isinstance(d, dict):
        for k, v in d.items():
            _flatten(v, f"{prefix}.{k}" if prefix else str(k), out)
    elif isinstance(d, list) and d and all(isinstance(x, dict) for x in d):
        for i, v in enumerate(d):
            _flatten(v, f"{prefix}.{i}", out)
    else:
        out[prefix] = d
    return out


def _fmt_setting(label: str, v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float) and v.is_integer() and "keV" not in label:
        v = int(v)
    if label.startswith("Energy"):
        return f"{v:g} keV"
    if label.startswith("Angle"):
        return f"{v:g}°"
    if label == "Ions":
        return f"{v:,} ions"
    if label in ("Seed", "Random seed"):
        return f"seed {v}"
    if label.endswith("mass (u)"):
        return f"{v:g} u"
    return f"{v:g}" if isinstance(v, float) else str(v)


def distinguishing_labels(diffs: list, n: int) -> tuple:
    """Short names for n runs from the fewest differing settings that tell them apart.

    Settings of the ion and the simulation are preferred to the target (an 'auto' substrate
    changes thickness with the energy, which is a consequence rather than a choice).
    """
    order = sorted(range(len(diffs)), key=lambda i: (0 if diffs[i][0].startswith(("Energy", "Ion", "Angle")) else
                                                      1 if not diffs[i][0].startswith("Layer") else 2, i))
    used, names = [], [""] * n
    for i in order:
        used.append(diffs[i][0])
        names = [", ".join(_fmt_setting(lab, vals[k]) for lab, vals in diffs if lab in used) for k in range(n)]
        if len(set(names)) == n:
            break
    return names, used


def job_differences(jobs: list) -> list:
    """[(label, [value per job])] for every setting that is not the same in all the jobs."""
    from .batch import param_label

    flats = []
    for j in jobs:
        d = j.model_dump(mode="json", exclude_none=True) if hasattr(j, "model_dump") else dict(j)
        flats.append(_flatten(d))
    keys = []
    for f in flats:
        for k in f:
            if k not in keys and not any(k == s or k.startswith(s + ".") for s in _SKIP):
                keys.append(k)
    out = []
    for k in keys:
        vals = [f.get(k) for f in flats]
        if len({json.dumps(v, sort_keys=True) for v in vals}) > 1:
            label = param_label(k)
            m = re.fullmatch(r"target\.(\d+)\.elements\.(\d+)\.(\w+)", k)
            if m:
                label = f"Layer {int(m.group(1)) + 1}, element {int(m.group(2)) + 1}: {m.group(3)}"
            out.append((label, vals))
    return out
