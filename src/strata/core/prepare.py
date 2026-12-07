"""Turn a Job into the flat numpy arrays consumed by the transport kernel."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..model import Job
from ..physics import scattering, stopping
from ..physics.constants import AVOGADRO_A3
from . import kernel as K

SUB_CODES = {"srim": K.SUB_GHOST, "bca": K.SUB_FULL, "displaced": K.SUB_NONE}

MODE_CODES = {
    "ions-only": K.MODE_IONS_ONLY,
    "quick": K.MODE_QUICK,
    "full": K.MODE_FULL,
    "monolayer": K.MODE_MONOLAYER,
}
FP_CODES = {"trim85": K.FP_TRIM85, "srim": K.FP_SRIM, "monolayer": K.FP_MONOLAYER, "poisson": K.FP_POISSON}
GRID_PER_DECADE = 50
E_GRID_MIN = 0.1  # eV


@dataclass
class Prepared:
    job: Job
    ion: dict
    atoms: list  # list of dicts (Z, symbol, mass, Ed, El, Es, fraction, layer)
    arrays: dict  # kernel arrays/scalars keyed by argument name
    n_rows: int
    n_scalars: int
    bin_width: float
    width: float


def prepare(job: Job) -> Prepared:
    sim = job.simulation
    ion = job.ion.resolved()
    Z1, M1 = ion["Z"], ion["mass"]
    E0 = job.ion.energy_keV * 1000.0

    # ---------------------------------------------------------- layers and atoms
    atoms = []
    layer_x1, layer_N, layer_start, layer_n = [], [], [], []
    x = 0.0
    for li, layer in enumerate(job.target):
        els = [e.resolved() for e in layer.elements]
        tot = sum(e["fraction"] for e in els)
        for e in els:
            e["fraction"] /= tot
            e["layer"] = li
        m_avg = sum(e["fraction"] * e["mass"] for e in els)
        N = layer.density * AVOGADRO_A3 / m_avg  # atoms / A^3
        layer_start.append(len(atoms))
        layer_n.append(len(els))
        atoms.extend(els)
        x += layer.thickness_A
        layer_x1.append(x)
        layer_N.append(N)
    n_layers = len(job.target)
    n_atoms = len(atoms)
    layer_x1 = np.array(layer_x1)
    layer_N = np.array(layer_N)
    layer_pmax0 = 1.0 / np.sqrt(np.pi * layer_N ** (2.0 / 3.0))
    layer_ls0 = layer_N ** (-1.0 / 3.0)

    atom_Z = np.array([a["Z"] for a in atoms], dtype=np.float64)
    atom_M = np.array([a["mass"] for a in atoms], dtype=np.float64)
    atom_Ed = np.array([a["Ed"] for a in atoms], dtype=np.float64)
    atom_El = np.array([a["El"] for a in atoms], dtype=np.float64)
    atom_Es = np.array([a["Es"] for a in atoms], dtype=np.float64)
    atom_cumfrac = np.zeros(n_atoms)
    for li in range(n_layers):
        s0, n = layer_start[li], layer_n[li]
        atom_cumfrac[s0:s0 + n] = np.cumsum([atoms[k]["fraction"] for k in range(s0, s0 + n)])
        atom_cumfrac[s0 + n - 1] = 1.0

    # ---------------------------------------------------------- species: 0 = ion, k+1 = atom k
    sp_Z = np.concatenate([[Z1], atom_Z]).astype(np.float64)
    sp_M = np.concatenate([[M1], atom_M]).astype(np.float64)
    n_sp = n_atoms + 1
    # How a moving atom flies and slows down depends only on what it is (Z, mass), so the flight-path and
    # stopping tables have one row per kind: a target of many layers of the same elements would otherwise
    # need (atoms x layers x energies) of them (1000 layers of Si: 2.5 GB and a minute to fill).
    kinds = {}
    sp_row = np.array([kinds.setdefault((float(sp_Z[i]), float(sp_M[i])), len(kinds)) for i in range(n_sp)],
                      dtype=np.int64)
    n_kinds = len(kinds)
    kind_Z = np.array([z for z, _ in kinds], dtype=np.float64)
    kind_M = np.array([m for _, m in kinds], dtype=np.float64)

    # pair constants for every (moving species, target atom), from the distinct (kind, kind of atom) pairs
    atom_kind = sp_row[1:]
    k_a, k_f, k_gamma, k_mr = (np.zeros((n_kinds, n_kinds)) for _ in range(4))
    for r1 in range(n_kinds):  # with the same scalar arithmetic as always, so results do not change
        for r2 in set(atom_kind.tolist()):
            z1, m1, z2, m2 = kind_Z[r1], kind_M[r1], kind_Z[r2], kind_M[r2]
            k_a[r1, r2] = scattering.screening_length(z1, z2)
            k_f[r1, r2] = scattering.reduced_energy_factor(z1, m1, z2, m2)
            k_gamma[r1, r2] = 4.0 * m1 * m2 / (m1 + m2) ** 2
            k_mr[r1, r2] = m1 / m2
    pick = np.ix_(sp_row, atom_kind)
    pair_a = np.ascontiguousarray(k_a[pick])
    pair_f = np.ascontiguousarray(k_f[pick])
    pair_gamma = np.ascontiguousarray(k_gamma[pick])
    pair_mr = np.ascontiguousarray(k_mr[pick])

    # each layer's composition: layers with the same one share the stopping computation
    layer_comp = []
    for li, layer in enumerate(job.target):
        s0, n = layer_start[li], layer_n[li]
        layer_comp.append((tuple(atoms[k]["Z"] for k in range(s0, s0 + n)),
                           tuple(atoms[k]["fraction"] for k in range(s0, s0 + n)),
                           float(layer_N[li]), float(layer.compound_correction)))

    fp_a = np.zeros((n_kinds, n_layers))
    fp_f = np.zeros((n_kinds, n_layers))
    fp_epsdg = np.zeros((n_kinds, n_layers))
    for r in range(n_kinds):
        for li in range(n_layers):
            s0, n = layer_start[li], layer_n[li]
            fr = np.array([atoms[k]["fraction"] for k in range(s0, s0 + n)])
            z2 = float(np.dot(fr, atom_Z[s0:s0 + n]))
            m2 = float(np.dot(fr, atom_M[s0:s0 + n]))
            a = scattering.screening_length(kind_Z[r], z2)
            f = a * m2 / (kind_Z[r] * z2 * 14.4 * (kind_M[r] + m2))
            mu = kind_M[r] / m2
            fp_a[r, li] = a
            fp_f[r, li] = f
            fp_epsdg[r, li] = sim.tmin_eV * f * (1.0 + mu) ** 2 / (4.0 * mu)

    # ---------------------------------------------------------- stopping and straggling tables
    e_hi = max(E0 * 1.05, 100.0)
    n_dec = math.log10(e_hi / E_GRID_MIN)
    nE = int(math.ceil(n_dec * GRID_PER_DECADE)) + 1
    lnE = np.linspace(math.log(E_GRID_MIN), math.log(e_hi), nE)
    Egrid = np.exp(lnE)
    se_tab = np.zeros((n_kinds, n_layers, nE))
    om_tab = np.zeros((n_kinds, n_layers, nE))
    done = {}
    for r in range(n_kinds):
        for li in range(n_layers):
            key = (r, layer_comp[li])
            if key in done:
                se_tab[r, li], om_tab[r, li] = se_tab[done[key]], om_tab[done[key]]
                continue
            done[key] = (r, li)
            z2s, frs, N_l, corr = layer_comp[li]
            se_tab[r, li] = stopping.stopping_power(int(kind_Z[r]), kind_M[r], list(z2s), list(frs), N_l, Egrid,
                                                    sim.stopping, corr)
            if sim.straggling != "none":
                om_tab[r, li] = np.sqrt(
                    stopping.straggling_omega2(int(kind_Z[r]), kind_M[r], list(z2s), list(frs), N_l, Egrid,
                                               sim.straggling, sim.stopping)
                )

    # ---------------------------------------------------------- settings
    width = float(layer_x1[-1])
    nbins = sim.depth_bins
    n_rows = K.N_FIXED_ROWS + K.ROWS_PER_ATOM * n_atoms
    n_scalars = K.N_FIXED_SCALARS + 2 * n_atoms
    # final energy of each moving species (0 = ion) and replacement energy of each atom
    sp_Ef = np.empty(n_sp)
    sp_Ef[0] = float(sim.ion_final_energy_eV)
    atom_Er = np.empty(n_atoms)
    for k in range(n_atoms):
        if sim.recoil_final_energy_eV is not None:
            ef = float(sim.recoil_final_energy_eV)
        else:
            ef = float(atom_Ed[k]) if sim.cascade_model == "lin2023" else 1.0
        sp_Ef[k + 1] = ef
        if sim.replacement_energy_eV is not None:
            atom_Er[k] = float(sim.replacement_energy_eV)
        else:
            atom_Er[k] = float(atom_Ed[k]) if sim.cascade_model == "lin2023" else ef
    if sim.nrt_ed == "average":
        # Ghoniem & Chou effective threshold, per layer composition of the first layer
        fr = np.array([a["fraction"] for a in atoms if a["layer"] == 0])
        ed = np.array([a["Ed"] for a in atoms if a["layer"] == 0])
        nrt_avg = 1.0 / float(np.sum(fr / ed))
    else:
        nrt_avg = 0.0

    arrays = dict(
        E0=E0,
        cos_a=math.cos(math.radians(job.ion.angle_deg)),
        sin_a=math.sin(math.radians(job.ion.angle_deg)),
        layer_x1=layer_x1,
        layer_N=layer_N,
        layer_pmax0=layer_pmax0,
        layer_ls0=layer_ls0,
        layer_atom_start=np.array(layer_start, dtype=np.int64),
        layer_atom_n=np.array(layer_n, dtype=np.int64),
        atom_Z=atom_Z,
        atom_M=atom_M,
        atom_Ed=atom_Ed,
        atom_El=atom_El,
        atom_Es=atom_Es,
        atom_cumfrac=atom_cumfrac,
        sp_Z=sp_Z,
        sp_row=sp_row,
        pair_a=pair_a,
        pair_f=pair_f,
        pair_gamma=pair_gamma,
        pair_mr=pair_mr,
        fp_a=fp_a,
        fp_f=fp_f,
        fp_epsdg=fp_epsdg,
        se_tab=se_tab,
        om_tab=om_tab,
        lnE0=float(lnE[0]),
        inv_dlnE=float(1.0 / (lnE[1] - lnE[0])),
        nE=int(nE),
        mode=MODE_CODES[sim.mode],
        fp_algo=FP_CODES[sim.flight_path],
        straggling={"none": 0, "srim": 2}.get(sim.straggling, 1),
        sp_Ef=sp_Ef,
        atom_Er=atom_Er,
        kd_const=float(sim.lss_kd_const),
        eps_const=float(sim.lss_eps_const),
        nrt_average_Ed=float(nrt_avg),
        rand_first=0 if sim.mode == "monolayer" else 1,
        sub_follow=SUB_CODES[sim.sputter_model],
        qc_tdam_rule=True,
        # fast particles (above 100 keV/u): at most 2% electronic loss per step
        de_frac_max=0.02,
        sp_Efast=100e3 * np.asarray(sp_M, dtype=np.float64),
        # sub-threshold atoms deeper than ~10 monolayers cannot reach the surface
        sub_depth=10.0 * float(np.max(layer_N ** (-1.0 / 3.0))),
        inv_bin=nbins / width,
        nbins=int(nbins),
    )
    return Prepared(job, ion, atoms, arrays, n_rows, n_scalars, width / nbins, width)
