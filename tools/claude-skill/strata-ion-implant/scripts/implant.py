#!/usr/bin/env python3
"""Quick ion-implantation answers with STRATA (SRIM-2013 physics, amorphous targets).

  implant.py range    ION ENERGY TARGET    depth, straggling, peak, percentiles, damage
  implant.py energy   ION DEPTH TARGET     energy that puts the projected range (or --peak) at DEPTH
  implant.py mask     ION ENERGY TARGET    thickness that stops 99 / 99.9 / 99.99 % of the ions
  implant.py sweep    ION E1,E2,.. TARGET  range, straggling and damage against energy
  implant.py stopping ION TARGET E1,E2,..  electronic and nuclear stopping powers

ION      symbol, name or isotope: B, boron, Si-28, 28Si
ENERGY   keV per atom (molecular ions: split the energy by mass first)
DEPTH    with a unit: 30nm, 0.2um, 500A
TARGET   layers from the surface, separated by '/', each FORMULA_OR_MATERIAL[:THICKNESS][:DENSITY]
         e.g.  Si   sapphire   diamond   "SiO2:20nm/Si"   "Al2O3:50nm:3.95/Si"   "28Si"
         The last layer may leave out its thickness: it is then made thick enough to stop the ions.

Options: --ions N  --angle DEG  --mode quick|full|monolayer|ions-only  --fluence IONS_PER_CM2
         --seed N  --save DIR (report.html, profiles.csv, summary.json)  --json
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


def make_job(ion, energy, target, a):
    import strata

    return strata.Job(ion=strata.Ion(species=ion, energy_keV=energy, angle_deg=a.angle),
                      target=parse_target(target),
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
    s = stats(res, a.fluence)
    save(a, res)
    print(json.dumps(s, indent=2)) if a.json else print_range(s, res)


def cmd_energy(a):
    from strata.physics.stopping import csda_path_A

    target_A = depth_A(a.depth)
    tol = 0.03 if a.peak else 0.01

    def measure(E, ions=10000 if a.peak else 4000):
        b = argparse.Namespace(**vars(a))
        b.ions, b.mode = ions, "ions-only"
        res, _ = run(make_job(a.ion, E, a.target, b))
        return (smooth_peak_depth(res) if a.peak else res.range_stats["projected"]["mean"]), res

    # first guess from the CSDA path length in the layer at that depth
    layers = parse_target(a.target)
    import strata

    ion = strata.Ion(species=a.ion, energy_keV=1).resolved()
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
    E = float(f"{E:.3g}")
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
    d = penetration(res)
    n = len(d)
    print(header(res))
    for f in (0.99, 0.999, 0.9999):
        t = float(np.quantile(d, f))
        reliable = (1 - f) * n >= 10
        note = "" if reliable else f"   (rough: needs ≥{int(10 / (1 - f)):,} ions; rerun with --ions)"
        print(f"  Stops {100 * f:g} % of the ions: {L(t / 10)}{note}")
    print(f"  (deepest ion of {n:,}: {L(float(np.max(d[np.isfinite(d)])) / 10)}; amorphous material, no channelling)")
    if res.trans_mask.any():
        print("  ! some ions passed through: give the layer no thickness so it is sized automatically")


def cmd_sweep(a):
    energies = [float(x) for x in a.energies.split(",") if x.strip()]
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


def cmd_stopping(a):
    import strata
    from strata.physics import stopping as S

    ion = strata.Ion(species=a.ion, energy_keV=1).resolved()
    layer = parse_target(a.target)[0]
    els = [e.resolved() for e in layer.elements]
    fr = np.array([e["fraction"] for e in els], float)
    fr /= fr.sum()
    E = np.array([float(x) for x in a.energies.split(",")]) * 1000.0
    se = S.bragg_xs(ion["Z"], ion["mass"], [e["Z"] for e in els], fr, E, "srim13", layer.compound_correction)
    sn = sum(f * S.nuclear_xs(ion["Z"], ion["mass"], e["Z"], e["mass"], E) for f, e in zip(fr, els))
    N = layer.density * 0.60221408 / float(np.dot(fr, [e["mass"] for e in els]))  # atoms per cubic Angstrom
    rows = [{"energy_keV": e / 1000, "Se_eV_per_1e15_atoms_cm2": float(x), "Sn_eV_per_1e15_atoms_cm2": float(y),
             "Se_keV_um": float(x * 100 * N), "Sn_keV_um": float(y * 100 * N)} for e, x, y in zip(E, se, sn)]
    if a.json:
        print(json.dumps({"ion": ion["symbol"], "target": layer.name, "density": layer.density, "table": rows}, indent=2))
        return
    print(f"Stopping of {ion['symbol']} ({ion['mass']:.3f} u) in {layer.name} ({layer.density:g} g/cm³), "
          "SRIM-2013 electronic + ZBL nuclear")
    print(f"{'E (keV)':>10} {'Se':>9} {'Sn':>9}   eV/(1e15 at/cm²)   {'Se':>9} {'Sn':>9}   keV/µm")
    for r in rows:
        print(f"{r['energy_keV']:10.4g} {r['Se_eV_per_1e15_atoms_cm2']:9.4g} {r['Sn_eV_per_1e15_atoms_cm2']:9.4g}"
              f"{'':21}{r['Se_keV_um']:9.4g} {r['Sn_keV_um']:9.4g}")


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
