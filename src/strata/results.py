"""Analysis of a finished run: range statistics, depth profiles, yields, energy partition."""

from __future__ import annotations

import functools

import math
from dataclasses import dataclass

import numpy as np

from .core import kernel as K
from .core.runner import RunData


@dataclass
class Profile:
    name: str
    unit: str
    values: np.ndarray
    error: np.ndarray  # one standard error


def atom_groups(res, max_lines: int = 8) -> list:
    """How to draw per-atom profiles: [(None, [k]), ...] one line per target atom, or, with more atoms than
    max_lines (a target of many layers), [(symbol, [k, ...]), ...] one line per element over all its layers."""
    if len(res.atoms) <= max_lines:
        return [(None, [k]) for k in range(len(res.atoms))]
    groups = {}
    for k, a in enumerate(res.atoms):
        groups.setdefault(a["symbol"], []).append(k)
    return list(groups.items())


def summed_profile(res, prefix: str, atoms, name: str = "") -> "Profile":
    """The sum of res.profile(f"{prefix}_{atom label}") over the atoms given (errors added in quadrature)."""
    ps = [res.profile(f"{prefix}_{res.atom_label(k)}") for k in atoms]
    if len(ps) == 1:
        return ps[0]
    return Profile(name or prefix, ps[0].unit, sum(p.values for p in ps), np.sqrt(sum(p.error ** 2 for p in ps)))


def _moments(v: np.ndarray) -> dict:
    n = v.size
    if n == 0:
        return {"n": 0, "mean": float("nan"), "std": float("nan"), "skewness": float("nan"),
                "kurtosis": float("nan"), "sem": float("nan")}
    m = float(v.mean())
    d = v - m
    var = float(np.mean(d * d))
    sd = math.sqrt(var)
    skew = float(np.mean(d ** 3) / sd ** 3) if sd > 0 else 0.0
    kurt = float(np.mean(d ** 4) / var ** 2) if var > 0 else 0.0
    return {"n": int(n), "mean": m, "std": sd, "skewness": skew, "kurtosis": kurt, "sem": sd / math.sqrt(n)}


class Results:
    def __init__(self, data: RunData):
        self.data = data
        prep = data.prep
        self.prep = prep
        self.job = prep.job
        self.ion = prep.ion
        self.atoms = prep.atoms
        self.n_ions = data.n_ions
        self.elapsed_s = data.elapsed_s
        self.threads = data.threads
        self.width_A = prep.width
        self.bin_width_A = prep.bin_width
        nb = prep.arrays["nbins"]
        self.depth_A = (np.arange(nb) + 0.5) * self.bin_width_A
        self.depth_edges_A = np.arange(nb + 1) * self.bin_width_A
        self.E0_eV = prep.arrays["E0"]

        rec = data.ion_rec
        st = rec[:, K.I_STATUS]
        self.stopped_mask = (st == K.STATUS_STOPPED) | (st == K.STATUS_REPLACED)
        self.back_mask = st == K.STATUS_BACK
        self.trans_mask = st == K.STATUS_TRANS
        self.final_xyz = rec[:, 0:3]

    # ------------------------------------------------------------------ helpers
    def _row(self, r):
        return self.data.tally[r]

    def _profile(self, r, name, unit, scale):
        n = max(self.n_ions, 1)
        t = self.data.tally[r]
        tsq = self.data.tally_sq[r]
        k = max(self.data.n_chunks, 2)
        ss = np.maximum(tsq - t * t / n, 0.0)
        # chunks have (nearly) equal size, so the spread of chunk means gives the
        # standard error of the per-ion mean: sqrt(ss / (n (k - 1)))
        sem = np.sqrt(ss / (n * (k - 1)))
        return Profile(name, unit, t / n * scale, sem * scale)

    def _sem_total(self, total, sq):
        """Standard error of a per-ion mean from chunk totals (sum over chunks of t^2/m)."""
        n = max(self.n_ions, 1)
        k = max(self.data.n_chunks, 2)
        ss = max(sq - total * total / n, 0.0)
        return math.sqrt(ss / (n * (k - 1)))

    def tally_mean(self, *rows) -> tuple:
        """Per-ion mean of the depth-integrated tally rows given, and its standard error."""
        n = max(self.n_ions, 1)
        t = sum(self.data.tally[r].sum() for r in rows)
        if len(rows) == 1:
            sq = self.data.tally_tot_sq[rows[0]]
            return t / n, self._sem_total(t, sq)
        # several rows: errors combined as if independent (an approximation)
        se = math.sqrt(sum(self._sem_total(self.data.tally[r].sum(), self.data.tally_tot_sq[r]) ** 2 for r in rows))
        return t / n, se

    def scalar_mean(self, i) -> tuple:
        n = max(self.n_ions, 1)
        t = self.data.scal[i]
        return t / n, self._sem_total(t, self.data.scal_sq[i])

    @functools.cached_property
    def _atom_labels(self) -> list:
        n = {}
        for a in self.atoms:
            n[a["symbol"]] = n.get(a["symbol"], 0) + 1
        return [f"{a['symbol']}{k + 1}" if n[a["symbol"]] > 1 else a["symbol"] for k, a in enumerate(self.atoms)]

    def atom_label(self, k):
        return self._atom_labels[k]

    # ------------------------------------------------------------------ statistics
    @functools.cached_property
    def range_stats(self) -> dict:  # cached: a Results never changes, and drawing one asks for this a few times
        x, y, z = (self.final_xyz[self.stopped_mask, i] for i in range(3))
        r = np.sqrt(y * y + z * z)
        out = {
            "projected": _moments(x),
            "lateral_y": _moments(y),
            "lateral_z": _moments(z),
            "radial": _moments(r),
        }
        out["lateral_projected_range"] = float(np.mean(np.abs(y))) if y.size else float("nan")
        out["lateral_straggling"] = float(np.sqrt(np.mean(y * y))) if y.size else float("nan")
        return out

    @property
    def fractions(self) -> dict:
        n = max(len(self.stopped_mask), 1)  # of the ion records (a live preview may hold a sample of them)
        return {
            "stopped": float(self.stopped_mask.sum() / n),
            "backscattered": float(self.back_mask.sum() / n),
            "transmitted": float(self.trans_mask.sum() / n),
        }

    def energy_partition(self) -> dict:
        """Where the ion's energy went, as % of the incident energy (SRIM's summary table)."""
        n = max(self.n_ions, 1)
        E = self.E0_eV * n
        t = self.data.tally
        s = self.data.scal
        part = {
            "ionization_ions": t[K.T_IONIZ_ION].sum() / E * 100,
            "ionization_recoils": t[K.T_IONIZ_REC].sum() / E * 100,
            "phonons_ions": t[K.T_PHON_ION].sum() / E * 100,
            "phonons_recoils": t[K.T_PHON_REC].sum() / E * 100,
            "vacancy_energy": t[K.T_EVAC].sum() / E * 100,
            "backscattered": s[K.S_E_BACK] / E * 100,
            "transmitted": s[K.S_E_TRANS] / E * 100,
            "sputtered": s[K.S_E_SPUT] / E * 100,
            "transmitted_recoils": s[K.S_E_TRANS_RECOILS] / E * 100,
        }
        if self.job.simulation.mode in ("ions-only", "quick"):
            # recoil energy is not transported: e2recoil already split into the rows above
            pass
        part["total"] = sum(part.values())
        return {k: float(v) for k, v in part.items()}

    def damage(self) -> dict:
        n = max(self.n_ions, 1)
        t = self.data.tally
        nb_atoms = len(self.atoms)
        per_atom = {}
        tot_vac = 0.0
        tot_rep = 0.0
        for k in range(nb_atoms):
            row = K.N_FIXED_ROWS + K.ROWS_PER_ATOM * k
            v = t[row + K.A_VAC].sum() / n
            rp = t[row + K.A_REPL].sum() / n
            it = t[row + K.A_INT].sum() / n
            per_atom[self.atom_label(k)] = {"vacancies": v, "replacements": rp, "interstitials": it}
            tot_vac += v
            tot_rep += rp
        out = {"pka_per_ion": self.data.scal[K.S_PKA] / n, "per_atom": per_atom}
        if self.job.simulation.mode == "quick":
            out["vacancies_per_ion"] = (t[K.T_VAC_ION].sum() + t[K.T_VAC_REC].sum()) / n
            out["vacancies_by_ion"] = t[K.T_VAC_ION].sum() / n
            out["vacancies_by_recoils"] = t[K.T_VAC_REC].sum() / n
        else:
            out["vacancies_per_ion"] = tot_vac
            out["vacancies_by_ion"] = t[K.T_VAC_ION].sum() / n
            out["vacancies_by_recoils"] = t[K.T_VAC_REC].sum() / n
            out["replacements_per_ion"] = tot_rep
        return out

    def sputtering(self) -> dict:
        n = max(self.n_ions, 1)
        s = self.data.scal
        per = {}
        total = 0.0
        for k in range(len(self.atoms)):
            c = s[K.N_FIXED_SCALARS + 2 * k]
            e = s[K.N_FIXED_SCALARS + 2 * k + 1]
            per[self.atom_label(k)] = {"yield": c / n, "mean_energy_eV": (e / c) if c else 0.0}
            total += c / n
        return {"total_yield": total, "per_atom": per}

    # ------------------------------------------------------------------ profiles
    def profiles(self) -> list:
        return list(self._profiles)

    @functools.cached_property
    def _profile_index(self) -> dict:
        return {p.name: p for p in self._profiles}

    @functools.cached_property
    def _profiles(self) -> tuple:  # worked out once: writers ask for each profile by name, a few per target atom
        A_CM = 1e-8
        bw = self.bin_width_A
        out = [
            self._profile(K.T_ION_STOP, "ions", "(atoms/cm3)/(atoms/cm2)", 1.0 / (bw * A_CM)),
            self._profile(K.T_IONIZ_ION, "ionization_by_ions", "eV/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_IONIZ_REC, "ionization_by_recoils", "eV/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_PHON_ION, "phonons_by_ions", "eV/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_PHON_REC, "phonons_by_recoils", "eV/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_E2REC_ION, "energy_to_recoils", "eV/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_VAC_ION, "vacancies_by_ions", "vacancies/(Angstrom ion)", 1.0 / bw),
            self._profile(K.T_VAC_REC, "vacancies_by_recoils", "vacancies/(Angstrom ion)", 1.0 / bw),
        ]
        for k in range(len(self.atoms)):
            lab = self.atom_label(k)
            row = K.N_FIXED_ROWS + K.ROWS_PER_ATOM * k
            out.append(self._profile(row + K.A_VAC, f"vacancies_{lab}", "vacancies/(Angstrom ion)", 1.0 / bw))
            out.append(self._profile(row + K.A_REPL, f"replacements_{lab}", "replacements/(Angstrom ion)", 1.0 / bw))
            out.append(self._profile(row + K.A_INT, f"recoils_at_rest_{lab}", "(atoms/cm3)/(atoms/cm2)", 1.0 / (bw * A_CM)))
            out.append(self._profile(row + K.A_EABS, f"energy_absorbed_{lab}", "eV/(Angstrom ion)", 1.0 / bw))
        for p in out:  # shared by every caller now, so nobody may change them in place
            p.values.setflags(write=False)
            p.error.setflags(write=False)
        return tuple(out)

    def profile(self, name) -> Profile:
        try:
            return self._profile_index[name]
        except KeyError:
            raise KeyError(name) from None

    # ------------------------------------------------------------------ summary
    def summary(self) -> dict:
        rs = self.range_stats
        return {
            "title": self.job.title,
            "ion": {"symbol": self.ion["symbol"], "Z": self.ion["Z"], "mass": self.ion["mass"],
                    "energy_keV": self.job.ion.energy_keV, "angle_deg": self.job.ion.angle_deg},
            "mode": self.job.simulation.mode,
            "ions": self.n_ions,
            "threads": self.threads,
            "elapsed_s": round(self.elapsed_s, 3),
            "ions_per_second": round(self.n_ions / self.elapsed_s, 1) if self.elapsed_s > 0 else None,
            "projected_range_A": rs["projected"]["mean"],
            "projected_range_sem_A": rs["projected"]["sem"],
            "straggling_A": rs["projected"]["std"],
            "skewness": rs["projected"]["skewness"],
            "kurtosis": rs["projected"]["kurtosis"],
            "lateral_projected_range_A": rs["lateral_projected_range"],
            "lateral_straggling_A": rs["lateral_straggling"],
            "radial_range_A": rs["radial"]["mean"],
            "radial_straggling_A": rs["radial"]["std"],
            "fractions": self.fractions,
            "damage": self.damage(),
            "sputtering": self.sputtering(),
            "energy_partition_percent": self.energy_partition(),
            "warnings": self.warnings(),
        }

    def warnings(self) -> list:
        w = []
        s = self.data.scal
        if s[K.S_STACK_OVERFLOW] > 0:
            w.append(f"{int(s[K.S_STACK_OVERFLOW])} recoils were not followed because the cascade stack was full; "
                     "increase simulation.max_recoils.")
        if s[K.S_SPUT_EVENTS_LOST] > 0:
            w.append("Some sputtered atoms were counted but not individually recorded (record buffer full).")
        if self.fractions["transmitted"] > 0.01 and self.job.simulation.mode != "ions-only":
            w.append(f"{self.fractions['transmitted']:.1%} of ions passed through the target; "
                     "make the target thicker if you want the full range distribution.")
        return w
