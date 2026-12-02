"""Build STRATA's bundled data files from third-party sources.

Creates, under src/strata/data/:

* ``stopping_srim13.npz`` - SRIM-2013 electronic stopping cross-sections S_e
  [1e-15 eV cm^2] for all 92 x 92 ion/target pairs on a log grid from 1 keV/u to
  1 GeV/u, taken from libdedx (MIT), which generated them with SRIM's SR Module.
* ``stopping_srim96.npz`` - the same for SRIM-96 (from libdedx, for comparison).
* ``elements.json`` - per-element data: symbol, name, mass of the most abundant
  isotope, natural mass, SRIM default density, Fermi velocity, heat of
  sublimation (SRIM's default surface binding energy), from SRIM-96's scoef.95a
  (as shipped with libdedx), plus symbols/names/isotopes from `periodictable`.

Usage:  python tools/build_data.py /path/to/libdedx
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "strata" / "data"

FLOAT_RE = re.compile(r"[-+]?\d+\.\d+e[-+]\d+")


def parse_c_table(path: Path, n_rows=93, n_cols=121) -> np.ndarray:
    text = path.read_text()
    body = text[text.index("= {") + 3:]
    # first row is an empty initialiser {} for index 0
    vals = [float(v) for v in FLOAT_RE.findall(body)]
    arr = np.zeros((n_rows, n_cols), dtype=np.float32)
    data = np.array(vals, dtype=np.float32)
    if data.size != (n_rows - 1) * n_cols:
        raise ValueError(f"{path}: expected {(n_rows - 1) * n_cols} values, got {data.size}")
    arr[1:, :] = data.reshape(n_rows - 1, n_cols)
    return arr


def build_stopping(libdedx: Path, model: str) -> None:
    gen = libdedx / "src" / "generated"
    erg = np.array([float(v) for v in FLOAT_RE.findall((gen / "erg.c").read_text())], dtype=np.float64)
    assert erg.size == 121
    table = np.zeros((93, 93, 121), dtype=np.float32)
    for z1 in range(1, 93):
        table[z1] = parse_c_table(gen / model / f"Z{z1:02d}.c")
    np.savez_compressed(OUT / f"stopping_{model}.npz", energy_keV_per_u=erg, Se=table)
    print(f"stopping_{model}.npz: Se shape {table.shape}, E {erg[0]}..{erg[-1]} keV/u")


def build_elements(libdedx: Path) -> None:
    import periodictable as pt

    rows = (libdedx / "data" / "scoef.95a").read_text().splitlines()[2:]
    out = []
    for line in rows:
        f = line.split()
        if len(f) < 8:
            continue
        z = int(f[0])
        if z < 1 or z > 92:
            continue
        el = pt.elements[z]
        isotopes = [
            {"A": int(i.isotope), "mass": float(i.mass), "abundance": float(i.abundance)}
            for i in el
            if getattr(i, "abundance", 0) and i.abundance > 0
        ]
        out.append(
            {
                "Z": z,
                "symbol": el.symbol,
                "name": el.name.capitalize(),
                "mai_A": int(f[1]),
                "mai_mass": float(f[2]),
                "natural_mass": float(f[3]),
                "density": float(f[4]),
                "atomic_density_cm3": float(f[5]),
                "fermi_velocity": float(f[6]),
                "heat_of_sublimation": float(f[7]),
                "isotopes": isotopes,
            }
        )
    (OUT / "elements.json").write_text(json.dumps(out, indent=1))
    print(f"elements.json: {len(out)} elements")


def main():
    libdedx = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / "refs" / "libdedx_src" / "libdedx"
    OUT.mkdir(parents=True, exist_ok=True)
    build_stopping(libdedx, "srim13")
    build_stopping(libdedx, "srim96")
    build_elements(libdedx)


if __name__ == "__main__":
    main()
