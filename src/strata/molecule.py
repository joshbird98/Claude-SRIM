"""Molecular ions: a molecule breaks up at the surface and its atoms travel on independently.

A molecule (``N2``, ``13CO2``, ``BF2``, ``C2N2``...) arriving with energy E splits into its
atoms at the surface, each moving at the molecule's velocity, so atom i gets
E * m_i / M. STRATA then follows every atom with the usual binary-collision physics. The
atoms of one molecule start from the same point and their paths are independent, so atom j
of fragment species k in molecule m is ion ``m * count_k + j`` of that species' run. That
pairing gives the distance between "sibling" atoms from the same molecule, which matters
for making coupled defects (e.g. pairs of NV centres from N2).

Not included: the molecule's correlated (vicinage) stopping before and just after it breaks
up, small at keV energies, and the denser, overlapping cascades of the fragments (the
damage is the sum of independent cascades, as in any binary-collision code).

Formula syntax: element symbols with their usual capitals, a count after a symbol and a mass
number before it: ``N2``, ``15N2``, ``13CO2``, ``CN2``, ``BF2``, ``28Si2``, ``C60``. A
single atom stays an atom (``B``, ``13C``, ``Si28``, ``Si-28``), and so does a symbol with a
mass number written after it when that isotope exists (``B11``, ``C13``); ``H2`` and ``H3``
are hydrogen molecules (write ``D``, ``2H`` or ``H-2`` for deuterium).
"""

from __future__ import annotations

import functools
import math
import re
import threading
from dataclasses import dataclass

import numpy as np

from . import elements as E

_NEIGHBOURS_LOCK = threading.Lock()  # see MolecularResults.neighbours
MAX_SIBLING_PAIRS = 2_000_000
_TOKEN = re.compile(r"(\d+)?([A-Z][a-z]?)(\d*)")


@dataclass(frozen=True)
class Fragment:
    species: str  # as the ion of its own run: '13C', 'O', '15N'
    symbol: str
    Z: int
    mass: float  # u
    count: int  # atoms of this species per molecule
    energy_keV: float = 0.0  # each


def _tokens(text: str):
    t = str(text).strip()
    if not t or "-" in t or " " in t:
        return None
    raw, pos = [], 0
    while pos < len(t):
        m = _TOKEN.match(t, pos)
        if not m or m.end() == pos:
            return None
        raw.append(list(m.groups()))
        pos = m.end()
    # A number between two symbols could count the first or be the second's mass number: 52Cr16O is
    # 52Cr + 16O, not 16 atoms of 52Cr. It is read as a mass number when it has two or more digits and
    # the next element has a stable isotope of that mass (16O, 14N, 13C); otherwise it is a count, as in
    # C2H4 and B10H14 (no element is written with ten or more atoms of one element before such an isotope).
    for i in range(len(raw) - 1):
        n, nxt = raw[i][2], raw[i + 1]
        if len(n) >= 2 and not nxt[0] and _is_isotope(nxt[1], int(n)):
            raw[i][2], nxt[0] = "", n
    return [(int(a) if a else None, sym, int(n) if n else 1) for a, sym, n in raw]


def _is_isotope(symbol: str, A: int) -> bool:
    if symbol in E.HYDROGEN_ALIASES:
        return False
    try:
        E.get(symbol).isotope_mass(A)
        return True
    except KeyError:
        return False


def parse_molecule(text: str):
    """The fragments (without energies) if ``text`` names a molecule of two or more atoms, else None.

    Raises KeyError for an unknown element or isotope in something that is clearly a formula.
    """
    toks = [(E.HYDROGEN_ALIASES[sym], "H", n) if a is None and sym in E.HYDROGEN_ALIASES else (a, sym, n)
            for a, sym, n in (_tokens(text) or [])]  # D2, CD4: deuterium and tritium by their own letters
    if not toks or sum(n for _, _, n in toks) < 2:
        return None
    if len(toks) == 1:
        a, sym, n = toks[0]
        if a is None and not (sym == "H" and n in (2, 3)):
            try:  # 'B11', 'Si28': a mass number after the symbol, if that isotope exists
                E.get(sym).isotope_mass(n)
                return None
            except KeyError:
                pass
    merged = {}
    for a, sym, n in toks:
        el = E.get(sym)
        species = f"{a}{el.symbol}" if a else el.symbol
        mass = el.isotope_mass(a) if a else el.mai_mass
        if species in merged:
            merged[species][3] += n
        else:
            merged[species] = [el.symbol, el.Z, mass, n]
    return [Fragment(sp, sym, Z, m, n) for sp, (sym, Z, m, n) in merged.items()]


def is_molecule(text: str) -> bool:
    try:
        return parse_molecule(text) is not None
    except KeyError:
        return False


def fragments(species: str, energy_keV: float) -> list:
    """Fragments with each atom's share of the energy (E * m_i / M)."""
    parts = parse_molecule(species)
    if parts is None:
        raise ValueError(f"'{species}' is not a molecule")
    M = sum(f.mass * f.count for f in parts)
    return [Fragment(f.species, f.symbol, f.Z, f.mass, f.count, energy_keV * f.mass / M) for f in parts]


def molecular_mass(species: str) -> float:
    return sum(f.mass * f.count for f in parse_molecule(species))


def describe(species: str, energy_keV: float = None) -> str:
    """'13C + 2 O (44.0 u): 13C 8.86 keV, O 10.6 keV each'."""
    fr = fragments(species, energy_keV or 0.0)
    head = " + ".join(f"{f.count} {f.species}" if f.count > 1 else f.species for f in fr)
    head += f" ({sum(f.mass * f.count for f in fr):.4g} u)"
    if energy_keV:
        head += ": " + ", ".join(f"{f.species} {f.energy_keV:.4g} keV" + (" each" if f.count > 1 else "") for f in fr)
    return head


# ----------------------------------------------------------------------------- running
def fragment_job(job, frag: Fragment, k: int):
    """The atomic job for one fragment species: same target (already sized), its share of the energy."""
    from .model import Job

    d = job.model_dump(mode="json", exclude_none=True)
    d["ion"] = {"species": frag.species, "energy_keV": frag.energy_keV, "angle_deg": job.ion.angle_deg,
                "mass": frag.mass}
    d["simulation"]["ions"] = job.simulation.ions * frag.count
    # an independent, reproducible random stream for each fragment
    d["simulation"]["seed"] = (job.simulation.seed * 1_000_003 + 7_919 * (k + 1)) % 2_147_483_647
    d["title"] = f"{frag.species} from {job.ion.species} ({frag.energy_keV:.4g} keV each)"
    return Job.model_validate(d)


def run_molecular(job, progress=None, stop_event=None, live=None):
    """Run every fragment species of a molecular job; returns a MolecularResults."""
    from .core.prepare import prepare
    from .core.runner import run_prepared
    from .results import Results

    frags = fragments(job.ion.species, job.ion.energy_keV)
    jobs = [fragment_job(job, f, k) for k, f in enumerate(frags)]
    total = sum(j.simulation.ions for j in jobs)
    done_before = 0
    parts = []
    for k, (f, fj) in enumerate(zip(frags, jobs)):
        if stop_event is not None and stop_event.is_set():
            break
        if live is not None:
            live.reset(fragment=(k, len(frags), f.species))

        def prog(done, tot, elapsed, _off=done_before):
            if progress:
                progress(_off + done, total, elapsed)

        data = run_prepared(prepare(fj), progress=prog, stop_event=stop_event, live=live)
        parts.append(Results(data))
        done_before += fj.simulation.ions
    return MolecularResults(job, frags[:len(parts)], parts)


# ----------------------------------------------------------------------------- results
def _combine(profs, counts, name, unit):
    from .results import Profile

    v = sum(c * p.values for p, c in zip(profs, counts))
    e = np.sqrt(sum((c * p.error) ** 2 for p, c in zip(profs, counts)))
    return Profile(name, unit, v, e)


class MolecularResults:
    """Results of a molecular ion: each fragment's own Results plus the molecule as a whole.

    Per-molecule quantities (damage, energy, profiles) add up the fragments, each counted as
    many times as it occurs in the molecule. ``n_ions`` is the number of molecules.
    """

    is_molecular = True

    def __init__(self, job, frags, parts):
        if not parts:
            raise ValueError("no fragment finished")
        self.job = job
        self.fragments = list(frags)
        self.parts = list(parts)
        self.counts = [f.count for f in self.fragments]
        p0 = parts[0]
        self.prep = p0.prep
        self.atoms = p0.atoms
        self.width_A = p0.width_A
        self.bin_width_A = p0.bin_width_A
        self.depth_A = p0.depth_A
        self.depth_edges_A = p0.depth_edges_A
        self.threads = p0.threads
        self.elapsed_s = sum(r.elapsed_s for r in parts)
        planned = fragments(job.ion.species, job.ion.energy_keV)
        self.complete = (len(parts) == len(planned)
                         and all(r.n_ions >= job.simulation.ions * f.count for f, r in zip(self.fragments, parts)))
        self.missing = [f.species for f in planned[len(parts):]]
        n_each = min(r.n_ions // f.count for f, r in zip(self.fragments, parts))
        self.n_molecules = 0 if self.missing else n_each  # molecules with every atom simulated
        self.n_ions = n_each
        self.ion = {"symbol": job.ion.species, "Z": None, "mass": molecular_mass(job.ion.species), "molecule": True}
        self.E0_eV = job.ion.energy_keV * 1000.0
        # every atom, for position plots
        self.final_xyz = np.vstack([r.final_xyz for r in parts])
        self.stopped_mask = np.concatenate([r.stopped_mask for r in parts])
        self.back_mask = np.concatenate([r.back_mask for r in parts])
        self.trans_mask = np.concatenate([r.trans_mask for r in parts])
        self.fragment_of = np.concatenate([np.full(len(r.final_xyz), k) for k, r in enumerate(parts)])
        self.data = None  # there is no single RunData; see .parts

    @property
    def primary(self):
        """The first species of the formula (B in BF2, 13C in 13CO2), used where one value is needed."""
        return self.parts[0]

    def atom_label(self, k):
        return self.primary.atom_label(k)

    def fragment_label(self, k) -> str:
        f = self.fragments[k]
        return f"{f.species} (×{f.count})" if f.count > 1 else f.species

    # ------------------------------------------------------------------ statistics
    @property
    def range_stats(self) -> dict:
        return self.primary.range_stats

    def fragment_stats(self) -> list:
        out = []
        for f, r in zip(self.fragments, self.parts):
            rs = r.range_stats
            out.append({"species": f.species, "count": f.count, "mass": f.mass, "energy_keV": f.energy_keV,
                        "atoms_simulated": r.n_ions,
                        "projected_range_A": rs["projected"]["mean"], "projected_range_sem_A": rs["projected"]["sem"],
                        "straggling_A": rs["projected"]["std"], "skewness": rs["projected"]["skewness"],
                        "kurtosis": rs["projected"]["kurtosis"],
                        "lateral_projected_range_A": rs["lateral_projected_range"],
                        "lateral_straggling_A": rs["lateral_straggling"], "radial_range_A": rs["radial"]["mean"],
                        "fractions": r.fractions,
                        "vacancies_per_atom": r.damage()["vacancies_per_ion"] if self.job.simulation.mode != "ions-only"
                        else 0.0})
        return out

    @property
    def fractions(self) -> dict:
        """Of all the atoms of the molecules."""
        tot = sum(self.counts)
        out = {}
        for key in ("stopped", "backscattered", "transmitted"):
            out[key] = sum(c * r.fractions[key] for c, r in zip(self.counts, self.parts)) / tot
        return out

    def energy_partition(self) -> dict:
        """As % of the molecule's energy."""
        out = {}
        for f, r in zip(self.fragments, self.parts):
            w = f.count * f.energy_keV / self.job.ion.energy_keV
            for k, v in r.energy_partition().items():
                out[k] = out.get(k, 0.0) + w * v
        return out

    def damage(self) -> dict:
        """Per molecule."""
        out = {"per_atom": {}}
        for c, r in zip(self.counts, self.parts):
            d = r.damage()
            for k, v in d.items():
                if k == "per_atom":
                    for lab, dd in v.items():
                        acc = out["per_atom"].setdefault(lab, {kk: 0.0 for kk in dd})
                        for kk, vv in dd.items():
                            acc[kk] += c * vv
                else:
                    out[k] = out.get(k, 0.0) + c * v
        return out

    def sputtering(self) -> dict:
        """Per molecule."""
        total, per = 0.0, {}
        for c, r in zip(self.counts, self.parts):
            s = r.sputtering()
            total += c * s["total_yield"]
            for lab, d in s["per_atom"].items():
                acc = per.setdefault(lab, {"yield": 0.0, "_e": 0.0})
                acc["yield"] += c * d["yield"]
                acc["_e"] += c * d["yield"] * d["mean_energy_eV"]
        for d in per.values():
            e = d.pop("_e")
            d["mean_energy_eV"] = e / d["yield"] if d["yield"] else 0.0
        return {"total_yield": total, "per_atom": per}

    # ------------------------------------------------------------------ profiles
    def profiles(self) -> list:
        """Per molecule: every profile summed over the fragments, then the implanted atoms of each species."""
        return list(self._profiles)

    @functools.cached_property
    def _profile_index(self) -> dict:
        return {p.name: p for p in self._profiles}

    @functools.cached_property
    def _profiles(self) -> tuple:
        each = [r.profiles() for r in self.parts]
        out = []
        for i, p in enumerate(each[0]):
            unit = p.unit.replace("ion)", "molecule)")
            if p.name == "ions":
                unit = "(atoms/cm3)/(molecules/cm2)"
            elif "recoils_at_rest" in p.name:
                unit = "(atoms/cm3)/(molecules/cm2)"
            out.append(_combine([e[i] for e in each], self.counts, p.name, unit))
        for k, (f, r) in enumerate(zip(self.fragments, self.parts)):
            p = r.profile("ions")
            out.append(_combine([p], [f.count], f"ions_{f.species}", "(atoms/cm3)/(molecules/cm2)"))
        for p in out:
            p.values.setflags(write=False)
            p.error.setflags(write=False)
        return tuple(out)

    def profile(self, name):
        try:
            return self._profile_index[name]
        except KeyError:
            raise KeyError(name) from None

    # ------------------------------------------------------------------ siblings
    def _slots(self, n):
        """(species, final xyz, stopped) for every atom position of the molecule, first n molecules."""
        slots = []
        for f, r in zip(self.fragments, self.parts):
            for j in range(f.count):
                idx = np.arange(n) * f.count + j
                slots.append((f.species, r.final_xyz[idx], r.stopped_mask[idx]))
        return slots

    def sibling_distances(self) -> dict:
        """{'13C–O': {'r': distances [A], 'dx': depth differences, 'lat': lateral distances}} for atoms of one molecule
        that both stopped in the target.

        A molecule of S atoms has S(S-1)/2 pairs; for big molecules (C60: 1770 pairs) only as many molecules
        are used as give about two million pairs, plenty for the statistics and the histogram. Worked out
        once: the summary, the report and the window all ask."""
        cached = self.__dict__.get("_sibling_cache")
        if cached is None:
            cached = self.__dict__["_sibling_cache"] = self._sibling_distances()
        return cached

    def _sibling_distances(self) -> dict:
        n = self.n_molecules
        out = {}
        if n == 0:
            return out
        species = [f.species for f in self.fragments for _ in range(f.count)]
        S = len(species)
        ia, ib = np.triu_indices(S, 1)  # every pair of atom positions, in the order (0,1), (0,2) ... (1,2) ...
        n = min(n, max(1, MAX_SIBLING_PAIRS // max(len(ia), 1)))
        slots = self._slots(n)
        X = np.stack([x for _, x, _ in slots], axis=1)  # (molecules, S, 3)
        ok = np.stack([o for _, _, o in slots], axis=1)  # (molecules, S)
        order = {f.species: k for k, f in enumerate(self.fragments)}
        keys = {}
        for p, (a, b) in enumerate(zip(ia.tolist(), ib.tolist())):
            la, lb = species[a], species[b]
            if order[lb] < order[la]:
                la, lb = lb, la
            keys.setdefault(f"{la}–{lb}", []).append(p)
        for key, cols in keys.items():
            cols = np.array(cols)
            both = (ok[:, ia[cols]] & ok[:, ib[cols]]).T  # (pairs, molecules): pair by pair, as before
            d = (X[:, ia[cols]] - X[:, ib[cols]]).transpose(1, 0, 2)[both]
            out[key] = {"r": np.sqrt((d * d).sum(axis=1)), "dx": np.abs(d[:, 0]),
                        "lat": np.sqrt(d[:, 1] ** 2 + d[:, 2] ** 2)}
        return out

    def sibling_stats(self, within_nm=(2, 5, 10, 20)) -> dict:
        out = {}
        for key, v in self.sibling_distances().items():
            r = v["r"] / 10.0
            if r.size == 0:
                continue
            out[key] = {
                "pairs": int(r.size), "mean_nm": float(r.mean()), "median_nm": float(np.median(r)),
                "p10_nm": float(np.percentile(r, 10)), "p90_nm": float(np.percentile(r, 90)),
                "mean_depth_difference_nm": float(v["dx"].mean() / 10), "mean_lateral_nm": float(v["lat"].mean() / 10),
                "fraction_within_nm": {str(w): float((r <= w).mean()) for w in within_nm},
            }
        return out

    def sibling_histogram(self, bins=60) -> dict:
        """Distribution of sibling distances: fraction of pairs per nm, for plotting."""
        dist = {k: v["r"] / 10.0 for k, v in self.sibling_distances().items() if v["r"].size}
        if not dist:
            return {}
        # out to where the curve has come down to zero (the rare farthest pairs would only squash it)
        top = 1.05 * max(float(np.percentile(r, 99.9)) for r in dist.values()) or 1.0
        edges = np.linspace(0.0, top, bins + 1)
        centres = 0.5 * (edges[1:] + edges[:-1])
        out = {"r_nm": centres}
        for k, r in dist.items():
            h, _ = np.histogram(r, edges)
            out[k] = h / (r.size * (edges[1] - edges[0]))
        return out

    # ------------------------------------------------------------------ summary
    def warnings(self) -> list:
        w = []
        for f, r in zip(self.fragments, self.parts):
            w += [f"{f.species}: {x}" for x in r.warnings()]
        if self.missing:
            w.append(f"The run was stopped before {', '.join(self.missing)} was simulated; the molecule is incomplete.")
        elif not self.complete:
            w.append(f"The run was stopped early: {self.n_molecules:,} complete molecules.")
        return w

    def summary(self) -> dict:
        p = self.fragment_stats()[0]
        return {
            "title": self.job.title,
            "molecule": {"formula": self.job.ion.species, "mass": self.ion["mass"],
                         "energy_keV": self.job.ion.energy_keV, "angle_deg": self.job.ion.angle_deg,
                         "fragments": [{"species": f.species, "count": f.count, "mass": f.mass,
                                        "energy_keV": f.energy_keV} for f in self.fragments]},
            "ion": {"symbol": self.ion["symbol"], "Z": None, "mass": self.ion["mass"],
                    "energy_keV": self.job.ion.energy_keV, "angle_deg": self.job.ion.angle_deg},
            "mode": self.job.simulation.mode,
            "molecules": self.n_molecules,
            "ions": self.n_ions,
            "threads": self.threads,
            "elapsed_s": round(self.elapsed_s, 3),
            "ions_per_second": round(self.n_ions / self.elapsed_s, 1) if self.elapsed_s > 0 else None,
            "fragments": self.fragment_stats(),
            # the first species of the formula, for tools that expect one ion
            "primary_species": p["species"],
            "projected_range_A": p["projected_range_A"],
            "projected_range_sem_A": p["projected_range_sem_A"],
            "straggling_A": p["straggling_A"],
            "skewness": p["skewness"],
            "kurtosis": p["kurtosis"],
            "lateral_projected_range_A": p["lateral_projected_range_A"],
            "lateral_straggling_A": p["lateral_straggling_A"],
            "radial_range_A": p["radial_range_A"],
            "radial_straggling_A": self.primary.range_stats["radial"]["std"],
            "fractions": self.fractions,
            "damage": self.damage(),
            "sputtering": self.sputtering(),
            "energy_partition_percent": self.energy_partition(),
            "sibling_pairs": self.sibling_stats(),
            "warnings": self.warnings(),
        }

    def neighbours(self, fluence_cm2, species=None, radii_nm=(5, 10, 20), max_molecules=20000, seed=0) -> dict:
        """How close each atom of ``species`` is to the nearest other atom of the same species at a fluence.

        Molecules land at random points (fluence in molecules/cm2, periodic area); the result is
        compared with the same dose of atoms arriving one by one (each at its own random point),
        which is what an atomic implant gives. Distances beyond the largest radius are not resolved.

        Worked out once per fluence and kept: the window, the saved summary and the report all ask,
        often at the same moment from different threads.
        """
        species = species or self.fragments[0].species
        key = (float(fluence_cm2), species, tuple(radii_nm), int(max_molecules), seed)
        with _NEIGHBOURS_LOCK:  # a second caller waits for the first, then reads its answer
            cache = self.__dict__.setdefault("_neighbours_cache", {})
            if key not in cache:
                cache[key] = self._neighbours(fluence_cm2, species, radii_nm, max_molecules, seed)
            return {k: dict(v) if isinstance(v, dict) else v for k, v in cache[key].items()}

    def precompute(self, fluence_cm2=None):
        """Work out now, in the calling thread, what showing and saving these results will ask for at
        this fluence (the nearest neighbours), so that the window does not have to."""
        multi = [f for f in self.fragments if f.count > 1]
        if fluence_cm2 and self.n_molecules and multi:
            self.neighbours(fluence_cm2, species=multi[0].species)

    def _neighbours(self, fluence_cm2, species, radii_nm, max_molecules, seed) -> dict:
        k = next(i for i, f in enumerate(self.fragments) if f.species == species)
        f, r = self.fragments[k], self.parts[k]
        n = min(self.n_molecules or self.n_ions, max_molecules)
        idx = np.arange(n)[:, None] * f.count + np.arange(f.count)[None, :]
        xyz = r.final_xyz[idx]  # (n, count, 3)
        ok = r.stopped_mask[idx]
        rmax = 10.0 * max(radii_nm)
        side = math.sqrt(n / (fluence_cm2 * 1e-16))  # Angstrom
        rng = np.random.default_rng(seed)

        def nearest(separately):
            if separately:
                shift = rng.uniform(0, side, size=(n, f.count, 2))
            else:
                shift = np.repeat(rng.uniform(0, side, size=(n, 1, 2)), f.count, axis=1)
            group = np.repeat(np.arange(n), f.count).reshape(n, f.count)
            m = ok.ravel()
            pos = xyz.reshape(-1, 3)[m]
            sh = shift.reshape(-1, 2)[m]
            y = np.mod(pos[:, 1] + sh[:, 0], side)
            z = np.mod(pos[:, 2] + sh[:, 1], side)
            d, sib = _nearest(pos[:, 0].copy(), y, z, side, rmax, group.ravel()[m].astype(np.int64))
            return d / 10.0, sib

        d_mol, sib = nearest(False)
        d_sep, _ = nearest(True)
        return {
            "species": species, "fluence_cm2": fluence_cm2, "atoms": int(d_mol.size),
            "within_nm": {str(w): float((d_mol <= w).mean()) for w in radii_nm},
            "nearest_is_sibling": {str(w): float(((d_mol <= w) & sib).mean()) for w in radii_nm},
            "within_nm_as_single_atoms": {str(w): float((d_sep <= w).mean()) for w in radii_nm},
        }

    def peak_concentrations(self, fluence_cm2) -> dict:
        """{species: (peak atoms/cm3, depth A)} at a molecule fluence."""
        out = {}
        for f, r in zip(self.fragments, self.parts):
            c = r.profile("ions").values * f.count * fluence_cm2
            i = int(np.argmax(c))
            out[f.species] = (float(c[i]), float(self.depth_A[i]))
        return out


def _nearest(x, y, z, side, rmax, group):
    """Nearest-neighbour distances: compiled in strata.neighbours, which loads numba only when it is needed."""
    from .neighbours import nearest

    return nearest(x, y, z, side, rmax, group)


def nearest_sibling_summary(res) -> str:
    """One line for reports: e.g. '13C–O: half of the pairs within 5.1 nm, 78 % within 10 nm'."""
    st = res.sibling_stats()
    if not st:
        return ""
    k, v = next(iter(st.items()))
    return f"{k}: half of the pairs within {v['median_nm']:.3g} nm, {100 * v['fraction_within_nm']['10']:.0f} % within 10 nm"

