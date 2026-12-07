"""Automatic HTML reports for single runs and batches (self-contained, work offline)."""

from __future__ import annotations

import html
import json
import math
import time
from pathlib import Path

import numpy as np

from ..output.tables import fluence_warnings
from ..results import atom_groups, summed_profile
from .assets import CSS, JS


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return [_clean(v) for v in o.tolist()]
    if isinstance(o, (np.floating, float)):
        o = float(o)
        return o if math.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    return o


def page(title: str, subtitle: str, data: dict) -> str:
    """Wrap report data in a self-contained HTML page."""
    blob = json.dumps(_clean(data), separators=(",", ":")).replace("</", "<\\/")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head>
<body><div class="viz-root"><div class="wrap">
<h1>{html.escape(title)}</h1>
<div class="sub">{html.escape(subtitle)}</div>
<div id="content"></div>
</div></div>
<script id="report-data" type="application/json">{blob}</script>
<script>{JS}</script>
</body></html>"""


_SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def sci(v: float, digits: int = 2) -> str:
    """1.23e+19 -> '1.2 × 10¹⁹' (plain number when 0.01 <= |v| < 1e5)."""
    if v is None or not math.isfinite(v):
        return "–"
    if v == 0 or 1e-2 <= abs(v) < 1e5:
        return f"{v:,.0f}" if abs(v) >= 100 else f"{v:.{digits + 1}g}"
    e = int(math.floor(math.log10(abs(v))))
    m = v / 10 ** e
    return f"{m:.{max(digits - 1, 0)}f} × 10{str(e).translate(_SUP)}"


def _fmt_len(a_A):
    if a_A is None or not math.isfinite(a_A):
        return "–"
    nm = a_A / 10.0
    if nm >= 1000:
        return f"{nm / 1000:,.3g} µm"
    return f"{nm:,.3g} nm"


def target_rows(job) -> list:
    rows = []
    x = 0.0
    for layer in job.target:
        t = layer.thickness_A
        tot = sum(e.fraction for e in layer.elements) or 1.0
        comp = ", ".join(f"{e.element} {100 * e.fraction / tot:.4g}" for e in layer.elements)
        en = []
        for e in layer.elements:
            r = e.resolved()
            en.append(f"{r['symbol']}: {r['Ed']:g} / {r['El']:g} / {r['Es']:g}")
        rows.append({"name": layer.name, "from_nm": round(x / 10, 4), "to_nm": round((x + t) / 10, 4),
                     "thickness_nm": t / 10, "density": layer.density, "composition": comp, "energies": "; ".join(en)})
        x += t
    return rows


def run_report_data(res, fluence_cm2=None, files=()) -> dict:
    """Everything the single-run report shows, as plain data."""
    from ..output.tables import dpa_profile

    if getattr(res, "is_molecular", False):
        return molecular_report_data(res, fluence_cm2, files)

    sim = res.job.simulation
    rs = res.range_stats
    dmg = res.damage()
    fr = res.fractions
    n = res.n_ions
    cascade = sim.mode in ("full", "monolayer")
    rp = rs["projected"]
    tiles = [
        {"label": "Projected range", "value": _fmt_len(rp["mean"]), "note": f"± {_fmt_len(rp['sem'])} (statistical)"},
        {"label": "Range straggling", "value": _fmt_len(rp["std"]),
         "note": f"skewness {rp['skewness']:.2f}, kurtosis {rp['kurtosis']:.2f}" if rp["n"] > 2 else None},
        {"label": "Lateral range", "value": _fmt_len(rs["lateral_projected_range"]), "note": f"radial {_fmt_len(rs['radial']['mean'])}"},
        {"label": "Vacancies per ion", "value": f"{dmg['vacancies_per_ion']:,.4g}",
         "note": "Kinchin-Pease estimate" if sim.mode == "quick" else ("full cascade" if cascade else "")},
    ]
    if cascade:
        tiles.append({"label": "Sputtering yield", "value": f"{res.sputtering()['total_yield']:.3g}", "note": "atoms per ion"})
    tiles.append({"label": "Backscattered", "value": f"{fr['backscattered']:.2%}", "note": "of the ions"})
    if fr["transmitted"] > 0:
        tiles.append({"label": "Transmitted", "value": f"{fr['transmitted']:.2%}", "note": "passed through the target"})
    prof = {"depth_nm": res.depth_A / 10.0, "ions": res.profile("ions").values}
    if sim.mode == "quick":
        prof["vacancies"] = res.profile("vacancies_by_ions").values + res.profile("vacancies_by_recoils").values
    else:
        groups = atom_groups(res)  # one line per atom, or per element for targets of many layers
        per = {sym or res.atom_label(ks[0]): summed_profile(res, "vacancies", ks).values for sym, ks in groups}
        prof["vacancies"] = sum(per.values()) if per else np.zeros_like(res.depth_A)
        prof["vac_by_atom"] = per
        prof["recoils"] = {sym or res.atom_label(ks[0]): summed_profile(res, "recoils_at_rest", ks).values
                           for sym, ks in groups}
    prof["ionization"] = res.profile("ionization_by_ions").values + res.profile("ionization_by_recoils").values
    prof["phonons"] = res.profile("phonons_by_ions").values + res.profile("phonons_by_recoils").values
    if fluence_cm2:
        conc = prof["ions"] * fluence_cm2
        prof["conc"] = conc
        dpa = dpa_profile(res, fluence_cm2)
        prof["dpa"] = dpa
        i = int(np.argmax(conc))
        tiles.append({"label": "Peak concentration", "value": f"{sci(conc[i])} cm⁻³", "note": f"at {res.depth_A[i] / 10:.4g} nm"})
        tiles.append({"label": "Peak dpa", "value": sci(float(np.max(dpa))), "note": f"at {sci(fluence_cm2)} ions/cm²"})
    tiles.append({"label": "Run time", "value": f"{res.elapsed_s:,.1f} s",
                  "note": f"{n:,} ions on {res.threads} threads ({n / max(res.elapsed_s, 1e-9):,.0f} ions/s)"})
    ep = res.energy_partition()
    names = [("ionization_ions", "Ionisation by the ion"), ("ionization_recoils", "Ionisation by recoils"),
             ("phonons_ions", "Phonons from the ion"), ("phonons_recoils", "Phonons from recoils"),
             ("vacancy_energy", "Lattice binding (displacements)"), ("backscattered", "Backscattered ions"),
             ("transmitted", "Transmitted ions"), ("sputtered", "Sputtered atoms"),
             ("transmitted_recoils", "Recoils leaving the back")]
    partition = [{"name": label, "value": ep.get(k, 0.0)} for k, label in names if ep.get(k, 0.0) > 0]
    settings = [["Mode", sim.mode], ["Ions", f"{n:,}"], ["Random seed", sim.seed], ["Threads", res.threads],
                ["Electronic stopping", sim.stopping], ["Energy-loss straggling", sim.straggling],
                ["Free flight path", f"{sim.flight_path} (minimum transfer {sim.tmin_eV:g} eV)"],
                ["Final energy of the ion", f"{sim.ion_final_energy_eV:g} eV"]]
    if cascade:
        settings += [["Cascade model", sim.cascade_model], ["Sputter model", sim.sputter_model]]
    settings += [["Depth intervals", sim.depth_bins]]
    from .. import __version__

    return {"kind": "run", "title": res.job.title, "mode": sim.mode, "tiles": tiles, "profiles": prof,
            "partition": partition, "layers": target_rows(res.job), "settings": settings,
            "warnings": res.warnings() + fluence_warnings(res, fluence_cm2),
            "files": [f for f in files if f != "report.html"],
            "fluence_cm2": fluence_cm2, "version": __version__}


def molecular_report_data(res, fluence_cm2=None, files=()) -> dict:
    """The report of a molecular ion: the atomic report's layout, with each kind of atom and the siblings."""
    from ..molecule import describe

    sim = res.job.simulation
    cascade = sim.mode in ("full", "monolayer")
    tiles = []
    for f, st in zip(res.fragments, res.fragment_stats()):
        tiles.append({"label": f"{f.species} projected range", "value": _fmt_len(st["projected_range_A"]),
                      "note": f"straggling {_fmt_len(st['straggling_A'])}; {f.energy_keV:.4g} keV"
                              + (f", {f.count} per molecule" if f.count > 1 else "")})
    dmg = res.damage()
    tiles.append({"label": "Vacancies per molecule", "value": f"{dmg['vacancies_per_ion']:,.4g}",
                  "note": "Kinchin-Pease estimate" if sim.mode == "quick" else ("full cascade" if cascade else "")})
    sib = res.sibling_stats()
    for key, v in list(sib.items())[:2]:
        tiles.append({"label": f"{key} distance (same molecule)", "value": f"{v['median_nm']:.3g} nm",
                      "note": f"median; {100 * v['fraction_within_nm']['10']:.0f} % within 10 nm"})
    if cascade:
        tiles.append({"label": "Sputtering yield", "value": f"{res.sputtering()['total_yield']:.3g}",
                      "note": "atoms per molecule"})
    fr = res.fractions
    tiles.append({"label": "Backscattered", "value": f"{fr['backscattered']:.2%}", "note": "of the atoms"})
    if fr["transmitted"] > 0:
        tiles.append({"label": "Transmitted", "value": f"{fr['transmitted']:.2%}", "note": "of the atoms"})
    prof = {"depth_nm": res.depth_A / 10.0, "ions": res.profile("ions").values}
    series = []
    for f in res.fragments:
        y = res.profile(f"ions_{f.species}").values
        series.append({"name": f.species + (f" (×{f.count})" if f.count > 1 else ""),
                       "y": y * fluence_cm2 if fluence_cm2 else y})
    prof["ion_series"] = series
    if sim.mode == "quick":
        prof["vacancies"] = res.profile("vacancies_by_ions").values + res.profile("vacancies_by_recoils").values
    else:
        groups = atom_groups(res)  # one line per atom, or per element for targets of many layers
        per = {sym or res.atom_label(ks[0]): summed_profile(res, "vacancies", ks).values for sym, ks in groups}
        prof["vacancies"] = sum(per.values()) if per else np.zeros_like(res.depth_A)
        prof["vac_by_atom"] = per
        prof["recoils"] = {sym or res.atom_label(ks[0]): summed_profile(res, "recoils_at_rest", ks).values
                           for sym, ks in groups}
    prof["ionization"] = res.profile("ionization_by_ions").values + res.profile("ionization_by_recoils").values
    prof["phonons"] = res.profile("phonons_by_ions").values + res.profile("phonons_by_recoils").values
    if fluence_cm2:
        from ..output.tables import dpa_profile

        prof["conc"] = prof["ions"] * fluence_cm2
        dpa = dpa_profile(res, fluence_cm2)
        prof["dpa"] = dpa
        for sp, (c, d) in list(res.peak_concentrations(fluence_cm2).items())[:3]:
            tiles.append({"label": f"Peak {sp}", "value": f"{sci(c)} cm⁻³", "note": f"at {d / 10:.4g} nm"})
        tiles.append({"label": "Peak dpa", "value": sci(float(np.max(dpa))), "note": f"at {sci(fluence_cm2)} molecules/cm²"})
        multi = [f for f in res.fragments if f.count > 1]
        if multi and res.n_molecules:
            nb = res.neighbours(fluence_cm2, species=multi[0].species)
            tiles.append({"label": f"{nb['species']} with another {nb['species']} within 10 nm",
                          "value": f"{100 * nb['within_nm']['10']:.0f} %",
                          "note": f"{100 * nb['within_nm_as_single_atoms']['10']:.1f} % if the same dose came as single atoms"})
    tiles.append({"label": "Run time", "value": f"{res.elapsed_s:,.1f} s",
                  "note": f"{res.n_molecules:,} molecules on {res.threads} threads"})
    ep = res.energy_partition()
    names = [("ionization_ions", "Ionisation by the atoms"), ("ionization_recoils", "Ionisation by recoils"),
             ("phonons_ions", "Phonons from the atoms"), ("phonons_recoils", "Phonons from recoils"),
             ("vacancy_energy", "Lattice binding (displacements)"), ("backscattered", "Backscattered atoms"),
             ("transmitted", "Transmitted atoms"), ("sputtered", "Sputtered atoms"),
             ("transmitted_recoils", "Recoils leaving the back")]
    partition = [{"name": label, "value": ep.get(k, 0.0)} for k, label in names if ep.get(k, 0.0) > 0]
    extra = []
    h = res.sibling_histogram()
    if h:
        keys = [k for k in h if k != "r_nm"]
        extra.append({"title": "Distance between atoms of the same molecule",
                      "sub": (f"{keys[0]} pairs " if len(keys) == 1 else "") + "where both stopped in the target; the "
                             "atoms travel independently after the molecule breaks up at the surface",
                      "series": [{"name": k, "x": h["r_nm"], "y": v} for k, v in h.items() if k != "r_nm"],
                      "xLabel": "Distance (nm)", "yLabel": "fraction of pairs per nm"})
    settings = [["Molecule", describe(res.job.ion.species, res.job.ion.energy_keV)], ["Mode", sim.mode],
                ["Molecules", f"{res.n_molecules:,}"], ["Random seed", sim.seed], ["Threads", res.threads],
                ["Electronic stopping", sim.stopping], ["Energy-loss straggling", sim.straggling],
                ["Free flight path", f"{sim.flight_path} (minimum transfer {sim.tmin_eV:g} eV)"]]
    if cascade:
        settings += [["Cascade model", sim.cascade_model], ["Sputter model", sim.sputter_model]]
    settings += [["Depth intervals", sim.depth_bins]]
    from .. import __version__

    return {"kind": "run", "title": res.job.title, "mode": sim.mode, "tiles": tiles, "profiles": prof,
            "partition": partition, "layers": target_rows(res.job), "settings": settings, "extra": extra,
            "warnings": res.warnings() + fluence_warnings(res, fluence_cm2),
            "files": [f for f in files if f != "report.html"],
            "fluence_cm2": fluence_cm2, "molecular": True, "version": __version__}


def run_subtitle(res) -> str:
    from .. import __version__

    ion = res.ion
    j = res.job
    tgt = " / ".join(f"{L.name} {_fmt_len(L.thickness_A)}" for L in j.target)
    ang = f" at {j.ion.angle_deg:g}°" if j.ion.angle_deg else ""
    return (f"{ion['symbol']} ({ion['mass']:.3f} u), {j.ion.energy_keV:g} keV{ang} into {tgt} · {j.simulation.mode} mode · "
            f"STRATA {__version__} · {time.strftime('%Y-%m-%d %H:%M')}")


def write_run_report(res, path, fluence_cm2=None, files=()) -> None:
    data = run_report_data(res, fluence_cm2, files)
    Path(path).write_text(page(res.job.title or "STRATA run", run_subtitle(res), data), encoding="utf-8")


def write_batch_report(data: dict, path, title: str, subtitle: str) -> None:
    Path(path).write_text(page(title, subtitle, data), encoding="utf-8")
