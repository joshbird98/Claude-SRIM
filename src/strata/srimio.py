"""Read SRIM-2013 output files (TRIM and SR Module) into Python objects.

Used for validating STRATA against SRIM and for importing old SRIM runs.

SRIM writes numbers in idiosyncratic ways (``600100.E-04``, ``-  3200955E-05``);
the readers here handle them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?"
_ROW_RE = re.compile(rf"^\s*{_NUM}(?:\s+{_NUM})+\s*$")


def _f(tok: str) -> float:
    return float(tok.replace("D", "E").replace("d", "e"))


def _read(path: Path) -> list:
    # SRIM writes CRLF; a file that passed through a text-mode copy may have CR CR LF
    txt = path.read_bytes().decode("latin-1")
    return txt.replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _next_data_line(lines: list, i: int) -> str:
    """The first non-empty line after line i."""
    for ln in lines[i + 1:]:
        if ln.strip():
            return ln
    return ""


def _table(lines: list):
    """Return (header_lines, ndarray) for the first dashed-line table in a SRIM file."""
    for i, ln in enumerate(lines):
        s = ln.strip()
        if s.startswith("---") and re.fullmatch(r"[-\s]+", s) and len(s.split()) >= 2:
            rows = []
            for ln2 in lines[i + 1:]:
                if _ROW_RE.match(ln2):
                    rows.append([_f(t) for t in ln2.split()])
                elif rows:
                    break
            if rows:
                width = min(len(r) for r in rows)
                arr = np.array([r[:width] for r in rows])
                return lines[max(0, i - 4):i], arr
    return [], np.zeros((0, 0))


def _search(lines, pattern, cast=float, group=1, default=None):
    rx = re.compile(pattern)
    for ln in lines:
        m = rx.search(ln)
        if m:
            try:
                return cast(m.group(group).replace("D", "E"))
            except (ValueError, IndexError):
                return default
    return default


@dataclass
class SrimRun:
    folder: Path
    total_ions: float = 0.0
    range_A: float = float("nan")
    straggling_A: float = float("nan")
    lateral_range_A: float = float("nan")
    lateral_straggling_A: float = float("nan")
    radial_range_A: float = float("nan")
    radial_straggling_A: float = float("nan")
    skewness: float = float("nan")
    kurtosis: float = float("nan")
    vacancies_per_ion: float = float("nan")
    backscattered: float = 0.0
    transmitted: float = 0.0
    replacements_per_ion: float = float("nan")
    displacements_per_ion: float = float("nan")
    sputtered_atoms: float = float("nan")
    sputtered_energy_eV: float = float("nan")
    sputtered_by_atom: list = field(default_factory=list)  # [(atoms, energy_eV)] per target atom
    lowest_energy_eV: float = float("nan")
    tables: dict = field(default_factory=dict)  # name -> (column labels, ndarray)
    range3d: np.ndarray = None
    backscat: np.ndarray = None  # columns: Z, E(eV), x, y, z, cx, cy, cz
    transmit: np.ndarray = None
    sputter: np.ndarray = None

    @property
    def sputter_yield(self) -> float:
        return self.sputtered_atoms / self.total_ions if self.total_ions else float("nan")


_EVENT_RE = re.compile(r"^\s*([SBT])\s*(\d+)\s+(\d+)\s+(.*)$")


def _events(path: Path, kind: str):
    if not path.is_file():
        return np.zeros((0, 8))
    out = []
    for ln in _read(path):
        m = _EVENT_RE.match(ln)
        if not m or m.group(1) != kind:
            continue
        rest = re.sub(r"-\s+(?=[\d.])", "-", m.group(4))  # '-  3200955E-05' -> '-3200955E-05'
        toks = rest.split()
        try:
            vals = [_f(t) for t in toks[:7]]
        except ValueError:
            continue
        if len(vals) == 7:
            out.append([float(m.group(3))] + vals)
    return np.array(out) if out else np.zeros((0, 8))


def read_srim_folder(folder) -> SrimRun:
    """Read a folder of SRIM TRIM outputs (TDATA.txt, RANGE.txt, VACANCY.txt, ...)."""
    folder = Path(folder)
    r = SrimRun(folder)
    p = folder / "RANGE.txt"
    if p.is_file():
        L = _read(p)
        r.total_ions = _search(L, r"Total Ions calculated\s*=\s*(" + _NUM + ")", default=0.0)
        r.range_A = _search(L, r"Ion Average Range\s*=\s*(" + _NUM + ")")
        r.straggling_A = _search(L, r"Ion Average Range.*Straggling\s*=\s*(" + _NUM + ")")
        r.lateral_range_A = _search(L, r"Ion Lateral Range\s*=\s*(" + _NUM + ")")
        r.lateral_straggling_A = _search(L, r"Ion Lateral Range.*Straggling\s*=\s*(" + _NUM + ")")
        r.radial_range_A = _search(L, r"Ion Radial\s+Range\s*=\s*(" + _NUM + ")")
        r.radial_straggling_A = _search(L, r"Ion Radial\s+Range.*Straggling\s*=\s*(" + _NUM + ")")
        r.skewness = _search(L, r"Range Skewne\S*\s*=\s*(" + _NUM + ")")
        r.kurtosis = _search(L, r"Range Kurtosis\s*=\s*(" + _NUM + ")")
        r.backscattered = _search(L, r"Backscattered Ions\s*=\s*(\d+)", default=0.0)
        r.transmitted = _search(L, r"Transmitted Ions\s*=\s*(\d+)", default=0.0)
        r.tables["RANGE"] = _table(L)
    p = folder / "TDATA.txt"
    if p.is_file():
        L = _read(p)
        r.vacancies_per_ion = _search(L, r"Average Vacancy/Ion\s*=\s*(" + _NUM + ")")
        r.backscattered = _search(L, r"Total Backscattered Ions\s*=\s*(\d+)", default=r.backscattered)
        r.transmitted = _search(L, r"Total Transmitted Ions\s*=\s*(\d+)", default=r.transmitted)
        if not r.total_ions:
            r.total_ions = _search(L, r"Total Ions calculated\s*=\s*(\d+)", default=0.0)
    p = folder / "NOVAC.txt"
    if p.is_file():
        L = _read(p)
        r.replacements_per_ion = _search(L, r"Total Target Replacement Collisions\s*=\s*(" + _NUM + ")")
        r.displacements_per_ion = _search(L, r"Total Target Displacements\s*=\s*(" + _NUM + ")")
        r.tables["NOVAC"] = _table(L)
    for name in ("VACANCY", "IONIZ", "PHONON", "E2RECOIL", "LATERAL"):
        p = folder / f"{name}.txt"
        if p.is_file():
            r.tables[name] = _table(_read(p))
    p = folder / "RANGE_3D.txt"
    if p.is_file():
        rows = []
        started = False
        for ln in _read(p):
            if ln.startswith("-------"):
                started = True
                continue
            if started:
                t = ln.split()
                if len(t) == 4:
                    try:
                        rows.append([_f(x) for x in t[1:]])
                    except ValueError:
                        pass
        r.range3d = np.array(rows) if rows else np.zeros((0, 3))
    r.backscat = _events(folder / "BACKSCAT.txt", "B")
    r.transmit = _events(folder / "TRANSMIT.txt", "T")
    r.sputter = _events(folder / "SPUTTER.txt", "S")
    sav = folder / "SRIM Restore" / "TDATA.sav"
    if sav.is_file():
        L = [ln.replace("\x00", "") for ln in _read(sav)]
        for i, ln in enumerate(L):
            if ln.startswith("Lowest E"):
                r.lowest_energy_eV = _f(_next_data_line(L, i).split()[0])
            if ln.startswith("Total Sputtered Atoms"):
                t = [_f(x) for x in _next_data_line(L, i).split()]
                pairs = [(t[k], t[k + 1]) for k in range(0, len(t) - 1, 2)]
                r.sputtered_by_atom = pairs
                r.sputtered_atoms = sum(a for a, _ in pairs)
                r.sputtered_energy_eV = sum(e for _, e in pairs)
    if np.isnan(r.sputtered_atoms) and r.sputter is not None:
        r.sputtered_atoms = float(len(r.sputter))
    return r


def read_sr_module(path):
    """Read an SR Module output table -> dict(energy_keV, Se, Sn, units)."""
    L = _read(Path(path))
    units = _search(L, r"Stopping Units\s*=\s*(.*)$", cast=str, default="")
    rows = []
    for ln in L:
        t = ln.split()
        if len(t) == 3:
            try:
                rows.append([_f(x) for x in t])
            except ValueError:
                pass
    a = np.array(rows)
    return {"energy_keV": a[:, 0], "Se": a[:, 1], "Sn": a[:, 2], "units": units.strip()}
