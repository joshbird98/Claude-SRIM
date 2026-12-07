"""Modern outputs: JSON summary, CSV tables, Excel workbook with charts, HDF5 archive."""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating,)):
        o = float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, float) and (math.isnan(o) or math.isinf(o)):
        return None
    return o


def summary_dict(res, fluence_cm2=None) -> dict:
    if getattr(res, "is_molecular", False):
        from .molecular import summary_dict as molecular_summary

        return molecular_summary(res, fluence_cm2)
    s = res.summary()
    s["job"] = res.job.model_dump(mode="json", exclude_none=True)
    s["strata_version"] = __import__("strata").__version__
    if fluence_cm2:
        s["fluence_cm2"] = fluence_cm2
        conc = res.profile("ions").values * fluence_cm2
        s["peak_concentration_cm3"] = float(conc.max())
        s["peak_concentration_depth_A"] = float(res.depth_A[int(np.argmax(conc))])
        dpa = dpa_profile(res, fluence_cm2)
        s["peak_dpa"] = float(dpa.max())
        s["warnings"] = list(s.get("warnings", [])) + fluence_warnings(res, fluence_cm2)
    return _clean(s)


def fluence_warnings(res, fluence_cm2) -> list:
    """Where a fluence takes the results past what STRATA (like SRIM) models: it keeps the target as it was,
    so the implanted atoms must stay a minor part of it, and sputtering must not remove a good part of
    the implanted layer."""
    if not fluence_cm2 or res.n_ions == 0:
        return []
    w = []
    a = res.prep.arrays
    conc = res.profile("ions").values * fluence_cm2  # atoms/cm3
    i = int(np.argmax(conc))
    L = min(int(np.searchsorted(a["layer_x1"], res.depth_A[i], side="right")), len(a["layer_x1"]) - 1)
    share = conc[i] / (a["layer_N"][L] * 1e24)
    if share > 0.1:
        w.append(f"At {fluence_cm2:.3g} /cm² the implanted atoms reach {share:.0%} of the target's atoms at the peak "
                 f"({res.depth_A[i] / 10:.3g} nm). STRATA, like SRIM, keeps the target as it was, so at this level "
                 "the real profile is changed by the implanted atoms themselves (swelling, saturation, sputtering).")
    if res.job.simulation.mode in ("full", "monolayer"):
        rp = res.range_stats["projected"]["mean"]
        removed_A = res.sputtering()["total_yield"] * fluence_cm2 / (a["layer_N"][0] * 1e24) * 1e8
        if rp == rp and rp > 0 and removed_A > 0.3 * rp:
            w.append(f"At {fluence_cm2:.3g} /cm² sputtering would remove about {removed_A / 10:.3g} nm of the surface, "
                     f"against a projected range of {rp / 10:.3g} nm: the implanted profile would be cut back and "
                     "moved towards the surface, which a single static calculation does not show.")
    return w


def dpa_profile(res, fluence_cm2):
    """Displacements per atom vs depth for a given fluence [ions/cm2]."""
    if res.job.simulation.mode == "quick":
        v = res.profile("vacancies_by_ions").values + res.profile("vacancies_by_recoils").values
    else:
        v = sum(res.profile(f"vacancies_{res.atom_label(k)}").values for k in range(len(res.atoms)))
    # local atomic density at each depth [atoms/A^3]
    N = np.empty_like(res.depth_A)
    x1 = res.prep.arrays["layer_x1"]
    for i, x in enumerate(res.depth_A):
        L = int(np.searchsorted(x1, x, side="right"))
        N[i] = res.prep.arrays["layer_N"][min(L, len(x1) - 1)]
    # vacancies/(A ion) * ions/cm2 * 1e-16 cm2/A2 / atoms/A3
    return v * fluence_cm2 * 1e-16 / N


def write_json(res, path, fluence_cm2=None):
    Path(path).write_text(json.dumps(summary_dict(res, fluence_cm2), indent=2))


def profile_table(res, fluence_cm2=None):
    profs = res.profiles()
    names = ["depth_A", "depth_nm"]
    cols = [res.depth_A, res.depth_A / 10.0]
    for p in profs:
        names += [f"{p.name} [{p.unit}]", f"{p.name}_err"]
        cols += [p.values, p.error]
    if fluence_cm2:
        names += ["ion_concentration [atoms/cm3]", "dpa"]
        cols += [res.profile("ions").values * fluence_cm2, dpa_profile(res, fluence_cm2)]
    return names, np.column_stack(cols)


ION_STATUS = {0: "stopped", 1: "backscattered", 2: "transmitted", 3: "stopped(replacement)"}
_CSV_BLOCK = 4096  # rows formatted per write: small enough that other threads get the GIL often


def _write_table(f, header, numbers, first, labels):
    """Write rows `first[i], labels[i], numbers[i, :]` as CSV, a block at a time.

    The same bytes csv.writer gives for these values (no field needs quoting), in about
    40% of the time: 200,000 ions take a third of a second instead of most of a second."""
    f.write(",".join(header) + "\r\n")
    fmt = ",".join(["{}", "{}"] + ["{:.6g}"] * numbers.shape[1]) + "\r\n"
    for a in range(0, len(numbers), _CSV_BLOCK):
        b = a + _CSV_BLOCK
        f.write("".join(fmt.format(n, s, *v)
                        for n, s, v in zip(first[a:b], labels[a:b], numbers[a:b].tolist())))


def write_csv(res, outdir, fluence_cm2=None) -> list:
    out = Path(outdir)
    names, data = profile_table(res, fluence_cm2)
    with open(out / "profiles.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(names)
        for row in data:
            w.writerow([f"{v:.6g}" for v in row])
    written = ["profiles.csv"]
    rec = np.asarray(res.data.ion_rec, dtype=float)
    with open(out / "ions.csv", "w", newline="") as f:
        status = [ION_STATUS.get(s, "?") for s in rec[:, 7].astype(np.int64).tolist()]
        _write_table(f, ["ion", "status", "x_A", "y_A", "z_A", "energy_eV", "cos_x", "cos_y", "cos_z"],
                     rec[:, :7], range(1, len(rec) + 1), status)
    written.append("ions.csv")
    sput = np.asarray(res.data.sputtered, dtype=float)
    if len(sput):
        with open(out / "sputtered.csv", "w", newline="") as f:
            kinds = sput[:, 0].astype(np.int64).tolist()
            label = {k: res.atom_label(k) for k in set(kinds)}
            element = [label[k] for k in kinds]
            _write_table(f, ["ion", "element", "energy_eV", "y_A", "z_A", "cos_x", "cos_y", "cos_z"],
                         sput[:, 1:7], (sput[:, 7].astype(np.int64) + 1).tolist(), element)
        written.append("sputtered.csv")
    return written


XLSX_MAX_IONS = 50_000


def write_xlsx(res, path, fluence_cm2=None):
    """Excel workbook: summary, profile table with native charts, ion list."""
    import xlsxwriter

    s = summary_dict(res, fluence_cm2)
    wb = xlsxwriter.Workbook(str(path), {"nan_inf_to_errors": True})
    bold = wb.add_format({"bold": True})
    title = wb.add_format({"bold": True, "font_size": 14})
    num = wb.add_format({"num_format": "0.000E+00"})
    pct = wb.add_format({"num_format": "0.00"})

    ws = wb.add_worksheet("Summary")
    ws.set_column(0, 0, 34)
    ws.set_column(1, 3, 16)
    ws.write(0, 0, s["title"], title)
    rows = [
        ("Ion", f"{s['ion']['symbol']} ({s['ion']['mass']:.3f} amu)"),
        ("Energy (keV)", s["ion"]["energy_keV"]),
        ("Angle (deg)", s["ion"]["angle_deg"]),
        ("Mode", s["mode"]),
        ("Ions simulated", s["ions"]),
        ("Run time (s)", s["elapsed_s"]),
        ("Threads", s["threads"]),
        ("", ""),
        ("Projected range (nm)", s["projected_range_A"] / 10 if s["projected_range_A"] else None),
        ("Straggling (nm)", s["straggling_A"] / 10 if s["straggling_A"] else None),
        ("Skewness", s["skewness"]),
        ("Kurtosis", s["kurtosis"]),
        ("Lateral projected range (nm)", (s["lateral_projected_range_A"] or 0) / 10),
        ("Lateral straggling (nm)", (s["lateral_straggling_A"] or 0) / 10),
        ("Radial range (nm)", (s["radial_range_A"] or 0) / 10),
        ("Backscattered fraction", s["fractions"]["backscattered"]),
        ("Transmitted fraction", s["fractions"]["transmitted"]),
        ("Vacancies per ion", s["damage"]["vacancies_per_ion"]),
        ("Sputtering yield (atoms/ion)", s["sputtering"]["total_yield"]),
    ]
    if fluence_cm2:
        rows += [("Fluence (ions/cm2)", fluence_cm2), ("Peak concentration (atoms/cm3)", s["peak_concentration_cm3"]),
                 ("Peak dpa", s["peak_dpa"])]
    for i, (k, v) in enumerate(rows, start=2):
        ws.write(i, 0, k, bold if k else None)
        if isinstance(v, float):
            ws.write_number(i, 1, v, num if (abs(v) > 1e4 or (0 < abs(v) < 1e-2)) else None)
        elif v is not None:
            ws.write(i, 1, v)
    r0 = len(rows) + 4
    ws.write(r0, 0, "Energy partition (% of incident energy)", bold)
    for j, (k, v) in enumerate(s["energy_partition_percent"].items(), start=1):
        ws.write(r0 + j, 0, k)
        ws.write_number(r0 + j, 1, v or 0.0, pct)
    r1 = r0 + len(s["energy_partition_percent"]) + 2
    ws.write(r1, 0, "Target layers", bold)
    for j, layer in enumerate(res.job.target, start=1):
        comp = ", ".join(f"{e.element}:{e.fraction:g}" for e in layer.elements)
        ws.write(r1 + j, 0, f"{j}. {layer.name}")
        ws.write(r1 + j, 1, f"{layer.thickness_A / 10:g} nm")
        ws.write(r1 + j, 2, f"{layer.density:g} g/cm3")
        ws.write(r1 + j, 3, comp)
    for w in s.get("warnings", []):
        r1 += 1
        ws.write(r1 + len(res.job.target) + 1, 0, "Warning: " + w)

    names, data = profile_table(res, fluence_cm2)
    wp = wb.add_worksheet("Profiles")
    wp.freeze_panes(1, 2)
    for j, n in enumerate(names):
        wp.write(0, j, n, bold)
        wp.set_column(j, j, 14)
    for i, row in enumerate(data, start=1):
        for j, v in enumerate(row):
            wp.write_number(i, j, float(v) if np.isfinite(v) else 0.0)
    n = data.shape[0]

    def col_of(name_start):
        for j, nm in enumerate(names):
            if nm.startswith(name_start):
                return j
        return None

    charts = [
        ("Ion distribution", "ions [", "(atoms/cm3)/(atoms/cm2)"),
        ("Vacancies by recoils", "vacancies_by_recoils", "vacancies/(A ion)"),
        ("Ionization by ions", "ionization_by_ions", "eV/(A ion)"),
        ("Phonons by recoils", "phonons_by_recoils", "eV/(A ion)"),
    ]
    wc = wb.add_worksheet("Charts")
    for ci, (ttl, key, unit) in enumerate(charts):
        j = col_of(key)
        if j is None:
            continue
        ch = wb.add_chart({"type": "scatter", "subtype": "straight"})
        ch.add_series({"name": ttl, "categories": ["Profiles", 1, 1, n, 1], "values": ["Profiles", 1, j, n, j],
                       "line": {"width": 1.75}})
        ch.set_title({"name": ttl})
        ch.set_x_axis({"name": "Depth (nm)", "min": 0})
        ch.set_y_axis({"name": unit, "num_format": "0.0E+00"})
        ch.set_legend({"none": True})
        ch.set_size({"width": 620, "height": 360})
        wc.insert_chart(1 + 19 * (ci // 2), 1 + 10 * (ci % 2), ch)

    wi = wb.add_worksheet("Ions")
    head = ["ion", "status", "x (A)", "y (A)", "z (A)", "E (eV)"]
    for j, h in enumerate(head):
        wi.write(0, j, h, bold)
    rec = res.data.ion_rec
    nmax = min(len(rec), XLSX_MAX_IONS)  # Excel writing costs ~4 µs a cell: 200,000 ions took seconds
    for i in range(nmax):
        r = rec[i]
        wi.write_row(i + 1, 0, [i + 1, int(r[7]), float(r[0]), float(r[1]), float(r[2]), float(r[3])])
    if len(rec) > nmax:
        wi.write(nmax + 2, 0, f"(the first {nmax:,} of {len(rec):,} ions; ions.csv has them all)")
    wb.close()


def write_hdf5(res, path, fluence_cm2=None):
    import h5py

    with h5py.File(path, "w") as h:
        h.attrs["summary_json"] = json.dumps(summary_dict(res, fluence_cm2))
        h.attrs["job_json"] = res.job.model_dump_json()
        h.create_dataset("depth_A", data=res.depth_A)
        g = h.create_group("profiles")
        for p in res.profiles():
            d = g.create_dataset(p.name, data=p.values)
            d.attrs["unit"] = p.unit
            g.create_dataset(p.name + "_err", data=p.error)
        h.create_dataset("ions", data=res.data.ion_rec, compression="gzip")
        h["ions"].attrs["columns"] = "x_A,y_A,z_A,energy_eV,cos_x,cos_y,cos_z,status(0 stopped,1 back,2 trans,3 repl)"
        if len(res.data.sputtered):
            h.create_dataset("sputtered", data=res.data.sputtered, compression="gzip")
            h["sputtered"].attrs["columns"] = "atom_index,energy_eV,y_A,z_A,cos_x,cos_y,cos_z,ion_index"
        h.create_dataset("tally_raw", data=res.data.tally)
        h.create_dataset("scalars_raw", data=res.data.scal)
