"""Locate the SRIM reference results written by ``srim_reference/run_srim_batch.py``.

Accepts the results folder, a folder above it, or the zip file the kit writes, and falls
back to ``srim_reference/results`` in this repository when no path is given.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT = REPO / "srim_reference" / "results"


def _has_results(p: Path) -> bool:
    return p.is_dir() and (p / "summary.csv").is_file()


def _search(p: Path):
    if _has_results(p):
        return p
    if p.is_dir():
        for sub in sorted(p.glob("*/summary.csv")) + sorted(p.glob("*/*/summary.csv")):
            return sub.parent
    return None


def _extract(zpath: Path) -> Path:
    dest = Path(tempfile.mkdtemp(prefix="srim_results_"))
    with zipfile.ZipFile(zpath) as z:
        z.extractall(dest)
    found = _search(dest)
    if found is None:
        raise SystemExit(f"{zpath} does not contain SRIM reference results (no summary.csv inside).")
    return found


def find_results(arg: str | None) -> Path:
    """Return the folder holding summary.csv and one sub-folder per case, or exit with advice."""
    tried = []
    if arg:
        p = Path(arg).expanduser()
        if p.is_file() and p.suffix.lower() == ".zip":
            return _extract(p)
        found = _search(p)
        if found is not None:
            return found
        tried.append(p)
    found = _search(DEFAULT)
    if found is not None:
        if arg:
            print(f"Note: no SRIM results in {arg}; using {found} instead.\n")
        return found
    tried.append(DEFAULT)
    zips = sorted((REPO / "srim_reference").glob("srim_reference_results_*.zip"))
    if zips:
        print(f"Using the newest results zip: {zips[-1]}\n")
        return _extract(zips[-1])
    msg = ["Could not find the SRIM reference results (a folder containing summary.csv).",
           "Looked in: " + ", ".join(str(t) for t in tried) + ".",
           "run_srim_batch.py writes them to srim_reference\\results (and a zip next to it).",
           "Pass that folder or the zip file, e.g.:",
           "    python validation\\speed_benchmark.py srim_reference\\results"]
    raise SystemExit("\n".join(msg))
