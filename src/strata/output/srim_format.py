"""Write results in SRIM's traditional text formats.

The files follow SRIM-2013's layout (headers, 100-row depth tables, units) closely
enough for existing scripts, including pysrim's parsers, to read them. Column order
and units match SRIM. Header wording differs only where STRATA has nothing to report.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


CRLF = "\r\n"


def _hdr(res, what: str) -> list:
    ion = res.ion
    job = res.job
    lines = [
        " " + "=" * 64,
        f"     STRATA {what}  (SRIM-compatible format)",
        " " + "=" * 64,
        f" Ion = {ion['symbol']}   Energy = {job.ion.energy_keV:g} keV",
        f" Ion Angle to Surface = {job.ion.angle_deg:g} degrees",
        "============= TARGET MATERIAL ======================================",
    ]
    for li, layer in enumerate(job.target, start=1):
        lines.append(f"Layer  {li} : {layer.name}")
        lines.append(f"Layer Width = {layer.thickness_A:.2E} A ;")
        N = res.prep.arrays["layer_N"][li - 1] * 1e24
        lines.append(f"  Layer # {li}- Density = {N:.3E} atoms/cm3 = {layer.density:.3f} g/cm3")
        els = [a for a in res.atoms if a["layer"] == li - 1]
        m_tot = sum(a["fraction"] * a["mass"] for a in els)
        for a in els:
            lines.append(
                f"  Layer # {li}- {a['symbol']} = {a['fraction'] * 100:6.2f}  Atomic Percent = "
                f"{a['fraction'] * a['mass'] / m_tot * 100:6.2f}  Mass Percent"
            )
    lines.append("=" * 68)
    lines.append(f" Total Ions calculated ={res.n_ions:.2f}")
    return lines


def _table(lines: list, header: list, rows: np.ndarray, fmt="{:.4E}") -> list:
    lines = list(lines)
    lines.append("=" * 68)
    lines += header
    lines.append("  ".join("-" * 11 for _ in range(rows.shape[1])))
    for r in rows:
        lines.append("  ".join(f"{v:.5E}" if i == 0 else fmt.format(v) for i, v in enumerate(r)))
    return lines


def _write(path: Path, lines: list):
    path.write_bytes((CRLF.join(lines) + CRLF).encode("ascii", errors="replace"))


def write_all(res, outdir) -> list:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    # SRIM labels each depth interval by its upper edge (it prints e.g. 20.01 for 0-20 A)
    depth = res.depth_edges_A[1:]
    n_at = len(res.atoms)
    labels = [res.atom_label(k) for k in range(n_at)]

    def prof(name):
        return res.profile(name).values

    # RANGE.txt: ion and recoil distributions, (atoms/cm3)/(atoms/cm2)
    cols = [depth, prof("ions")] + [prof(f"recoils_at_rest_{lab}") for lab in labels]
    head = ["   DEPTH         Ions      " + "  ".join(f"{lab:>10s}" for lab in labels),
            "   (Ang.)   (Atoms/cm3)/(Atoms/cm2)  -- recoil distributions"]
    _write(out / "RANGE.txt", _table(_hdr(res, "Ion and Recoil Range Distribution"), head, np.column_stack(cols)))
    written.append("RANGE.txt")

    # VACANCY.txt: vacancies/(Angstrom-ion): knock-ons by ions, then per target atom by recoils
    if res.job.simulation.mode == "quick":
        vcols = [depth, prof("vacancies_by_ions"), prof("vacancies_by_recoils")]
        head = ["   TARGET     VAC/ANGSTROM-ION", "   DEPTH      Knock-Ons    Vacancies by recoils",
                "   (Ang.)"]
    else:
        per_rec = [prof(f"vacancies_{lab}") for lab in labels]
        vcols = [depth, prof("vacancies_by_ions")] + per_rec
        head = ["   TARGET     VAC/ANGSTROM-ION", "   DEPTH      Knock-Ons    " + "  ".join(f"{lab:>10s}" for lab in labels),
                "   (Ang.)"]
    _write(out / "VACANCY.txt", _table(_hdr(res, "Vacancy Distribution"), head, np.column_stack(vcols)))
    written.append("VACANCY.txt")

    # NOVAC.txt: replacement collisions
    if res.job.simulation.mode in ("full", "monolayer"):
        rcols = [depth] + [prof(f"replacements_{lab}") for lab in labels]
        head = ["   DEPTH     Replacement Collisions per (Angstrom-Ion)", "   (Ang.)    " + "  ".join(labels)]
        _write(out / "NOVAC.txt", _table(_hdr(res, "Replacement Collisions"), head, np.column_stack(rcols)))
        written.append("NOVAC.txt")

    # IONIZ.txt: ionization energy loss, eV/(Angstrom-ion)
    head = ["   TARGET       IONIZ.         IONIZ.", "   DEPTH       by IONS      by RECOILS",
            "   (Ang.)    eV/(Angstrom-Ion)  eV/(Angstrom-Ion)"]
    _write(out / "IONIZ.txt", _table(_hdr(res, "Ionization"), head,
                                     np.column_stack([depth, prof("ionization_by_ions"), prof("ionization_by_recoils")])))
    written.append("IONIZ.txt")

    # PHONON.txt
    head = ["   TARGET       PHONONS        PHONONS", "   DEPTH       by IONS      by RECOILS",
            "   (Ang.)    eV/(Angstrom-Ion)  eV/(Angstrom-Ion)"]
    _write(out / "PHONON.txt", _table(_hdr(res, "Phonons"), head,
                                      np.column_stack([depth, prof("phonons_by_ions"), prof("phonons_by_recoils")])))
    written.append("PHONON.txt")

    # E2RECOIL.txt: energy from ions to recoils, then energy absorbed per target atom
    ecols = [depth, prof("energy_to_recoils")] + [prof(f"energy_absorbed_{lab}") for lab in labels]
    head = ["   DEPTH      Energy from Ions    Energy Absorbed by Target Atoms",
            "   (Ang.)     eV/(Angstrom-Ion)   " + "  ".join(labels)]
    _write(out / "E2RECOIL.txt", _table(_hdr(res, "Energy to Recoils"), head, np.column_stack(ecols)))
    written.append("E2RECOIL.txt")

    # RANGE_3D.txt: final position of every stopped ion
    rec = res.data.ion_rec
    stopped = res.stopped_mask
    lines = _hdr(res, "3D Ion Ranges")
    lines += ["-" * 68, "Ion        Depth (X)     Lateral (Y)   Lateral (Z)",
              "Number     (Angstrom)    (Angstrom)    (Angstrom)", "------- ----------- ----------- -----------"]
    idx = np.nonzero(stopped)[0]
    for i in idx:
        lines.append(f"{i + 1:7d} {rec[i, 0]:11.4E} {rec[i, 1]:11.4E} {rec[i, 2]:11.4E}")
    _write(out / "RANGE_3D.txt", lines)
    written.append("RANGE_3D.txt")

    # BACKSCAT.txt and TRANSMIT.txt
    for mask, name, title in ((res.back_mask, "BACKSCAT.txt", "Backscattered Ions"),
                              (res.trans_mask, "TRANSMIT.txt", "Transmitted Ions")):
        lines = _hdr(res, title)
        lines += ["-" * 68,
                  " Ion  Atom   Energy        Depth       Lateral-Pos.  Lateral-Pos.   Atom Direction",
                  " Numb Numb    (eV)          X (A)        Y (A)         Z (A)       Cos(X)   Cos(Y)   Cos(Z)"]
        for i in np.nonzero(mask)[0]:
            r = rec[i]
            lines.append(f"T{i + 1:7d} {res.ion['Z']:3d} {r[3]:.4E} {r[0]:.4E} {r[1]:.4E} {r[2]:.4E} "
                         f"{r[4]:8.5f} {r[5]:8.5f} {r[6]:8.5f}")
        _write(out / name, lines)
        written.append(name)

    # SPUTTER.txt
    if len(res.data.sputtered):
        lines = _hdr(res, "Sputtered Atoms")
        lines += ["-" * 68,
                  " Ion  Atom   Energy      Lateral-Pos.  Lateral-Pos.   Atom Direction",
                  " Numb Numb    (eV)        Y (A)         Z (A)       Cos(X)   Cos(Y)   Cos(Z)"]
        for r in res.data.sputtered:
            k = int(r[0])
            lines.append(f"S{int(r[7]) + 1:7d} {res.atoms[k]['Z']:3d} {r[1]:.4E} {r[2]:.4E} {r[3]:.4E} "
                         f"{r[4]:8.5f} {r[5]:8.5f} {r[6]:8.5f}")
        _write(out / "SPUTTER.txt", lines)
        written.append("SPUTTER.txt")

    # TDATA.txt: summary in plain text
    s = res.summary()
    lines = _hdr(res, "Summary")
    lines += [
        "",
        f" Ion Average Range       = {s['projected_range_A']:.4E} A   Straggling = {s['straggling_A']:.4E} A",
        f" Skewness                = {s['skewness']:.4f}       Kurtosis   = {s['kurtosis']:.4f}",
        f" Lateral Projected Range = {s['lateral_projected_range_A']:.4E} A   Straggling = {s['lateral_straggling_A']:.4E} A",
        f" Radial Range            = {s['radial_range_A']:.4E} A   Straggling = {s['radial_straggling_A']:.4E} A",
        f" Backscattered Ions      = {s['fractions']['backscattered'] * res.n_ions:.0f}",
        f" Transmitted Ions        = {s['fractions']['transmitted'] * res.n_ions:.0f}",
        f" Vacancies/Ion           = {s['damage']['vacancies_per_ion']:.4f}",
        f" Total Sputtering Yield  = {s['sputtering']['total_yield']:.4f} atoms/ion",
        "",
        " Energy loss (%)          Ions     Recoils",
        f"   Ionization         {s['energy_partition_percent']['ionization_ions']:8.2f}  {s['energy_partition_percent']['ionization_recoils']:8.2f}",
        f"   Phonons            {s['energy_partition_percent']['phonons_ions']:8.2f}  {s['energy_partition_percent']['phonons_recoils']:8.2f}",
        f"   Vacancies (binding){s['energy_partition_percent']['vacancy_energy']:8.2f}",
    ]
    _write(out / "TDATA.txt", lines)
    written.append("TDATA.txt")
    return written
