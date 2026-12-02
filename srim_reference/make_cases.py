"""Generate the SRIM reference test matrix used to validate STRATA.

Running this script (re)creates:

* ``cases/<ID>/TRIM.IN`` - one TRIM batch input per test case
* ``cases/manifest.json`` - machine-readable description of every case
* ``stopping/<ID>.IN``     - one SR Module input (SR.IN) per stopping spot-check
* ``stopping/manifest.json``

The generated files are committed to the repository, so you normally do not
need to run this script. It only uses the Python standard library.

All inputs are written explicitly (masses, densities, Ed/El/Es), so SRIM and
STRATA can be fed identical parameters.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
CRLF = "\r\n"

# ---------------------------------------------------------------------------
# Element data: Z, name, natural mass (target), most-abundant-isotope mass (ion),
# and damage energies Ed / El / Es [eV] used for these reference runs.
# Values follow SRIM-2013 conventions as closely as practical; what matters for
# validation is that SRIM and STRATA receive the same numbers.
# ---------------------------------------------------------------------------
ELEMENTS = {
    # sym: (Z, name, M_natural, M_ion, Ed, El, Es)
    "H": (1, "Hydrogen", 1.008, 1.008, 10.0, 3.0, 2.0),
    "He": (2, "Helium", 4.003, 4.003, 5.0, 1.0, 0.0),
    "B": (5, "Boron", 10.811, 11.009, 25.0, 3.0, 5.73),
    "C": (6, "Carbon", 12.011, 12.000, 28.0, 3.0, 7.41),
    "N": (7, "Nitrogen", 14.007, 14.003, 28.0, 3.0, 2.0),
    "O": (8, "Oxygen", 15.999, 15.995, 28.0, 3.0, 2.0),
    "Al": (13, "Aluminum", 26.982, 26.982, 25.0, 3.0, 3.36),
    "Si": (14, "Silicon", 28.086, 27.977, 15.0, 2.0, 4.7),
    "P": (15, "Phosphorus", 30.974, 30.974, 25.0, 3.0, 3.27),
    "Ar": (18, "Argon", 39.948, 39.962, 5.0, 1.0, 2.0),
    "Ti": (22, "Titanium", 47.867, 47.948, 25.0, 3.0, 4.89),
    "Cr": (24, "Chromium", 51.996, 51.941, 25.0, 3.0, 4.12),
    "Fe": (26, "Iron", 55.845, 55.935, 25.0, 3.0, 4.34),
    "Cu": (29, "Copper", 63.546, 62.930, 25.0, 3.0, 3.52),
    "Ga": (31, "Gallium", 69.723, 68.926, 25.0, 3.0, 2.82),
    "Ge": (32, "Germanium", 72.630, 73.921, 15.0, 2.0, 3.88),
    "As": (33, "Arsenic", 74.922, 74.922, 25.0, 3.0, 1.26),
    "Kr": (36, "Krypton", 83.798, 83.912, 5.0, 1.0, 2.0),
    "Ag": (47, "Silver", 107.868, 106.905, 25.0, 3.0, 2.97),
    "Sb": (51, "Antimony", 121.760, 120.904, 25.0, 3.0, 2.75),
    "Xe": (54, "Xenon", 131.293, 131.904, 5.0, 1.0, 2.0),
    "W": (74, "Tungsten", 183.840, 183.951, 90.0, 3.0, 8.68),
    "Au": (79, "Gold", 196.967, 196.967, 25.0, 3.0, 3.79),
    "Bi": (83, "Bismuth", 208.980, 208.980, 25.0, 3.0, 2.17),
}


@dataclass
class Layer:
    name: str
    width_A: float  # Angstrom
    density: float  # g/cm3
    stoich: dict  # symbol -> relative amount (normalised when written)


@dataclass
class Case:
    id: str
    title: str
    ion: str
    energy_keV: float
    layers: list
    mode: int  # 1 = quick K-P, 2 = full cascade, 3 = monolayer/sputtering
    ions: int
    angle_deg: float = 0.0
    seed: int = 12345
    ranges: int = 1
    backscatt: int = 1
    transmit: int = 1
    sputtered: int = 0
    group: str = "range"
    tags: list = field(default_factory=list)


# Materials -----------------------------------------------------------------
def si(w):
    return Layer("Silicon", w, 2.3212, {"Si": 1})


def diamond(w):
    return Layer("Diamond", w, 3.515, {"C": 1})


def sapphire(w):
    return Layer("Sapphire", w, 3.98, {"Al": 2, "O": 3})


def tungsten(w):
    return Layer("Tungsten", w, 19.35, {"W": 1})


def sic(w):
    return Layer("SiC", w, 3.21, {"Si": 1, "C": 1})


def gan(w):
    return Layer("GaN", w, 6.15, {"Ga": 1, "N": 1})


def sio2(w):
    return Layer("SiO2", w, 2.32, {"Si": 1, "O": 2})


def si3n4(w):
    return Layer("Si3N4", w, 3.44, {"Si": 3, "N": 4})


def gold(w):
    return Layer("Gold", w, 19.311, {"Au": 1})


def germanium(w):
    return Layer("Germanium", w, 5.35, {"Ge": 1})


def copper(w):
    return Layer("Copper", w, 8.92, {"Cu": 1})


UM = 1.0e4  # Angstrom per micron

CASES = [
    # ---------------- ranges, quick Kinchin-Pease (mode 1) ----------------
    Case("R01", "H 10 keV -> Si", "H", 10, [si(5000)], 1, 20000, tags=["light", "backscatter"]),
    Case("R02", "H 1 MeV -> Si", "H", 1000, [si(25 * UM)], 1, 20000, tags=["light", "high-energy"]),
    Case("R03", "He 2 MeV -> Si", "He", 2000, [si(12 * UM)], 1, 20000, tags=["light", "high-energy"]),
    Case("R04", "B 50 keV -> Si", "B", 50, [si(6000)], 1, 20000, tags=["dopant"]),
    Case("R05", "P 100 keV -> Si", "P", 100, [si(5000)], 1, 20000, tags=["dopant"]),
    Case("R06", "As 100 keV -> Si", "As", 100, [si(2500)], 1, 20000, tags=["dopant", "heavy"]),
    Case("R07", "Si-28 30 keV -> Si", "Si", 30, [si(2000)], 1, 20000, tags=["self-ion"]),
    Case("R08", "Au 1 MeV -> Si", "Au", 1000, [si(6000)], 1, 10000, tags=["heavy", "high-energy"]),
    Case("R09", "N 10 keV -> diamond", "N", 10, [diamond(1000)], 1, 20000, tags=["diamond", "NV"]),
    Case("R10", "N 100 keV -> diamond", "N", 100, [diamond(3000)], 1, 20000, tags=["diamond", "NV"]),
    Case("R11", "Cr 100 keV -> Al2O3", "Cr", 100, [sapphire(2000)], 1, 20000, tags=["compound"]),
    Case("R12", "He 5 keV -> W", "He", 5, [tungsten(1000)], 1, 20000, tags=["light", "backscatter"]),
    Case("R13", "Ga 30 keV -> Si", "Ga", 30, [si(1000)], 1, 20000, tags=["FIB"]),
    Case("R14", "O 200 keV -> SiC", "O", 200, [sic(8000)], 1, 20000, tags=["compound"]),
    Case("R15", "Xe 500 keV -> GaN", "Xe", 500, [gan(3000)], 1, 10000, tags=["compound", "heavy"]),
    Case("R16", "B 50 keV -> Si @ 7 deg", "B", 50, [si(6000)], 1, 20000, angle_deg=7.0, tags=["angle"]),
    Case("R17", "P 100 keV -> Si @ 60 deg", "P", 100, [si(5000)], 1, 20000, angle_deg=60.0, tags=["angle"]),
    Case(
        "R18",
        "As 150 keV -> SiO2 / Si3N4 / Si",
        "As",
        150,
        [sio2(500), si3n4(500), si(5000)],
        1,
        20000,
        tags=["multilayer", "compound"],
    ),
    Case("R19", "He 2 MeV through 500 nm Au", "He", 2000, [gold(5000)], 1, 20000, tags=["transmission"]),
    Case("R20", "H 5 MeV -> Si", "H", 5000, [si(300 * UM)], 1, 10000, tags=["light", "high-energy"]),
    Case("R21", "Sb 200 keV -> Ge", "Sb", 200, [germanium(2500)], 1, 10000, tags=["heavy"]),
    Case("R22", "Kr 400 keV -> W", "Kr", 400, [tungsten(2500)], 1, 10000, tags=["heavy"]),
    Case("R23", "C 20 keV -> diamond", "C", 20, [diamond(1000)], 1, 20000, tags=["diamond", "self-ion"]),
    Case("R24", "Si-28 10 keV -> Si", "Si", 10, [si(800)], 1, 20000, tags=["self-ion", "low-energy"]),
    # ---------------- full damage cascades (mode 2) ----------------
    Case("D01", "Si-28 30 keV -> Si (full cascade)", "Si", 30, [si(2000)], 2, 5000, group="damage"),
    Case("D02", "N 10 keV -> diamond (full cascade)", "N", 10, [diamond(1000)], 2, 5000, group="damage"),
    Case("D03", "Cr 100 keV -> Al2O3 (full cascade)", "Cr", 100, [sapphire(2000)], 2, 2000, group="damage"),
    Case("D04", "Au 1 MeV -> Si (full cascade)", "Au", 1000, [si(6000)], 2, 500, group="damage"),
    Case("D05", "Ar 100 keV -> Cu (full cascade)", "Ar", 100, [copper(2000)], 2, 2000, group="damage"),
    Case("D06", "He 100 keV -> W (full cascade)", "He", 100, [tungsten(5000)], 2, 5000, group="damage"),
    Case("D07", "Xe 500 keV -> GaN (full cascade)", "Xe", 500, [gan(3000)], 2, 500, group="damage"),
    Case("D08", "B 50 keV -> Si (full cascade)", "B", 50, [si(6000)], 2, 5000, group="damage"),
    Case("D09", "H 1 MeV -> Si (full cascade)", "H", 1000, [si(25 * UM)], 2, 5000, group="damage"),
    # ---------------- sputtering, monolayer collision steps (mode 3) ----------------
    Case("S01", "Ar 1 keV -> Si (sputtering)", "Ar", 1, [si(500)], 3, 20000, group="sputter"),
    Case("S02", "Ar 1 keV -> Si @ 60 deg (sputtering)", "Ar", 1, [si(500)], 3, 20000, angle_deg=60.0, group="sputter"),
    Case("S03", "Ar 500 eV -> Cu (sputtering)", "Ar", 0.5, [copper(300)], 3, 20000, group="sputter"),
    Case("S04", "Ga 30 keV -> Si (sputtering)", "Ga", 30, [si(1000)], 3, 5000, group="sputter"),
    Case("S05", "Si-28 30 keV -> Si (self-sputtering)", "Si", 30, [si(2000)], 3, 5000, group="sputter"),
    Case("S06", "Ar 1 keV -> SiO2 (sputtering)", "Ar", 1, [sio2(500)], 3, 20000, group="sputter"),
    Case("S07", "Xe 5 keV -> Au (sputtering)", "Xe", 5, [gold(300)], 3, 10000, group="sputter"),
]

# Give each case a distinct seed and sensible disk-file choices.
for i, c in enumerate(CASES):
    c.seed = 1000 + 17 * i
    if c.group == "damage":
        c.backscatt, c.transmit = 1, 1
    if c.group == "sputter":
        c.ranges, c.backscatt, c.transmit, c.sputtered = 1, 1, 0, 1


# ---------------------------------------------------------------------------
# TRIM.IN writer
# ---------------------------------------------------------------------------
def _fmt(x: float) -> str:
    """Plain decimal formatting with a period, no exponent for normal values."""
    if float(x).is_integer():
        return str(int(x))
    return f"{x:.6g}"


def atoms_of(case: Case):
    """SRIM lists every element of every layer as a separate 'atom'."""
    atoms = []
    for li, layer in enumerate(case.layers):
        for sym in layer.stoich:
            atoms.append((li, sym))
    return atoms


def trim_in(case: Case) -> str:
    Z1, _, _, M1, _, _, _ = ELEMENTS[case.ion]
    atoms = atoms_of(case)
    lines = []
    lines.append("==> SRIM-2013.00 This file controls TRIM Calculations.")
    lines.append("Ion: Z1 ,  M1,  Energy (keV), Angle,Number,Bragg Corr,AutoSave Number.")
    lines.append(
        f"{Z1} {_fmt(M1)} {_fmt(case.energy_keV)} {_fmt(case.angle_deg)} {case.ions} 1 {case.ions}"
    )
    lines.append("Cascades(1=No;2=Full;3=Sputt;4-5=Ions;6-7=Neutrons), Random Number Seed, Reminders")
    lines.append(f"{case.mode} {case.seed} 0")
    lines.append(
        "Diskfiles (0=no,1=yes): Ranges, Backscatt, Transmit, Sputtered, "
        "Collisions(1=Ion;2=Ion+Recoils), Special EXYZ.txt file"
    )
    lines.append(f"{case.ranges} {case.backscatt} {case.transmit} {case.sputtered} 0 0")
    lines.append("Target material : Number of Elements & Layers")
    target_name = " + ".join(layer.name for layer in case.layers)
    lines.append(f'"{target_name}" {len(atoms)} {len(case.layers)}')
    lines.append("PlotType (0-5); Plot Depths: Xmin, Xmax(Ang.) [=0 0 for Viewing Full Target]")
    lines.append("5 0 0")
    lines.append("Target Elements:    Z   Mass(amu)")
    for k, (li, sym) in enumerate(atoms, start=1):
        Z, _, Mnat, _, _, _, _ = ELEMENTS[sym]
        lines.append(f"Atom {k} = {sym} =     {Z} {_fmt(Mnat)}")
    head1 = "Layer   Layer Name /               Width Density"
    head2 = "Numb.   Description                (Ang) (g/cm3)"
    for li, sym in atoms:
        head1 += f"    {sym}({ELEMENTS[sym][0]})"
        head2 += "    Stoich"
    lines.append(head1)
    lines.append(head2)
    for li, layer in enumerate(case.layers):
        tot = float(sum(layer.stoich.values()))
        cols = []
        for lj, sym in atoms:
            cols.append(_fmt(round(layer.stoich[sym] / tot, 6)) if lj == li else "0")
        lines.append(
            f'{li + 1} "{layer.name}" {_fmt(layer.width_A)} {_fmt(layer.density)} ' + " ".join(cols)
        )
    lines.append("0  Target layer phases (0=Solid, 1=Gas)")
    lines.append(" ".join("0" for _ in case.layers))
    lines.append("Target Compound Corrections (Bragg)")
    lines.append(" ".join("1" for _ in case.layers))
    lines.append("Individual target atom displacement energies (eV)")
    lines.append(" ".join(_fmt(ELEMENTS[s][4]) for _, s in atoms))
    lines.append("Individual target atom lattice binding energies (eV)")
    lines.append(" ".join(_fmt(ELEMENTS[s][5]) for _, s in atoms))
    lines.append("Individual target atom surface binding energies (eV)")
    lines.append(" ".join(_fmt(ELEMENTS[s][6]) for _, s in atoms))
    lines.append("Stopping Power Version (1=2011, 0=2011)")
    lines.append(" 0")
    return CRLF.join(lines) + CRLF


# ---------------------------------------------------------------------------
# SR Module stopping spot-checks
# ---------------------------------------------------------------------------
SR_IONS = ["H", "He", "B", "C", "N", "O", "Si", "P", "Cr", "Ga", "As", "Kr", "Sb", "Xe", "Au", "Bi"]
SR_ELEMENT_TARGETS = ["C", "Al", "Si", "Ti", "Fe", "Cu", "Ge", "Ag", "W", "Au"]
SR_COMPOUNDS = {
    "SiO2": (2.32, {"Si": 1, "O": 2}),
    "Al2O3": (3.98, {"Al": 2, "O": 3}),
    "SiC": (3.21, {"Si": 1, "C": 1}),
    "GaN": (6.15, {"Ga": 1, "N": 1}),
}
ELEMENT_DENSITY = {
    "C": 2.253, "Al": 2.702, "Si": 2.3212, "Ti": 4.519, "Fe": 7.8658, "Cu": 8.92,
    "Ge": 5.35, "Ag": 10.473, "W": 19.35, "Au": 19.311,
}


def sr_energies_keV(ion: str):
    """Energies (keV) on a 10-per-decade grid from 1 eV/u to 10 MeV/u, >= 10 eV total."""
    M1 = ELEMENTS[ion][3]
    out = []
    for k in range(-30, 41):
        e_u = 10.0 ** (k / 10.0)  # keV/u
        e = e_u * M1
        if e >= 0.01 - 1e-12:
            out.append(float(f"{e:.5g}"))
    return out


def sr_in(ion: str, target_label: str, density: float, comp: dict, energies) -> str:
    Z1, _, _, M1, _, _, _ = ELEMENTS[ion]
    lines = []
    lines.append("---Stopping/Range Input Data (Number-format: Period = Decimal Point)")
    lines.append("---Output File Name")
    lines.append("SR_OUTPUT.txt")
    lines.append("---Ion(Z), Ion Mass(u)")
    lines.append(f"{Z1} {_fmt(M1)}")
    lines.append("---Target Data: (Solid=0,Gas=1), Density(g/cm3), Compound Corr.")
    lines.append(f"0 {_fmt(density)} 1")
    lines.append("---Number of Target Elements")
    lines.append(f"{len(comp)}")
    lines.append("---Target Elements: (Z), Target name, Stoich, Target Mass(u)")
    for sym, n in comp.items():
        Z, name, Mnat, _, _, _, _ = ELEMENTS[sym]
        lines.append(f'{Z} "{name}" {_fmt(n)} {_fmt(Mnat)}')
    lines.append("---Output Stopping Units (1-8)")
    lines.append("7")
    lines.append("---Ion Energy : E-Min(keV), E-Max(keV)")
    lines.append("0 0")
    for e in energies:
        lines.append(_fmt(e))
    lines.append("0")
    return CRLF.join(lines) + CRLF


def main():
    cases_dir = HERE / "cases"
    cases_dir.mkdir(exist_ok=True)
    manifest = []
    for c in CASES:
        d = cases_dir / c.id
        d.mkdir(exist_ok=True)
        (d / "TRIM.IN").write_bytes(trim_in(c).encode("ascii"))
        manifest.append(
            {
                "id": c.id,
                "title": c.title,
                "group": c.group,
                "mode": c.mode,
                "ion": c.ion,
                "Z1": ELEMENTS[c.ion][0],
                "M1": ELEMENTS[c.ion][3],
                "energy_keV": c.energy_keV,
                "angle_deg": c.angle_deg,
                "ions": c.ions,
                "seed": c.seed,
                "layers": [
                    {"name": L.name, "width_A": L.width_A, "density": L.density, "stoich": L.stoich}
                    for L in c.layers
                ],
                "tags": c.tags,
            }
        )
    (cases_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

    sr_dir = HERE / "stopping"
    sr_dir.mkdir(exist_ok=True)
    sr_manifest = []
    for ion in SR_IONS:
        energies = sr_energies_keV(ion)
        for tgt in SR_ELEMENT_TARGETS:
            jid = f"{ion}_in_{tgt}"
            (sr_dir / f"{jid}.IN").write_bytes(
                sr_in(ion, tgt, ELEMENT_DENSITY[tgt], {tgt: 1}, energies).encode("ascii")
            )
            sr_manifest.append({"id": jid, "ion": ion, "target": tgt, "compound": False})
        for name, (rho, comp) in SR_COMPOUNDS.items():
            jid = f"{ion}_in_{name}"
            (sr_dir / f"{jid}.IN").write_bytes(sr_in(ion, name, rho, comp, energies).encode("ascii"))
            sr_manifest.append({"id": jid, "ion": ion, "target": name, "compound": True, "stoich": comp})
    (sr_dir / "manifest.json").write_text(json.dumps(sr_manifest, indent=2))
    print(f"Wrote {len(manifest)} TRIM cases and {len(sr_manifest)} SR Module jobs.")


if __name__ == "__main__":
    main()
