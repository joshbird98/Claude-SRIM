#!/usr/bin/env python3
"""Quick ion-implantation answers with STRATA (SRIM-2013 physics, amorphous targets).

  implant.py range    ION ENERGY TARGET    depth, straggling, peak, percentiles, damage
  implant.py energy   ION DEPTH TARGET     energy that puts the projected range (or --peak) at DEPTH
  implant.py mask     ION ENERGY TARGET    thickness that stops 99 / 99.9 / 99.99 % of the ions
  implant.py sweep    ION E1,E2,.. TARGET  range, straggling and damage against energy
  implant.py stopping ION TARGET E1,E2,..  electronic and nuclear stopping powers

ION      symbol, name or isotope (B, boron, Si-28, 28Si), or a molecule (N2, 15N2, 13CO2, BF2, C2N3)
ENERGY   keV; for a molecule, the whole molecule's energy (its atoms share it by mass)
DEPTH    with a unit: 30nm, 0.2um, 500A
TARGET   layers from the surface, separated by '/', each FORMULA_OR_MATERIAL[:THICKNESS][:DENSITY]
         e.g.  Si   sapphire   diamond   "SiO2:20nm/Si"   "Al2O3:50nm:3.95/Si"   "28Si"
         The last layer may leave out its thickness: it is then made thick enough to stop the ions.

Options: --ions N  --angle DEG  --mode quick|full|monolayer|ions-only  --fluence IONS_PER_CM2
         --seed N  --save DIR (report.html, profiles.csv, summary.json)  --json
         energy: --peak, and --species X to aim one kind of atom of a molecule (default: the first)
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time

import numpy as np

# name -> (formula, density g/cm3, label). Densities are typical bulk values; thin films can differ.
MATERIALS = {
    "silicon": ("Si", None, "Si"), "si": ("Si", None, "Si"),
    "germanium": ("Ge", None, "Ge"),
    "diamond": ("C", 3.515, "diamond"), "graphite": ("C", 2.253, "graphite"),
    "sapphire": ("Al2O3", 3.98, "sapphire"), "alumina": ("Al2O3", 3.98, "Al2O3"),
    "quartz": ("SiO2", 2.65, "quartz"), "fused silica": ("SiO2", 2.20, "SiO2"),
    "thermal oxide": ("SiO2", 2.20, "SiO2"), "oxide": ("SiO2", 2.20, "SiO2"), "silica": ("SiO2", 2.20, "SiO2"),
    "silicon nitride": ("Si3N4", 3.17, "Si3N4"), "nitride": ("Si3N4", 3.17, "Si3N4"),
    "silicon carbide": ("SiC", 3.21, "SiC"), "gallium nitride": ("GaN", 6.15, "GaN"),
    "gallium arsenide": ("GaAs", 5.317, "GaAs"), "indium phosphide": ("InP", 4.81, "InP"),
    "aluminium nitride": ("AlN", 3.26, "AlN"), "aluminum nitride": ("AlN", 3.26, "AlN"),
    "zinc oxide": ("ZnO", 5.61, "ZnO"), "rutile": ("TiO2", 4.23, "TiO2"), "hafnia": ("HfO2", 9.68, "HfO2"),
    "magnesium oxide": ("MgO", 3.58, "MgO"), "lithium niobate": ("LiNbO3", 4.65, "LiNbO3"),
    "calcium fluoride": ("CaF2", 3.18, "CaF2"), "pmma": ("C5H8O2", 1.18, "PMMA"),
    "kapton": ("C22H10N2O5", 1.42, "Kapton"), "mylar": ("C10H8O4", 1.39, "Mylar"), "water": ("H2O", 1.00, "H2O"),
}
# default densities for compound formulas typed directly
FORMULA_DENSITY = {"Al2O3": 3.98, "SiO2": 2.20, "Si3N4": 3.17, "SiC": 3.21, "GaN": 6.15, "GaAs": 5.317,
                   "InP": 4.81, "AlN": 3.26, "ZnO": 5.61, "TiO2": 4.23, "HfO2": 9.68, "MgO": 3.58,
                   "LiNbO3": 4.65, "CaF2": 3.18, "C5H8O2": 1.18, "C22H10N2O5": 1.42, "C10H8O4": 1.39,
                   "H2O": 1.00, "Ta2O5": 8.2, "Y2O3": 5.01, "ZrO2": 5.68, "SrTiO3": 5.12, "Ga2O3": 5.88}

_UNITS = {"a": 1.0, "nm": 10.0, "um": 1e4, "µm": 1e4, "mm": 1e7}


def depth_A(text: str) -> float:
    m = re.fullmatch(r"\s*([\d.eE+-]+)\s*([a-zA-ZµÅ]*)\s*", text)
    if not m:
        raise SystemExit(f"cannot read the depth '{text}' (use e.g. 30nm, 0.2um, 500A)")
    unit = (m.group(2) or "nm").lower().replace("å", "a")
    if unit not in _UNITS:
        raise SystemExit(f"unknown unit in '{text}'")
    return float(m.group(1)) * _UNITS[unit]


def parse_formula(text: str) -> list:
    """'Al2O3' -> [('Al', 2), ('O', 3)]; '28Si' -> [('Si-28', 1)]."""
    out, pos = [], 0
    s = text.replace(" ", "")
    while pos < len(s):
        m = re.compile(r"(\d+)?([A-Z][a-z]?)(\d*\.?\d*)").match(s, pos)
        if not m or m.end() == pos:
            raise SystemExit(f"cannot read the formula '{text}'")
        a, sym, n = m.groups()
        out.append((f"{sym}-{a}" if a else sym, float(n) if n else 1.0))
        pos = m.end()
    return out


def parse_target(spec: str):
    import strata

    layers = []
    parts = [p.strip() for p in spec.split("/") if p.strip()]
    for i, part in enumerate(parts):
        bits = [b.strip() for b in part.split(":")]
        key = bits[0]
        name = None
        if key.lower() in MATERIALS:
            formula, dens, name = MATERIALS[key.lower()]
        else:
            formula, dens = key, FORMULA_DENSITY.get(key)
        comp = parse_formula(formula)
        thick = bits[1] if len(bits) > 1 and bits[1] else None
        if len(bits) > 2 and bits[2]:
            dens = float(bits[2])
        if thick is None:
            if i != len(parts) - 1:
                raise SystemExit(f"layer '{part}' needs a thickness (only the last layer can leave it out)")
            thick = "auto"
        elif not thick.lower() == "auto":
            thick = f"{depth_A(thick):g} A"
        if dens is None and len(comp) > 1:
            raise SystemExit(f"'{key}' needs a density: write it as {key}:THICKNESS:DENSITY (g/cm3)")
        layers.append(strata.Layer(name=name or key, thickness=thick, density=dens,
                                   elements=[strata.Element(element=e, fraction=f) for e, f in comp]))
    return layers


def is_molecule(ion: str) -> bool:
    try:
        from strata.molecule import is_molecule as check
    except ImportError:  # STRATA older than 0.3 has no molecular ions
        return False
    return check(ion)


def make_job(ion, energy, target, a):
    import strata

    try:
        species = strata.Ion(species=ion, energy_keV=energy, angle_deg=a.angle)
    except Exception as exc:
        hint = ""
        if re.fullmatch(r"(\d*[A-Z][a-z]?\d*){2,}|\d*[A-Z][a-z]?[2-9]", ion.strip()) and not is_molecule("N2"):
            hint = " (molecules need STRATA 0.3 or newer: run setup_strata.py, which installs the bundled wheel)"
        raise SystemExit(f"cannot use the ion '{ion}': {exc}{hint}")
    return strata.Job(ion=species, target=parse_target(target),
                      simulation=strata.Simulation(mode=a.mode, ions=a.ions, seed=a.seed))


def run(job):
    import strata

    t0 = time.time()
    res = strata.run(job)
    return res, time.time() - t0


def smooth_peak_depth(res) -> float:
    """Depth of the profile maximum: smoothed, then refined with a parabola through the top three points."""
    y = res.profile("ions").values
    w = max(5, len(y) // 15) | 1
    ys = np.convolve(y, np.ones(w) / w, mode="same")
    i = int(np.argmax(ys))
    off = 0.0
    if 0 < i < len(ys) - 1:
        y0, y1, y2 = ys[i - 1], ys[i], ys[i + 1]
        d = y0 - 2 * y1 + y2
        off = min(max(0.5 * (y0 - y2) / d, -1.0), 1.0) if d != 0 else 0.0
    return float(res.depth_A[i] + off * res.bin_width_A)


def penetration(res) -> np.ndarray:
    """Depth reached by every ion: stopped ions where they stopped, backscattered 0, transmitted inf."""
    d = res.final_xyz[:, 0].copy()
    d[res.back_mask] = 0.0
    d[res.trans_mask] = np.inf
    return d


def stats(res, fluence=None) -> dict:
    from strata.output.tables import dpa_profile

    rs = res.range_stats
    rp = rs["projected"]
    stopped = res.final_xyz[res.stopped_mask, 0]
    pct = {str(q): float(np.percentile(stopped, q)) / 10 for q in (50, 90, 99, 99.9)} if stopped.size else {}
    conc = res.profile("ions").values  # (atoms/cm3)/(atoms/cm2)
    out = {
        "ion": res.ion["symbol"], "ion_mass_u": res.ion["mass"], "energy_keV": res.job.ion.energy_keV,
        "angle_deg": res.job.ion.angle_deg,
        "target": [{"name": la.name, "thickness_nm": la.thickness_A / 10, "density_g_cm3": la.density}
                   for la in res.job.target],
        "mode": res.job.simulation.mode, "ions": res.n_ions, "seconds": round(res.elapsed_s, 2),
        "projected_range_nm": rp["mean"] / 10, "projected_range_sem_nm": rp["sem"] / 10,
        "straggling_nm": rp["std"] / 10, "skewness": rp["skewness"], "kurtosis": rp["kurtosis"],
        "peak_depth_nm": smooth_peak_depth(res) / 10, "depth_percentiles_nm": pct,
        "lateral_straggling_nm": rs["lateral_straggling"] / 10, "radial_range_nm": rs["radial"]["mean"] / 10,
        "backscattered_pct": 100 * res.fractions["backscattered"], "transmitted_pct": 100 * res.fractions["transmitted"],
        "peak_concentration_per_fluence_cm-1": float(conc.max()),
    }
    if res.job.simulation.mode != "ions-only":
        out["vacancies_per_ion"] = res.damage()["vacancies_per_ion"]
    if res.job.simulation.mode in ("full", "monolayer"):
        out["sputtering_yield"] = res.sputtering()["total_yield"]
    if fluence:
        out["fluence_cm-2"] = fluence
        out["peak_concentration_cm-3"] = float(conc.max() * fluence)
        if res.job.simulation.mode != "ions-only":
            out["peak_dpa"] = float(dpa_profile(res, fluence).max())
    return out


def mol_stats(res, fluence=None) -> dict:
    """A molecular run: each kind of atom as in stats(), plus per-molecule damage and sibling distances."""
    from strata.output.tables import dpa_profile

    out = {
        "molecule": res.job.ion.species, "molecule_mass_u": res.ion["mass"], "energy_keV": res.job.ion.energy_keV,
        "angle_deg": res.job.ion.angle_deg,
        "target": [{"name": la.name, "thickness_nm": la.thickness_A / 10, "density_g_cm3": la.density}
                   for la in res.job.target],
        "mode": res.job.simulation.mode, "molecules": res.n_molecules, "seconds": round(res.elapsed_s, 2),
        "fragments": [],
    }
    for f, part in zip(res.fragments, res.parts):
        s = stats(part, fluence * f.count if fluence else None)  # this kind of atom; concentration at the molecule fluence
        s.update(ion=f.species, count_per_molecule=f.count, energy_keV=f.energy_keV)
        out["fragments"].append(s)
    if res.job.simulation.mode != "ions-only":
        out["vacancies_per_molecule"] = res.damage()["vacancies_per_ion"]
    if res.job.simulation.mode in ("full", "monolayer"):
        out["sputtering_yield_per_molecule"] = res.sputtering()["total_yield"]
    out["sibling_pairs"] = res.sibling_stats()
    if fluence:
        out["fluence_molecules_cm-2"] = fluence
        if res.job.simulation.mode != "ions-only":
            out["peak_dpa"] = float(dpa_profile(res, fluence).max())
        multi = [f.species for f in res.fragments if f.count > 1]
        if multi and res.n_molecules:
            out["neighbours"] = res.neighbours(fluence, species=multi[0])
    return out


def mol_header(res):
    j = res.job
    import strata

    tgt = " / ".join(f"{la.name} {L(la.thickness_A / 10)} ({la.density:g} g/cm³)" for la in j.target)
    ang = f" at {j.ion.angle_deg:g}°" if j.ion.angle_deg else ""
    shares = ", ".join(f"{f.count} × {f.species} at {f.energy_keV:.4g} keV" for f in res.fragments)
    return (f"STRATA {strata.__version__} (SRIM-2013 physics, amorphous target), {j.simulation.mode} mode, "
            f"{res.n_molecules:,} molecules, {res.elapsed_s:.1f} s\n{j.ion.species} ({res.ion['mass']:.3f} u), "
            f"{j.ion.energy_keV:g} keV{ang} into {tgt}\nThe molecule breaks up at the surface and its atoms travel "
            f"independently from the same point, each with its share of the energy by mass: {shares}.")


def print_molecule(s, res):
    print(mol_header(res))
    for f in s["fragments"]:
        print(f"  {f['ion']:>4} ×{f['count_per_molecule']}  {f['energy_keV']:7.4g} keV   Rp {L(f['projected_range_nm'])}   "
              f"ΔRp {L(f['straggling_nm'])}   peak {L(f['peak_depth_nm'])}   lateral {L(f['lateral_straggling_nm'])}   "
              f"backscattered {f['backscattered_pct']:.2f} %")
    if "vacancies_per_molecule" in s:
        how = "Kinchin-Pease estimate" if s["mode"] == "quick" else "full cascades"
        print(f"  Vacancies per molecule {s['vacancies_per_molecule']:,.4g}   ({how})")
    if "sputtering_yield_per_molecule" in s:
        print(f"  Sputtering yield       {s['sputtering_yield_per_molecule']:.3g} atoms/molecule")
    for k, v in s["sibling_pairs"].items():
        w = v["fraction_within_nm"]
        print(f"  Atoms of one molecule, {k}: median {L(v['median_nm'])} apart (10-90 %: {L(v['p10_nm'])} to "
              f"{L(v['p90_nm'])}); within 5 / 10 / 20 nm: {w['5']:.0%} / {w['10']:.0%} / {w['20']:.0%}")
    if "fluence_molecules_cm-2" in s:
        fl = s["fluence_molecules_cm-2"]
        peaks = "; ".join(f"{f['ion']} {f['peak_concentration_cm-3']:.3g} cm⁻³" for f in s["fragments"])
        print(f"  Peak concentration at {fl:.3g} molecules/cm²: {peaks}")
        if "peak_dpa" in s:
            print(f"  Peak damage            {s['peak_dpa']:.3g} dpa")
        nb = s.get("neighbours")
        if nb:
            print(f"  At that fluence {nb['within_nm']['10']:.1%} of {nb['species']} atoms have another {nb['species']} "
                  f"within 10 nm ({nb['nearest_is_sibling']['10']:.1%} from the same molecule); implanted as single "
                  f"atoms, {nb['within_nm_as_single_atoms']['10']:.1%} would")
    else:
        peaks = "; ".join(f"{f['ion']} {f['peak_concentration_per_fluence_cm-1'] * f['count_per_molecule']:.3g}"
                          for f in s["fragments"])
        print(f"  Peak concentration per molecule/cm² (cm⁻³): {peaks}   (add --fluence for absolute values)")
    if any(f["transmitted_pct"] > 1 for f in s["fragments"]):
        print("  ! many atoms passed through the target: make the last layer thicker (or leave out its thickness)")


def L(nm):
    if nm is None or not math.isfinite(nm):
        return "–"
    return f"{nm / 1000:.4g} µm" if abs(nm) >= 1000 else f"{nm:.4g} nm"


def header(res):
    j = res.job
    tgt = " / ".join(f"{la.name} {L(la.thickness_A / 10)} ({la.density:g} g/cm³)" for la in j.target)
    ang = f" at {j.ion.angle_deg:g}°" if j.ion.angle_deg else ""
    import strata

    return (f"STRATA {strata.__version__} (SRIM-2013 physics, amorphous target), {j.simulation.mode} mode, "
            f"{res.n_ions:,} ions, {res.elapsed_s:.1f} s\n{res.ion['symbol']} ({res.ion['mass']:.3f} u), "
            f"{j.ion.energy_keV:g} keV{ang} into {tgt}")


def print_range(s, res):
    print(header(res))
    print(f"  Projected range Rp     {L(s['projected_range_nm'])}   (±{s['projected_range_sem_nm']:.2g} nm statistical)")
    print(f"  Range straggling ΔRp   {L(s['straggling_nm'])}   (skewness {s['skewness']:.2f}, kurtosis {s['kurtosis']:.2f})")
    print(f"  Peak of the profile    {L(s['peak_depth_nm'])}")
    p = s["depth_percentiles_nm"]
    if p:
        print(f"  50/90/99/99.9 % of the stopped ions lie shallower than "
              f"{L(p['50'])} / {L(p['90'])} / {L(p['99'])} / {L(p['99.9'])}")
    print(f"  Lateral straggling     {L(s['lateral_straggling_nm'])}   (mean radial distance {L(s['radial_range_nm'])})")
    print(f"  Backscattered {s['backscattered_pct']:.2f} %, transmitted {s['transmitted_pct']:.2f} %")
    if "vacancies_per_ion" in s:
        how = "Kinchin-Pease estimate" if s["mode"] == "quick" else "full cascades"
        print(f"  Vacancies per ion      {s['vacancies_per_ion']:,.4g}   ({how})")
    if "sputtering_yield" in s:
        print(f"  Sputtering yield       {s['sputtering_yield']:.3g} atoms/ion")
    k = s["peak_concentration_per_fluence_cm-1"]
    if "fluence_cm-2" in s:
        print(f"  Peak concentration     {s['peak_concentration_cm-3']:.3g} cm⁻³ at {s['fluence_cm-2']:.3g} ions/cm²")
        if "peak_dpa" in s:
            print(f"  Peak damage            {s['peak_dpa']:.3g} dpa")
    else:
        print(f"  Peak concentration     {k:.3g} cm⁻³ per ion/cm² (e.g. {k * 1e15:.3g} cm⁻³ at 1e15 ions/cm²)")
    if s["transmitted_pct"] > 1:
        print("  ! many ions passed through the target: make the last layer thicker (or leave out its thickness)")


def cmd_range(a):
    res, _ = run(make_job(a.ion, float(a.energy), a.target, a))
    save(a, res)
    if getattr(res, "is_molecular", False):
        s = mol_stats(res, a.fluence)
        print(json.dumps(s, indent=2)) if a.json else print_molecule(s, res)
        return
    s = stats(res, a.fluence)
    print(json.dumps(s, indent=2)) if a.json else print_range(s, res)


def find_energy(a, ion_species, target_A):
    """Energy [keV] of a single atom whose projected range (or profile peak) is at target_A."""
    from strata.physics.stopping import csda_path_A

    tol = 0.03 if a.peak else 0.01

    def measure(E, ions=10000 if a.peak else 4000):
        b = argparse.Namespace(**vars(a))
        b.ions, b.mode = ions, "ions-only"
        res, _ = run(make_job(ion_species, E, a.target, b))
        return (smooth_peak_depth(res) if a.peak else res.range_stats["projected"]["mean"]), res

    # first guess from the CSDA path length in the layer at that depth
    layers = parse_target(a.target)
    import strata

    ion = strata.Ion(species=ion_species, energy_keV=1).resolved()
    x, lay = 0.0, layers[-1]
    for la in layers[:-1]:
        x += la.thickness_A
        if x >= target_A:
            lay = la
            break
    els = [e.resolved() for e in lay.elements]

    def path(E):
        return csda_path_A(ion["Z"], ion["mass"], E, [e["Z"] for e in els], [e["mass"] for e in els],
                           [e["fraction"] for e in els], lay.density)

    lo, hi = 1e-3, 1e5
    for _ in range(60):
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if path(mid) < target_A else (lo, mid)
    E = math.sqrt(lo * hi) * 1.5
    pts = []
    for _ in range(10):
        r, _ = measure(E)
        pts.append((E, r))
        if abs(r - target_A) / target_A < tol:
            break
        if len(pts) == 1:
            Enew = E * (target_A / r) ** 1.25
        else:
            near = sorted(pts, key=lambda p: abs(math.log(p[1] / target_A)))[:2]
            (E1, r1), (E2, r2) = near
            b = (math.log(r2) - math.log(r1)) / (math.log(E2) - math.log(E1)) if E1 != E2 else 0.8
            b = min(max(b, 0.3), 1.5)
            Enew = math.exp(math.log(E1) + (math.log(target_A) - math.log(r1)) / b)
        E = min(max(Enew, E / 4), E * 4)
    return E


def cmd_energy(a):
    target_A = depth_A(a.depth)
    if is_molecule(a.ion):
        from strata.molecule import fragments

        frags = fragments(a.ion, 1.0)  # at 1 keV, each energy is that atom's share
        want = a.species or frags[0].species
        f = next((f for f in frags if f.species == want or f.symbol == want), None)
        if f is None:
            raise SystemExit(f"{a.ion} has no {want}: choose --species from {', '.join(g.species for g in frags)}")
        E = float(f"{find_energy(a, f.species, target_A) / f.energy_keV:.3g}")
        res, _ = run(make_job(a.ion, E, a.target, a))
        s = mol_stats(res, a.fluence)
        s.update(requested_depth_nm=target_A / 10, matched=("peak depth" if a.peak else "projected range") + " of "
                 + f.species)
        save(a, res)
        if a.json:
            print(json.dumps(s, indent=2))
            return
        k = [g.species for g in res.fragments].index(f.species)
        got = s["fragments"][k]["peak_depth_nm" if a.peak else "projected_range_nm"]
        note = "; a Monte Carlo peak position is only good to about ±3 %" if a.peak else ""
        print(f"Energy of {a.ion} for a {f.species} {'profile peak' if a.peak else 'projected range'} at "
              f"{L(target_A / 10)}: about {E:g} keV, which gives each {f.species} {E * f.energy_keV:.3g} keV "
              f"(Rp {L(got)}{note})\n")
        print_molecule(s, res)
        return
    E = float(f"{find_energy(a, a.ion, target_A):.3g}")
    res, _ = run(make_job(a.ion, E, a.target, a))
    s = stats(res, a.fluence)
    s["requested_depth_nm"] = target_A / 10
    s["matched"] = "peak depth" if a.peak else "projected range"
    save(a, res)
    if a.json:
        print(json.dumps(s, indent=2))
        return
    got = s["peak_depth_nm"] if a.peak else s["projected_range_nm"]
    note = "; a Monte Carlo peak position is only good to about ±3 %" if a.peak else ""
    print(f"Energy for a {'profile peak' if a.peak else 'projected range'} at {L(target_A / 10)}: about {E:g} keV "
          f"(gives {L(got)}{note})\n")
    print_range(s, res)


def cmd_mask(a):
    res, _ = run(make_job(a.ion, float(a.energy), a.target, a))
    mol = getattr(res, "is_molecular", False)
    d = penetration(res)  # for a molecule: every atom of every molecule
    n = len(d)
    what = "atoms" if mol else "ions"
    print(mol_header(res) if mol else header(res))
    for f in (0.99, 0.999, 0.9999):
        t = float(np.quantile(d, f))
        reliable = (1 - f) * n >= 10
        note = "" if reliable else f"   (rough: needs ≥{round(10 / (1 - f)):,} {what}; rerun with --ions)"
        print(f"  Stops {100 * f:g} % of the {what}: {L(t / 10)}{note}")
    if mol:
        deep = ", ".join(f"{f.species} {L(float(np.quantile(penetration(p), 0.999)) / 10)}"
                         for f, p in zip(res.fragments, res.parts))
        print(f"  99.9 % depth of each kind of atom: {deep}")
    print(f"  (deepest of {n:,} {what}: {L(float(np.max(d[np.isfinite(d)])) / 10)}; amorphous material, no channelling)")
    if res.trans_mask.any():
        print("  ! some ions passed through: give the layer no thickness so it is sized automatically")


def cmd_sweep(a):
    energies = [float(x) for x in a.energies.split(",") if x.strip()]
    if is_molecule(a.ion):
        return sweep_molecule(a, energies)
    rows = []
    for E in energies:
        res, _ = run(make_job(a.ion, E, a.target, a))
        rows.append(stats(res, a.fluence))
    if a.json:
        print(json.dumps(rows, indent=2))
        return
    print(header(res).split("\n")[0])
    print(f"{rows[0]['ion']} into {' / '.join(t['name'] for t in rows[0]['target'])}")
    head = f"{'E (keV)':>9} {'Rp (nm)':>10} {'ΔRp (nm)':>10} {'peak (nm)':>10} {'lateral (nm)':>13} {'vac/ion':>9} {'back %':>7}"
    if a.fluence:
        head += f" {'peak cm⁻³':>11}"
    print(head)
    for s in rows:
        line = (f"{s['energy_keV']:9.4g} {s['projected_range_nm']:10.4g} {s['straggling_nm']:10.4g} "
                f"{s['peak_depth_nm']:10.4g} {s['lateral_straggling_nm']:13.4g} {s.get('vacancies_per_ion', 0):9.4g} "
                f"{s['backscattered_pct']:7.2f}")
        if a.fluence:
            line += f" {s['peak_concentration_cm-3']:11.3g}"
        print(line)


def sweep_molecule(a, energies):
    rows = []
    for E in energies:
        res, _ = run(make_job(a.ion, E, a.target, a))
        rows.append(mol_stats(res, a.fluence))
    if a.json:
        print(json.dumps(rows, indent=2))
        return
    print(mol_header(res).split("\n")[0])
    print(f"{a.ion} into {' / '.join(t['name'] for t in rows[0]['target'])}; energies are per molecule")
    sp = [f["ion"] for f in rows[0]["fragments"]]
    keys = list(rows[0]["sibling_pairs"])
    same = [k for k in keys if len(set(k.split("–"))) == 1]  # N–N, O–O: atoms of the same kind
    pairs = (same or keys)[:3]
    head = f"{'E (keV)':>9}" + "".join(f" {'Rp ' + x + ' (nm)':>13} {'ΔRp':>7}" for x in sp)
    head += f" {'vac/molecule':>13}" + "".join(f" {'apart ' + k + ' (nm)':>18}" for k in pairs)
    print(head)
    for s in rows:
        cells = [f" {f['projected_range_nm']:13.4g} {f['straggling_nm']:7.3g}" for f in s["fragments"]]
        line = f"{s['energy_keV']:9.4g}" + "".join(cells)
        line += f" {s.get('vacancies_per_molecule', 0):13.4g}"
        line += "".join(f" {s['sibling_pairs'][k]['median_nm']:18.3g}" for k in pairs)
        print(line)
    if pairs:
        print("(apart = median distance between those two atoms of one molecule, once both have stopped)")


def stopping_rows(species, layer, E_eV):
    import strata
    from strata.physics import stopping as S

    ion = strata.Ion(species=species, energy_keV=1).resolved()
    els = [e.resolved() for e in layer.elements]
    fr = np.array([e["fraction"] for e in els], float)
    fr /= fr.sum()
    se = S.bragg_xs(ion["Z"], ion["mass"], [e["Z"] for e in els], fr, E_eV, "srim13", layer.compound_correction)
    sn = sum(f * S.nuclear_xs(ion["Z"], ion["mass"], e["Z"], e["mass"], E_eV) for f, e in zip(fr, els))
    N = layer.density * 0.60221408 / float(np.dot(fr, [e["mass"] for e in els]))  # atoms per cubic Angstrom
    rows = [{"energy_keV": e / 1000, "Se_eV_per_1e15_atoms_cm2": float(x), "Sn_eV_per_1e15_atoms_cm2": float(y),
             "Se_keV_um": float(x * 100 * N), "Sn_keV_um": float(y * 100 * N)} for e, x, y in zip(E_eV, se, sn)]
    return ion, rows


def print_stopping(ion, layer, rows, note=""):
    print(f"Stopping of {ion['symbol']} ({ion['mass']:.3f} u) in {layer.name} ({layer.density:g} g/cm³), "
          f"SRIM-2013 electronic + ZBL nuclear{note}")
    print(f"{'E (keV)':>10} {'Se':>9} {'Sn':>9}   eV/(1e15 at/cm²)   {'Se':>9} {'Sn':>9}   keV/µm")
    for r in rows:
        print(f"{r['energy_keV']:10.4g} {r['Se_eV_per_1e15_atoms_cm2']:9.4g} {r['Sn_eV_per_1e15_atoms_cm2']:9.4g}"
              f"{'':21}{r['Se_keV_um']:9.4g} {r['Sn_keV_um']:9.4g}")


def cmd_stopping(a):
    layer = parse_target(a.target)[0]
    E = np.array([float(x) for x in a.energies.split(",")]) * 1000.0
    if is_molecule(a.ion):  # stopping belongs to atoms: each kind at its share of the molecule's energy
        from strata.molecule import fragments

        out = []
        for f in fragments(a.ion, 1.0):
            ion, rows = stopping_rows(f.species, layer, E * f.energy_keV)
            for r, e in zip(rows, E):
                r["molecule_energy_keV"] = e / 1000
            out.append({"ion": ion["symbol"], "count_per_molecule": f.count, "energy_share": f.energy_keV, "table": rows})
            if not a.json:
                print_stopping(ion, layer, rows, f"; {f.species} from {a.ion} (energies are its share)")
                print()
        if a.json:
            print(json.dumps({"molecule": a.ion, "target": layer.name, "density": layer.density, "atoms": out}, indent=2))
        else:
            print(f"A molecule's atoms slow down independently; each table is one atom of {a.ion} at its share of "
                  "the molecule's energy (by mass).")
        return
    ion, rows = stopping_rows(a.ion, layer, E)
    if a.json:
        print(json.dumps({"ion": ion["symbol"], "target": layer.name, "density": layer.density, "table": rows}, indent=2))
        return
    print_stopping(ion, layer, rows)


def save(a, res):
    if a.save:
        from strata.output import write_outputs

        files = write_outputs(res, a.save, ["report", "csv", "json"], a.fluence)
        print(f"(saved {', '.join(files)} in {a.save})", file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, ions):
        sp.add_argument("--ions", type=int, default=ions)
        sp.add_argument("--angle", type=float, default=0.0)
        sp.add_argument("--mode", default="quick", choices=["quick", "full", "monolayer", "ions-only"])
        sp.add_argument("--fluence", type=float)
        sp.add_argument("--seed", type=int, default=1)
        sp.add_argument("--save")
        sp.add_argument("--json", action="store_true")

    s = sub.add_parser("range")
    s.add_argument("ion"), s.add_argument("energy"), s.add_argument("target")
    common(s, 20000)
    s = sub.add_parser("energy")
    s.add_argument("ion"), s.add_argument("depth"), s.add_argument("target")
    s.add_argument("--peak", action="store_true", help="match the profile peak instead of the projected range")
    s.add_argument("--species", help="for a molecule: which kind of atom to put at DEPTH (default: the first)")
    common(s, 20000)
    s = sub.add_parser("mask")
    s.add_argument("ion"), s.add_argument("energy"), s.add_argument("target")
    common(s, 50000)
    s = sub.add_parser("sweep")
    s.add_argument("ion"), s.add_argument("energies"), s.add_argument("target")
    common(s, 10000)
    s = sub.add_parser("stopping")
    s.add_argument("ion"), s.add_argument("target"), s.add_argument("energies")
    s.add_argument("--json", action="store_true")
    a = p.parse_args()
    {"range": cmd_range, "energy": cmd_energy, "mask": cmd_mask, "sweep": cmd_sweep, "stopping": cmd_stopping}[a.cmd](a)


if __name__ == "__main__":
    main()
