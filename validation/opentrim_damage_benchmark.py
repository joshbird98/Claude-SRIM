"""Compare STRATA quick-damage (Kinchin-Pease) vacancies with SRIM-2013.

Reference data: OpenTRIM's validation/damage_generation (MIT licence), which lists SRIM-2013
vacancies per ion in Quick-Calculation mode (sum of both VACANCY.txt columns) for
5 projectiles x 15 elemental targets, 10000 ions each.

Usage: python validation/opentrim_damage_benchmark.py [--ions 2000] [--proj H,He] [--flight-path srim]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

import strata
from strata.physics import stopping

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "opentrim_srim_damage"

PROJECTILES = [("H", 1, 1.008, 1.0), ("He", 2, 4.003, 1.0), ("Al", 13, 26.982, 3.0), ("Fe", 26, 55.935, 5.0),
               ("Au", 79, 196.967, 10.0)]
TARGETS = [
    ("Li", 3, 6.94, 0.534, 25, 1.1), ("C", 6, 12.01, 2.253, 40, 11), ("Al", 13, 26.98, 2.702, 25, 2.3),
    ("Si", 14, 28.09, 2.3212, 33, 7), ("V", 23, 50.94, 5.96, 40, 5.4), ("Fe", 26, 55.84, 7.8658, 40, 5.8),
    ("Ni", 28, 58.69, 8.8955, 40, 5.9), ("Cu", 29, 63.54, 8.92, 20, 4.4), ("Se", 34, 78.96, 4.81, 40, 3),
    ("Mo", 42, 95.94, 10.206, 60, 10.5), ("Nd", 60, 144.24, 7.008, 40, 3), ("W", 74, 183.84, 19.35, 90, 13.2),
    ("Au", 79, 196.97, 19.311, 40, 3.8), ("Pb", 82, 207.21, 11.343, 25, 2.1), ("U", 92, 238.03, 19.043, 60, 2.6),
]


def csda_path_A(z1, m1, e_eV, z2, m2, rho):
    N = rho * 0.60221408 / m2
    E = np.geomspace(10.0, e_eV, 400)
    se = stopping.electronic_xs(z1, m1, z2, E) * 10 * N
    sn = stopping.nuclear_xs(z1, m1, z2, m2, E) * 10 * N
    return float(np.trapezoid(1.0 / (se + sn), E))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--ions", type=int, default=2000)
    ap.add_argument("--proj", default="")
    ap.add_argument("--targets", default="")
    ap.add_argument("--flight-path", default="srim")
    ap.add_argument("--tmin", type=float, default=0.2)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    srim = np.loadtxt(DATA / "SRIM_QC.dat")
    ot = np.loadtxt(DATA / "OTRIM_QC.dat")
    projs = [p for p in PROJECTILES if not args.proj or p[0] in args.proj.split(",")]
    tgts = [t for t in TARGETS if not args.targets or t[0] in args.targets.split(",")]
    rows = []
    for p in projs:
        ip = [q[0] for q in PROJECTILES].index(p[0])
        for t in tgts:
            it = [q[0] for q in TARGETS].index(t[0])
            path = csda_path_A(p[1], p[2], p[3] * 1e6, t[1], t[2], t[3])
            job = strata.Job(
                ion=strata.Ion(species=p[0], energy_keV=p[3] * 1000, mass=p[2]),
                target=[strata.Layer(name=t[0], thickness=1.6 * path, density=t[3],
                                     elements=[strata.Element(element=t[0], mass=t[2], Ed=t[4], El=t[5])])],
                simulation=strata.Simulation(mode="quick", ions=args.ions, flight_path=args.flight_path,
                                             tmin_eV=args.tmin, seed=7),
            )
            res = strata.run(job)
            v = res.damage()["vacancies_per_ion"]
            ref = srim[it, ip]
            rows.append({"proj": p[0], "target": t[0], "strata": v, "srim": ref, "opentrim": ot[it, ip],
                         "diff_pct": (v / ref - 1) * 100, "opentrim_diff_pct": (ot[it, ip] / ref - 1) * 100,
                         "transmitted": res.fractions["transmitted"], "ions_per_s": res.n_ions / res.elapsed_s})
            r = rows[-1]
            print(f"{p[0]:>3} -> {t[0]:<3} STRATA {v:10.2f}  SRIM {ref:10.2f}  diff {r['diff_pct']:+6.1f}%  "
                  f"(OpenTRIM {r['opentrim_diff_pct']:+5.1f}%)  {r['ions_per_s']:.0f} ions/s", flush=True)
    d = np.array([r["diff_pct"] for r in rows])
    print(f"\nmean |diff| = {np.mean(np.abs(d)):.2f}%   max |diff| = {np.max(np.abs(d)):.2f}%")
    if args.out:
        Path(args.out).write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
