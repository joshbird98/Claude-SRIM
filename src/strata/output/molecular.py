"""Output files for molecular ions: the molecule as a whole, plus each kind of atom in fragments/<species>/."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

from .tables import _clean, dpa_profile


def summary_dict(res, fluence_cm2=None) -> dict:
    s = res.summary()
    s["job"] = res.job.model_dump(mode="json", exclude_none=True)
    s["strata_version"] = __import__("strata").__version__
    if fluence_cm2:
        s["fluence_cm2"] = fluence_cm2
        s["fluence_unit"] = "molecules/cm2"
        peaks = res.peak_concentrations(fluence_cm2)
        s["peak_concentration_by_species"] = {k: {"atoms_cm3": v, "depth_A": d} for k, (v, d) in peaks.items()}
        first = next(iter(peaks.values()))
        s["peak_concentration_cm3"], s["peak_concentration_depth_A"] = first  # the first species of the formula
        s["peak_dpa"] = float(dpa_profile(res, fluence_cm2).max())
        if res.n_molecules and any(f.count > 1 for f in res.fragments):
            sp = next(f.species for f in res.fragments if f.count > 1)
            s["neighbours"] = res.neighbours(fluence_cm2, species=sp)
        from .tables import fluence_warnings

        s["warnings"] = list(s.get("warnings", [])) + fluence_warnings(res, fluence_cm2)
    return _clean(s)


def profile_table(res, fluence_cm2=None):
    names = ["depth_A", "depth_nm"]
    cols = [res.depth_A, res.depth_A / 10.0]
    for p in res.profiles():
        names += [f"{p.name} [{p.unit}]", f"{p.name}_err"]
        cols += [p.values, p.error]
    if fluence_cm2:
        for f in res.fragments:
            names.append(f"concentration_{f.species} [atoms/cm3]")
            cols.append(res.profile(f"ions_{f.species}").values * fluence_cm2)
        names.append("dpa")
        cols.append(dpa_profile(res, fluence_cm2))
    return names, np.column_stack(cols)


MAX_PAIR_COLUMNS = 45  # the pairs of a 10-atom molecule; C60's 1770 would make a file of millions of cells


def write_pairs(res, path) -> None:
    """One row per molecule: where each of its atoms stopped, and (up to 10 atoms) the sibling distances."""
    n = res.n_molecules
    slots = res._slots(n) if n else []
    labels = []
    for f in res.fragments:
        labels += [f.species if f.count == 1 else f"{f.species}_{j + 1}" for j in range(f.count)]
    pair_idx = [(a, b) for a in range(len(slots)) for b in range(a + 1, len(slots))]
    if len(pair_idx) > MAX_PAIR_COLUMNS:
        pair_idx = []  # the distances' statistics are in summary.json (sibling_pairs)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        head = ["molecule"]
        for lab in labels:
            head += [f"{lab}_x_A", f"{lab}_y_A", f"{lab}_z_A", f"{lab}_stopped"]
        head += [f"r_{labels[a]}_{labels[b]}_A" for a, b in pair_idx]
        w.writerow(head)
        if not n:
            return
        X = np.stack([xyz for _, xyz, _ in slots], axis=1)  # (molecules, atoms, 3)
        ok = np.stack([o for _, _, o in slots], axis=1)
        if pair_idx:
            ia, ib = (np.array(v) for v in zip(*pair_idx))
            dist = np.sqrt(((X[:, ia] - X[:, ib]) ** 2).sum(axis=2))
            both = ok[:, ia] & ok[:, ib]
        for a in range(0, n, 2048):  # a block at a time: formatting every cell in Python is the slow part
            b = min(n, a + 2048)
            xs, oks = X[a:b].tolist(), ok[a:b].astype(int).tolist()
            ds = dist[a:b].tolist() if pair_idx else None
            bs = both[a:b].tolist() if pair_idx else None
            lines = []
            for m in range(b - a):
                row = [str(a + m + 1)]
                for (x, y, z), o in zip(xs[m], oks[m]):
                    row += [f"{x:.6g}", f"{y:.6g}", f"{z:.6g}", str(o)]
                if ds is not None:
                    row += [f"{d:.6g}" if k else "" for d, k in zip(ds[m], bs[m])]
                lines.append(",".join(row))
            fh.write("\r\n".join(lines) + "\r\n")


def write_xlsx(res, path, fluence_cm2=None) -> None:
    import xlsxwriter

    s = summary_dict(res, fluence_cm2)
    wb = xlsxwriter.Workbook(str(path), {"nan_inf_to_errors": True})
    bold = wb.add_format({"bold": True})
    title = wb.add_format({"bold": True, "font_size": 14})
    ws = wb.add_worksheet("Summary")
    ws.set_column(0, 0, 34)
    ws.set_column(1, 8, 14)
    ws.write(0, 0, s["title"], title)
    r = 2
    for k, v in [("Molecule", s["molecule"]["formula"]), ("Mass (u)", s["molecule"]["mass"]),
                 ("Energy (keV)", s["molecule"]["energy_keV"]), ("Angle (deg)", s["molecule"]["angle_deg"]),
                 ("Mode", s["mode"]), ("Molecules", s["molecules"]), ("Run time (s)", s["elapsed_s"]),
                 ("Vacancies per molecule", s["damage"]["vacancies_per_ion"]),
                 ("Sputtering yield (atoms/molecule)", s["sputtering"]["total_yield"])]:
        ws.write(r, 0, k, bold)
        ws.write(r, 1, v)
        r += 1
    r += 1
    head = ["Atom", "Per molecule", "Energy (keV)", "Rp (nm)", "ΔRp (nm)", "Lateral (nm)", "Backscattered", "Vacancies"]
    for c, h in enumerate(head):
        ws.write(r, c, h, bold)
    for fr in s["fragments"]:
        r += 1
        vals = [fr["species"], fr["count"], fr["energy_keV"], (fr["projected_range_A"] or 0) / 10,
                (fr["straggling_A"] or 0) / 10, (fr["lateral_straggling_A"] or 0) / 10,
                fr["fractions"]["backscattered"], fr["vacancies_per_atom"]]
        for c, v in enumerate(vals):
            ws.write(r, c, v)
    if s.get("sibling_pairs"):
        r += 2
        head = ["Sibling pair", "Pairs", "Median (nm)", "Mean (nm)", "10 % (nm)", "90 % (nm)", "Within 5 nm",
                "Within 10 nm"]
        for c, h in enumerate(head):
            ws.write(r, c, h, bold)
        for k, v in s["sibling_pairs"].items():
            r += 1
            for c, x in enumerate([k, v["pairs"], v["median_nm"], v["mean_nm"], v["p10_nm"], v["p90_nm"],
                                   v["fraction_within_nm"]["5"], v["fraction_within_nm"]["10"]]):
                ws.write(r, c, x)
    names, data = profile_table(res, fluence_cm2)
    wp = wb.add_worksheet("Profiles")
    for c, h in enumerate(names):
        wp.write(0, c, h, bold)
    for i, row in enumerate(data, start=1):
        for c, v in enumerate(row):
            wp.write_number(i, c, float(v))
    chart = wb.add_chart({"type": "scatter", "subtype": "straight"})
    for f in res.fragments:
        col = names.index(next(n for n in names if n.startswith(f"ions_{f.species} [")))
        chart.add_series({"name": f.species, "categories": ["Profiles", 1, 1, len(data), 1],
                          "values": ["Profiles", 1, col, len(data), col]})
    chart.set_title({"name": "Implanted atoms per molecule"})
    chart.set_x_axis({"name": "Depth (nm)"})
    chart.set_y_axis({"name": "(atoms/cm3)/(molecules/cm2)"})
    wp.insert_chart(1, len(names) + 1, chart, {"x_scale": 1.6, "y_scale": 1.5})
    wb.close()


def write_outputs(res, outdir, formats, fluence_cm2=None) -> list:
    from ..io import save_job
    from . import write_outputs as write_atomic

    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    if "json" in formats:
        (out / "summary.json").write_text(json.dumps(summary_dict(res, fluence_cm2), indent=2))
        written.append("summary.json")
    if "csv" in formats:
        names, data = profile_table(res, fluence_cm2)
        with open(out / "profiles.csv", "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(names)
            for row in data:
                w.writerow([f"{v:.6g}" for v in row])
        write_pairs(res, out / "pairs.csv")
        written += ["profiles.csv", "pairs.csv"]
    if "xlsx" in formats:
        write_xlsx(res, out / "results.xlsx", fluence_cm2)
        written.append("results.xlsx")
    if "raw" in formats:
        from ..library import RAW, save_raw

        save_raw(res, out / RAW)
        written.append(RAW)
    # each kind of atom as an ordinary run (SRIM-style files, ion lists, its own report)
    each = [f for f in formats if f != "raw"]
    for f, part in zip(res.fragments, res.parts):
        sub = f"fragments/{f.species}"
        fl = fluence_cm2 * f.count if fluence_cm2 else None
        written += [f"{sub}/{x}" for x in write_atomic(part, out / sub, each, fl)]
    save_job(res.job, out / "job.toml")
    written.append("job.toml")
    if "report" in formats:
        from ..report import write_run_report

        write_run_report(res, out / "report.html", fluence_cm2, files=[x for x in written if "/" not in x]
                         + [f"fragments/{f.species}/report.html" for f in res.fragments])
        written.append("report.html")
    return written
