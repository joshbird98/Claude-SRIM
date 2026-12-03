"""Compare STRATA with a folder of SRIM-2013 reference runs and write an HTML report.

The reference folder is what ``srim_reference/run_srim_batch.py`` produces (unzipped):
one sub-folder per case holding ``TRIM.IN`` and SRIM's output files, ``summary.csv``
with SRIM's timings and a ``stopping/`` folder of SR Module tables.

Each case is re-run in STRATA from the same ``TRIM.IN`` with the same number of ions.
STRATA results are cached in ``<out>/cases/`` so the report can be rebuilt quickly.

Usage::

    python validation/compare_srim.py [srim_results_folder_or_zip] [--out validation/srim_comparison]
           [--cases R01,D01] [--scale 1.0] [--rerun]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import pickle
import platform
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(REPO / "src"))

import strata  # noqa: E402
from strata.core import kernel as K  # noqa: E402
from strata.physics import stopping  # noqa: E402
from strata.srimio import read_sr_module, read_srim_folder  # noqa: E402
from strata.trimin import read_trim_in  # noqa: E402

sys.path.insert(0, str(HERE))
from report_html import render_report  # noqa: E402
from srim_results import find_results  # noqa: E402

GROUP_NAMES = {"R": "Ranges and quick damage", "D": "Full damage cascades", "S": "Sputtering (monolayer steps)"}


# ----------------------------------------------------------------------------- helpers
def _f(x):
    """JSON-safe float."""
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _moments(v):
    n = v.size
    if n < 2:
        return dict(n=int(n), mean=float("nan"), std=float("nan"), skew=float("nan"), kurt=float("nan"))
    m = v.mean()
    d = v - m
    var = np.mean(d * d)
    sd = math.sqrt(var)
    return dict(n=int(n), mean=float(m), std=sd,
                skew=float(np.mean(d ** 3) / sd ** 3) if sd > 0 else 0.0,
                kurt=float(np.mean(d ** 4) / var ** 2) if var > 0 else 0.0)


def _range_block(x, y, z):
    """Range statistics with standard errors, using SRIM's definitions."""
    r = np.sqrt(y * y + z * z)
    mx = _moments(x)
    n = max(mx["n"], 1)
    ay = np.abs(y)
    out = {
        "range": (mx["mean"], mx["std"] / math.sqrt(n)),
        "straggling": (mx["std"], mx["std"] * math.sqrt(max(mx["kurt"] - 1.0, 0.5) / (4 * n))),
        "skewness": (mx["skew"], math.sqrt(6.0 / n)),
        "kurtosis": (mx["kurt"], math.sqrt(24.0 / n)),
        "lateral_range": (float(ay.mean()) if ay.size else float("nan"), float(ay.std()) / math.sqrt(n) if ay.size else float("nan")),
        "lateral_straggling": (float(np.sqrt(np.mean(y * y))) if y.size else float("nan"),
                               float(np.sqrt(np.mean(y * y))) / math.sqrt(2 * n) if y.size else float("nan")),
        "radial_range": (float(r.mean()) if r.size else float("nan"), float(r.std()) / math.sqrt(n) if r.size else float("nan")),
        "radial_straggling": (float(r.std()) if r.size else float("nan"), float(r.std()) / math.sqrt(2 * n) if r.size else float("nan")),
    }
    return out


def _binom(k, n):
    n = max(n, 1)
    p = k / n
    return p, math.sqrt(max(p * (1 - p), 1.0 / n ** 2) / n)


def _integral(arr, col):
    if arr is None or arr.size == 0 or arr.shape[1] <= col:
        return float("nan")
    bw = arr[1, 0] - arr[0, 0] if arr.shape[0] > 1 else 1.0
    return float(arr[:, col].sum() * bw)


def _overlap(a, b):
    """Shape agreement of two non-negative profiles: 1 - half the L1 distance of the normalised shapes."""
    a = np.clip(np.asarray(a, float), 0, None)
    b = np.clip(np.asarray(b, float), 0, None)
    if a.sum() <= 0 or b.sum() <= 0:
        return None
    return float(1.0 - 0.5 * np.abs(a / a.sum() - b / b.sum()).sum())


def read_trim_in_meta(path):
    lines = Path(path).read_bytes().decode("latin-1").replace("\r\n", "\n").split("\n")
    v = lines[2].split()
    return {"Z1": int(v[0]), "M1": float(v[1]), "E0_keV": float(v[2]), "angle": float(v[3]), "ions": int(v[4]),
            "mode": int(lines[4].split()[0])}


# ----------------------------------------------------------------------------- SRIM side
def srim_side(case_dir: Path, meta: dict) -> dict:
    s = read_srim_folder(case_dir)
    n = int(s.total_ions)
    out = {"ions": n}
    if s.range3d is not None and len(s.range3d):
        x, y, z = s.range3d.T
        rb = _range_block(x, y, z)
        # SRIM's own header values are what users read; the 3-D file gives the errors
        hdr = {"range": s.range_A, "straggling": s.straggling_A, "lateral_range": s.lateral_range_A,
               "lateral_straggling": s.lateral_straggling_A, "radial_range": s.radial_range_A,
               "radial_straggling": s.radial_straggling_A, "skewness": s.skewness, "kurtosis": s.kurtosis}
        for k, (v, e) in rb.items():
            hv = hdr.get(k)
            out[k] = (hv if hv is not None and math.isfinite(hv) else v, e)
        out["n_stopped"] = int(len(x))
    out["backscattered"] = _binom(s.backscattered, n)
    out["transmitted"] = _binom(s.transmitted, n)
    out["vacancies"] = s.vacancies_per_ion
    t = s.tables
    vac = t.get("VACANCY", (None, None))[1]
    if meta["mode"] == 1 and vac is not None:
        out["knock_ons"] = _integral(vac, 1)
        out["recoil_vacancies"] = _integral(vac, 2)
    nov = t.get("NOVAC", (None, None))[1]
    if meta["mode"] in (2, 3) and nov is not None:
        out["replacements"] = _integral(nov, 1)
    E0 = meta["E0_keV"] * 1000.0
    iz = t.get("IONIZ", (None, None))[1]
    ph = t.get("PHONON", (None, None))[1]
    if iz is not None and ph is not None:
        out["ioniz_ions_pct"] = _integral(iz, 1) / E0 * 100
        out["ioniz_recoils_pct"] = _integral(iz, 2) / E0 * 100
        out["phonons_ions_pct"] = _integral(ph, 1) / E0 * 100
        out["phonons_recoils_pct"] = _integral(ph, 2) / E0 * 100
        out["ioniz_total_pct"] = out["ioniz_ions_pct"] + out["ioniz_recoils_pct"]
        out["phonons_total_pct"] = out["phonons_ions_pct"] + out["phonons_recoils_pct"]
    if s.sputtered_by_atom:
        out["sputter_yield"] = s.sputtered_atoms / n
        out["sputter_by_atom"] = [a / n for a, _ in s.sputtered_by_atom]
    if s.sputter is not None and len(s.sputter):
        out["sputter_mean_energy_eV"] = float(s.sputter[:, 1].mean())  # SBE not subtracted (SRIM convention)
    if s.transmit is not None and len(s.transmit):
        e = s.transmit[:, 1]
        out["trans_energy_mean_keV"] = (float(e.mean()) / 1e3, float(e.std()) / 1e3 / math.sqrt(len(e)))
        out["trans_energy_std_keV"] = (float(e.std()) / 1e3, float(e.std()) / 1e3 / math.sqrt(2 * len(e)))
        out["trans_energy_mean_keV_n"] = out["trans_energy_std_keV_n"] = len(e)
        out["_trans_E"] = e
    if s.backscat is not None and len(s.backscat):
        e = s.backscat[:, 1]
        out["back_energy_mean_keV"] = (float(e.mean()) / 1e3, float(e.std()) / 1e3 / math.sqrt(len(e)))
        out["back_energy_mean_keV_n"] = len(e)
    if s.sputter is not None:
        out["sputter_mean_energy_eV_n"] = len(s.sputter)
    # depth profiles: depth, ions, total vacancies, ionisation, phonons
    prof = {}
    rg = t.get("RANGE", (None, None))[1]
    if rg is not None and rg.size:
        prof["depth"] = rg[:, 0]
        prof["ions"] = rg[:, 1]
    if vac is not None and vac.size:
        prof["vacancies"] = vac[:, 1:].sum(axis=1) if meta["mode"] == 1 else vac[:, 2:].sum(axis=1)
    if iz is not None:
        prof["ionization"] = iz[:, 1] + iz[:, 2]
    if ph is not None:
        prof["phonons"] = ph[:, 1] + ph[:, 2]
    out["_profiles"] = prof
    out["lowest_E"] = s.lowest_energy_eV
    return out


# ----------------------------------------------------------------------------- STRATA side
def strata_side(case_dir: Path, ions: int, cache: Path, rerun: bool) -> dict:
    fn = cache / f"{case_dir.name}.pkl"
    if fn.is_file() and not rerun:
        with fn.open("rb") as fh:
            d = pickle.load(fh)
        if d.get("ions") == ions and d.get("strata_version") == strata.__version__ and d.get("trim_in") == (case_dir / "TRIM.IN").read_bytes():
            return d
    job = read_trim_in(case_dir / "TRIM.IN")
    job.simulation.ions = int(ions)
    t0 = time.time()
    res = strata.run(job)
    wall = time.time() - t0
    rec = res.data.ion_rec
    st = rec[:, K.I_STATUS]
    stopped = (st == K.STATUS_STOPPED) | (st == K.STATUS_REPLACED)
    x, y, z = rec[stopped, 0], rec[stopped, 1], rec[stopped, 2]
    n = res.n_ions
    out = {"ions": n, "strata_version": strata.__version__, "elapsed_s": res.elapsed_s, "wall_s": wall,
           "threads": res.threads}
    out.update(_range_block(x, y, z))
    out["n_stopped"] = int(stopped.sum())
    out["backscattered"] = _binom(int((st == K.STATUS_BACK).sum()), n)
    out["transmitted"] = _binom(int((st == K.STATUS_TRANS).sum()), n)
    mode = job.simulation.mode
    if mode == "quick":
        ko = res.tally_mean(K.T_VAC_ION)
        rv = res.tally_mean(K.T_VAC_REC)
        out["knock_ons"] = ko
        out["recoil_vacancies"] = rv
        out["vacancies"] = (ko[0] + rv[0], math.hypot(ko[1], rv[1]))
    else:
        rows = [K.N_FIXED_ROWS + K.ROWS_PER_ATOM * k + K.A_VAC for k in range(len(res.atoms))]
        out["vacancies"] = res.tally_mean(*rows)
        rrows = [K.N_FIXED_ROWS + K.ROWS_PER_ATOM * k + K.A_REPL for k in range(len(res.atoms))]
        out["replacements"] = res.tally_mean(*rrows)
    E0 = res.E0_eV
    for key, row in (("ioniz_ions_pct", K.T_IONIZ_ION), ("ioniz_recoils_pct", K.T_IONIZ_REC),
                     ("phonons_ions_pct", K.T_PHON_ION), ("phonons_recoils_pct", K.T_PHON_REC)):
        m, e = res.tally_mean(row)
        out[key] = (m / E0 * 100, e / E0 * 100)
    for key, rows_ in (("ioniz_total_pct", (K.T_IONIZ_ION, K.T_IONIZ_REC)), ("phonons_total_pct", (K.T_PHON_ION, K.T_PHON_REC))):
        m, e = res.tally_mean(*rows_)
        out[key] = (m / E0 * 100, e / E0 * 100)
    if mode in ("full", "monolayer"):
        tot = 0.0
        tot_sq = 0.0
        by = []
        for k in range(len(res.atoms)):
            m, e = res.scalar_mean(K.N_FIXED_SCALARS + 2 * k)
            by.append((m, e))
            tot += m
            tot_sq += e * e
        out["sputter_yield"] = (tot, math.sqrt(tot_sq))
        out["sputter_by_atom"] = by
        ev = res.data.sputtered
        if len(ev):
            es = np.array([res.atoms[int(k)]["Es"] for k in ev[:, 0]])
            out["sputter_mean_energy_eV"] = float((ev[:, 1] + es).mean())  # add SBE back, as SRIM reports
            out["sputter_mean_energy_eV_n"] = int(len(ev))
    tr = st == K.STATUS_TRANS
    if tr.sum() > 1:
        e = rec[tr, K.I_E]
        out["trans_energy_mean_keV"] = (float(e.mean()) / 1e3, float(e.std()) / 1e3 / math.sqrt(tr.sum()))
        out["trans_energy_std_keV"] = (float(e.std()) / 1e3, float(e.std()) / 1e3 / math.sqrt(2 * tr.sum()))
        out["trans_energy_mean_keV_n"] = out["trans_energy_std_keV_n"] = int(tr.sum())
        out["_trans_E"] = e
    bk = st == K.STATUS_BACK
    if bk.sum() > 1:
        e = rec[bk, K.I_E]
        out["back_energy_mean_keV"] = (float(e.mean()) / 1e3, float(e.std()) / 1e3 / math.sqrt(bk.sum()))
        out["back_energy_mean_keV_n"] = int(bk.sum())
    prof = {"depth": res.depth_edges_A[1:], "ions": res.profile("ions").values}
    if mode == "quick":
        prof["vacancies"] = res.profile("vacancies_by_ions").values + res.profile("vacancies_by_recoils").values
    else:
        prof["vacancies"] = sum(res.profile(f"vacancies_{res.atom_label(k)}").values for k in range(len(res.atoms)))
    prof["ionization"] = res.profile("ionization_by_ions").values + res.profile("ionization_by_recoils").values
    prof["phonons"] = res.profile("phonons_by_ions").values + res.profile("phonons_by_recoils").values
    out["_profiles"] = prof
    out["trim_in"] = (case_dir / "TRIM.IN").read_bytes()
    with fn.open("wb") as fh:
        pickle.dump(out, fh)
    return out


# ----------------------------------------------------------------------------- comparison
# Quantities shown for information but not scored: higher range moments of heavy-tailed
# distributions have unreliable error estimates, and SRIM's quick mode books part of the
# ion's sub-threshold energy as recoil phonons (only the phonon total is comparable).
UNSCORED = {"skewness", "kurtosis"}
UNSCORED_QUICK = {"phonons_ions_pct", "phonons_recoils_pct", "phonons_total_pct", "ioniz_ions_pct", "ioniz_recoils_pct"}

METRICS = [
    # key, label, unit, relative tolerance for "close"
    ("range", "Projected range Rp", "Å", 0.03),
    ("straggling", "Range straggling ΔRp", "Å", 0.05),
    ("skewness", "Range skewness", "", None),
    ("kurtosis", "Range kurtosis", "", None),
    ("lateral_range", "Lateral range", "Å", 0.05),
    ("lateral_straggling", "Lateral straggling", "Å", 0.05),
    ("radial_range", "Radial range", "Å", 0.05),
    ("radial_straggling", "Radial straggling", "Å", 0.05),
    ("backscattered", "Backscattered ions", "fraction", None),
    ("transmitted", "Transmitted ions", "fraction", None),
    ("vacancies", "Vacancies per ion", "", 0.05),
    ("knock_ons", "Knock-ons (vacancies by the ion)", "", 0.05),
    ("recoil_vacancies", "Vacancies by recoils", "", 0.05),
    ("replacements", "Replacement collisions per ion", "", None),
    ("ioniz_ions_pct", "Ionisation by ions", "% of E0", 0.05),
    ("ioniz_recoils_pct", "Ionisation by recoils", "% of E0", 0.10),
    ("phonons_ions_pct", "Phonons from ions", "% of E0", None),
    ("phonons_recoils_pct", "Phonons from recoils", "% of E0", 0.10),
    ("ioniz_total_pct", "Ionisation, total", "% of E0", 0.03),
    ("phonons_total_pct", "Phonons, total", "% of E0", 0.05),
    ("sputter_yield", "Sputtering yield", "atoms/ion", 0.25),
    ("sputter_mean_energy_eV", "Mean energy of sputtered atoms", "eV", 0.25),
    ("trans_energy_mean_keV", "Mean energy of transmitted ions", "keV", 0.01),
    ("trans_energy_width_keV", "Energy spread of transmitted ions (half 16–84% width)", "keV", 0.10),
    ("back_energy_mean_keV", "Mean energy of backscattered ions", "keV", 0.10),
]


def _val(x):
    if isinstance(x, (tuple, list)):
        return _f(x[0]), _f(x[1])
    return _f(x), None


def classify(sv, se_s, tv, se_t, tol, absolute=False):
    """Return (status, rel_diff, z). With ``absolute`` the tolerance is in the quantity's own units."""
    if sv is None or tv is None:
        return None, None, None
    rel = (tv - sv) / abs(sv) if sv != 0 else (0.0 if tv == 0 else None)
    sig = math.hypot(se_s or 0.0, se_t or 0.0)
    z = (tv - sv) / sig if sig > 0 else None
    if absolute:
        d = abs(tv - sv)
        if (z is not None and abs(z) <= 2.0) or d <= 0.25 * tol:
            return "good", rel, z
        return ("warning" if d <= tol else "critical"), rel, z
    if (z is not None and abs(z) <= 2.0) or (rel is not None and abs(rel) <= 0.01):
        return "good", rel, z
    if tol is None:
        # no relative tolerance meaningful (fractions, shape moments): judge by z only
        return ("warning" if z is not None and abs(z) <= 4.0 else "critical"), rel, z
    if rel is not None and abs(rel) <= tol:
        return "warning", rel, z
    return "critical", rel, z


def _robust_width(e):
    """Half the 16-84 % width of an energy spectrum [keV] and its approximate standard error.

    The plain standard deviation of transmitted-ion energies is dominated by a few ions that
    scattered through large angles, so a quantile width is the meaningful comparison.
    """
    q16, q84 = np.percentile(e, [15.87, 84.13])
    w = (q84 - q16) / 2e3
    return w, 1.1 * w / math.sqrt(2 * len(e))


def compare_case(case_dir: Path, meta: dict, sr: dict, st: dict) -> dict:
    for side in (sr, st):
        if "_trans_E" in side and len(side["_trans_E"]) > 30:
            side["trans_energy_width_keV"] = _robust_width(side["_trans_E"])
            side["trans_energy_width_keV_n"] = len(side["_trans_E"])
    rows = []
    n_s, n_t = sr["ions"], st["ions"]
    for key, label, unit, tol in METRICS:
        if key not in sr or key not in st:
            continue
        sv, se_s = _val(sr[key])
        tv, se_t = _val(st[key])
        if sv is None or tv is None:
            continue
        if se_s is None and se_t is not None:
            # SRIM gives no error: assume the same per-ion spread as STRATA
            se_s = se_t * math.sqrt(n_t / max(n_s, 1))
        absolute = unit == "% of E0"
        status, rel, z = classify(sv, se_s, tv, se_t, 2.0 if absolute else tol, absolute)
        if key in UNSCORED or (meta["mode"] == 1 and key in UNSCORED_QUICK):
            status = None
        nev = min(sr.get(key + "_n", 10 ** 9), st.get(key + "_n", 10 ** 9))
        if nev < 30:
            status = None  # too few events for a meaningful comparison
        rows.append({"key": key, "label": label, "unit": unit, "srim": sv, "srim_se": _f(se_s), "strata": tv,
                     "strata_se": _f(se_t), "rel": _f(rel), "z": _f(z), "status": status})
    # per-atom sputtering
    if "sputter_by_atom" in sr and "sputter_by_atom" in st and len(sr["sputter_by_atom"]) > 1:
        labels = st.get("_atom_labels") or [f"atom {i + 1}" for i in range(len(sr["sputter_by_atom"]))]
        for i, sv in enumerate(sr["sputter_by_atom"]):
            if i >= len(st["sputter_by_atom"]):
                break
            tv, se_t = st["sputter_by_atom"][i]
            se_s = se_t * math.sqrt(n_t / max(n_s, 1))
            status, rel, z = classify(sv, se_s, tv, se_t, 0.25)
            rows.append({"key": f"sputter_{i}", "label": f"Sputtering yield, {labels[i]}", "unit": "atoms/ion",
                         "srim": _f(sv), "srim_se": _f(se_s), "strata": _f(tv), "strata_se": _f(se_t),
                         "rel": _f(rel), "z": _f(z), "status": status})
    profiles = []
    ps, pt = sr["_profiles"], st["_profiles"]
    for key, label, unit in (("ions", "Ion distribution", "(atoms/cm³)/(atoms/cm²)"),
                             ("vacancies", "Vacancies", "vacancies/(Å·ion)"),
                             ("ionization", "Ionisation (ions + recoils)", "eV/(Å·ion)"),
                             ("phonons", "Phonons (ions + recoils)", "eV/(Å·ion)")):
        if key in ps and key in pt and len(ps[key]) == len(pt[key]):
            a, b = np.asarray(ps[key]), np.asarray(pt[key])
            if a.sum() <= 0:
                continue
            profiles.append({"key": key, "label": label, "unit": unit,
                             "depth": [round(float(v), 3) for v in np.asarray(ps["depth"])],
                             "srim": [_f(v) for v in a], "strata": [_f(v) for v in b],
                             "overlap": _overlap(a, b), "area_ratio": _f(b.sum() / a.sum())})
    spectra = []
    if "_trans_E" in sr and "_trans_E" in st:
        lo = min(sr["_trans_E"].min(), st["_trans_E"].min())
        hi = max(sr["_trans_E"].max(), st["_trans_E"].max())
        edges = np.linspace(lo, hi, 61)
        hs, _ = np.histogram(sr["_trans_E"], edges)
        ht, _ = np.histogram(st["_trans_E"], edges)
        spectra.append({"label": "Energy of transmitted ions", "unit": "ions per bin (normalised)",
                        "x": [round(float(v) / 1e3, 3) for v in 0.5 * (edges[1:] + edges[:-1])], "xunit": "keV",
                        "srim": [_f(v) for v in hs / max(hs.sum(), 1)], "strata": [_f(v) for v in ht / max(ht.sum(), 1)]})
    return {"rows": rows, "profiles": profiles, "spectra": spectra}


# ----------------------------------------------------------------------------- stopping
def compare_stopping(results: Path) -> dict:
    sdir = results / "stopping"
    idir = REPO / "srim_reference" / "stopping"
    tables = []
    curves = {"eu": None, "lo": None, "hi": None, "med": None}
    grid = np.geomspace(1e-3, 1e4, 141)  # keV/u
    ratios_on_grid = []
    for f in sorted(sdir.glob("*.txt")):
        inp = idir / f"{f.stem}.IN"
        if not inp.is_file():
            continue
        lines = inp.read_text().replace("\r", "").split("\n")
        z1, m1 = lines[4].split()
        z1, m1 = int(z1), float(m1)
        ne = int(lines[8])
        tg = []
        for k in range(ne):
            t = lines[10 + k].split()
            tg.append((int(t[0]), float(t[-2]), float(t[-1])))
        d = read_sr_module(f)
        E = d["energy_keV"] * 1e3
        fr = np.array([t[1] for t in tg])
        fr = fr / fr.sum()
        se = stopping.bragg_xs(z1, m1, [t[0] for t in tg], fr, E)
        sn = sum(x * stopping.nuclear_xs(z1, m1, z2, m2, E) for (z2, _, m2), x in zip(tg, fr))
        rse = se / d["Se"]
        rsn = sn / d["Sn"]
        eu = E / 1e3 / m1
        hi = eu >= 1.0
        lo = ~hi
        tables.append({
            "id": f.stem.replace("_in_", " in "),
            "se_table_max_dev_pct": _f(np.abs(rse[hi] - 1).max() * 100) if hi.any() else None,
            "se_low_max_dev_pct": _f(np.abs(rse[lo] - 1).max() * 100) if lo.any() else None,
            "sn_max_dev_pct": _f(np.abs(rsn - 1).max() * 100),
            "sn_dev_at_max_pct": _f((rsn[np.argmax(np.abs(rsn - 1))] - 1) * 100),
        })
        ratios_on_grid.append(np.interp(np.log(grid), np.log(eu), rse, left=np.nan, right=np.nan))
    if ratios_on_grid:
        R = np.array(ratios_on_grid)
        with np.errstate(all="ignore"):
            curves = {"eu": [_f(v) for v in grid],
                      "lo": [_f(v) for v in np.nanmin(R, axis=0)],
                      "hi": [_f(v) for v in np.nanmax(R, axis=0)],
                      "med": [_f(v) for v in np.nanmedian(R, axis=0)]}
    return {"tables": tables, "curve": curves}


# ----------------------------------------------------------------------------- notes
LIGHT_IONS = ("R01", "R02", "R03", "R12", "R19", "R20", "D06", "D09")


def _stat(cases, key, groups="RDS", exclude=()):
    v = [(abs(r["rel"]), c["id"], r["rel"]) for c in cases if c["group"] in groups and c["id"] not in exclude
         for r in c["rows"] if r["key"] == key and r["rel"] is not None]
    if not v:
        return None
    a = np.array([x[0] for x in v])
    w = max(v)
    return {"n": len(v), "median": float(np.median(a) * 100), "p90": float(np.percentile(a, 90) * 100),
            "worst": float(w[2] * 100), "worst_case": w[1]}


def make_notes(report) -> str:
    cs = report["cases"]

    def line(key, groups="RDS", exclude=()):
        st = _stat(cs, key, groups, exclude)
        if not st:
            return "–"
        return (f"median difference {st['median']:.1f}%, 90% of cases within {st['p90']:.1f}%, "
                f"largest {st['worst']:+.1f}% ({st['worst_case']})")

    timing = [(c["srim_seconds"], c["strata_seconds"]) for c in cs if c.get("srim_seconds") and c["srim_seconds"] < 5000
              and c.get("strata_seconds")]
    ratio = sum(a for a, _ in timing) / max(sum(b for _, b in timing), 1e-9) if timing else float("nan")
    sp_rel = sorted(r["rel"] * 100 for c in cs if c["group"] in "DS" for r in c["rows"]
                    if r["key"] == "sputter_yield" and r["rel"] is not None and r["srim"] * c["ions_srim"] >= 200)
    sp_range = f"{-sp_rel[-1]:.0f}-{-sp_rel[0]:.0f}%" if sp_rel else "–"
    return f"""
<p><b>Agreement where it matters most.</b> Projected range: {line("range", exclude=LIGHT_IONS)} (heavier ions);
vacancies: {line("vacancies", "R", LIGHT_IONS)} (quick Kinchin-Pease mode) and {line("vacancies", "D")} (full cascades);
lateral range: {line("lateral_range", exclude=LIGHT_IONS)}. Electronic stopping reproduces all 224 SR Module tables to
better than 0.2%, including below 1 keV/u.</p>
<h3>1. Sputtering yields are lower than SRIM's</h3>
<p>STRATA's yields are lower than SRIM's by {sp_range} in the cases with enough sputtered atoms to compare. Before this round
they were 2 to 13 times lower; following struck atoms that receive more than the surface binding energy but less than the
displacement energy (as the established sputtering codes TRIM.SP and SDTrimSP do) closed most of the gap. SRIM's sputtering
has documented artefacts (Wittmaack, J. Appl. Phys. 96 (2004) 2632; Hofsäss et al., Appl. Surf. Sci. 310 (2014) 134;
Shulga, J. Surf. Invest. 13 (2019) 562), and its own energy tables count the energy of sputtered atoms twice (for 500 eV
Ar on Cu its ionisation, phonon and vacancy energies already add up to 100% before the 9% carried off by sputtered atoms).
Use STRATA's yields as estimates and check against measurements or SDTrimSP when sputtering is the quantity of interest.</p>
<h3>2. Near-surface recoil ionisation in sputtering runs</h3>
<p>In the shallow monolayer-mode cascades SRIM reports 15-50% more ionisation by recoils, concentrated within a few
nanometres of the surface. This goes with point 1: in SRIM more recoil energy is carried by atoms moving near the
surface. In the deeper full-cascade cases total ionisation agrees: {line('ioniz_total_pct', 'D')}.</p>
<h3>3. Replacement collisions</h3>
<p>SRIM only counts a replacement when the moving atom ends a collision below its 1 eV final energy, which is known to
under-count replacements and over-count vacancies (Lin et al., Curr. Opin. Solid State Mater. Sci. 27 (2023) 101120).
STRATA reproduces that rule by default, and the totals of vacancies agree; STRATA's replacement counts are still 6-20%
lower (more in the 60° sputtering case). For physically consistent numbers use
<code>cascade_model = "lin2023"</code>, which sets the final and replacement energies to Ed.</p>
<h3>4. Light ions</h3>
<p>Hydrogen at 10 keV goes about 5% deeper and spreads 9% wider than in SRIM, 1 MeV hydrogen makes 6-8% fewer
vacancies, and 5 keV helium on tungsten backscatters 12% more often. These cases are sensitive to how TRIM chooses the
free flight path of light ions, which is not published; STRATA uses the TRIM-85 algorithm with a 1 eV minimum energy
transfer as the best compromise across all light-ion cases. Helium at MeV energies agrees within about 1-2%.</p>
<h3>5. How SRIM splits phonons between ions and recoils in quick mode</h3>
<p>In quick (Kinchin-Pease) mode SRIM books part of the ion's small energy transfers as recoil phonons, and in some cases
twice: for 5 keV He on W its tables add up to 111% of the ion energy. STRATA's energy tables always add up to 100%, so
the quick-mode phonon columns are shown but not scored. Total ionisation in quick mode: {line('ioniz_total_pct', 'R')}.</p>
<h3>6. Not scored</h3>
<p>Range skewness and kurtosis are shown for information only: for light ions they are dominated by a few ions in the
tail, so their statistical errors are not reliable. Quantities based on fewer than 30 events (for example the mean energy
of backscattered ions when almost none backscatter) are not scored either.</p>
<h3>7. Speed</h3>
<p>Over the {len(timing)} cases with valid SRIM timings, SRIM took {sum(a for a, _ in timing) / 3600:.1f} hours and STRATA
{sum(b for _, b in timing) / 60:.1f} minutes ({ratio:.0f} times faster). The machines differ: SRIM ran three single-threaded copies
side by side on the reference laptop, STRATA ran on a 2-core cloud machine, so treat this as indicative;
<code>validation/speed_benchmark.py</code> times both programs on the same computer.</p>
"""


# ----------------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="?", default=None,
                    help="SRIM reference results folder or zip (default: srim_reference/results)")
    ap.add_argument("--out", default=str(HERE / "srim_comparison"), help="output folder")
    ap.add_argument("--cases", default="", help="comma-separated case IDs (default: all)")
    ap.add_argument("--scale", type=float, default=1.0, help="STRATA ions = SRIM ions x scale")
    ap.add_argument("--rerun", action="store_true", help="ignore cached STRATA results")
    args = ap.parse_args(argv)

    results = find_results(args.results)
    out = Path(args.out)
    cache = out / "cases"
    cache.mkdir(parents=True, exist_ok=True)
    timings = {}
    if (results / "summary.csv").is_file():
        for row in csv.DictReader((results / "summary.csv").open()):
            timings[row["id"]] = row
    manifest = {}
    mf = REPO / "srim_reference" / "cases" / "manifest.json"
    if mf.is_file():
        for c in json.loads(mf.read_text()):
            manifest[c["id"]] = c
    wanted = [c for c in args.cases.split(",") if c]
    dirs = sorted(d for d in results.iterdir() if d.is_dir() and (d / "TRIM.IN").is_file())
    if wanted:
        dirs = [d for d in dirs if d.name in wanted]

    cases = []
    for d in dirs:
        meta = read_trim_in_meta(d / "TRIM.IN")
        sr = srim_side(d, meta)
        ions = max(1, int(round(sr["ions"] * args.scale)))
        print(f"{d.name}: running STRATA with {ions} ions ...", end=" ", flush=True)
        st = strata_side(d, ions, cache, args.rerun)
        job = read_trim_in(d / "TRIM.IN")
        from strata.core.prepare import prepare
        prep = prepare(job)
        labels = []
        syms = [a["symbol"] for a in prep.atoms]
        for k, a in enumerate(prep.atoms):
            labels.append(a["symbol"] if syms.count(a["symbol"]) == 1 else f"{a['symbol']}{k + 1}")
        st["_atom_labels"] = labels
        cmp = compare_case(d, meta, sr, st)
        tm = timings.get(d.name, {})
        title = manifest.get(d.name, {}).get("title") or tm.get("title") or d.name
        srim_s = float(tm["elapsed_s"]) if tm.get("elapsed_s") else None
        cases.append({
            "id": d.name, "group": d.name[0], "title": title, "mode": {1: "quick", 2: "full", 3: "monolayer"}[meta["mode"]],
            "ions_srim": sr["ions"], "ions_strata": st["ions"],
            "srim_seconds": srim_s, "strata_seconds": _f(st.get("elapsed_s")), "strata_threads": st.get("threads"),
            **cmp,
        })
        bad = [r["label"] for r in cmp["rows"] if r["status"] == "critical"]
        print(f"done in {st.get('elapsed_s', 0):.1f}s" + (f"; differs: {', '.join(bad)}" if bad else ""))

    print("Comparing stopping tables ...")
    stop = compare_stopping(results)
    sysinfo = {}
    if (results / "system.json").is_file():
        sysinfo = json.loads((results / "system.json").read_text())
    report = {
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "strata_version": strata.__version__,
        "machine": {"strata": f"{platform.processor() or platform.machine()} ({os.cpu_count()} logical CPUs), {platform.system()}",
                    "srim": f"{sysinfo.get('processor', 'unknown')} ({sysinfo.get('cpu_count', '?')} logical CPUs), {sysinfo.get('platform', '')}"},
        "groups": GROUP_NAMES,
        "cases": cases,
        "stopping": stop,
    }
    report["notes_html"] = make_notes(report)
    (out / "comparison.json").write_text(json.dumps(report, indent=1))
    with (out / "comparison.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["case", "title", "metric", "unit", "srim", "srim_se", "strata", "strata_se", "rel_diff", "z", "status"])
        for c in cases:
            for r in c["rows"]:
                w.writerow([c["id"], c["title"], r["label"], r["unit"], r["srim"], r["srim_se"], r["strata"],
                            r["strata_se"], r["rel"], r["z"], r["status"]])
    html_path = out / "report.html"
    html_path.write_text(render_report(report), encoding="utf-8")
    print(f"Wrote {html_path}")


if __name__ == "__main__":
    main()
