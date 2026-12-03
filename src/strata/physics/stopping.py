"""Electronic and nuclear stopping, and electronic energy-loss straggling.

Electronic stopping uses SRIM tables (SRIM-2013 by default) for every ion/target
element pair, combined over compound targets with Bragg's rule. Below the lowest
tabulated energy (1 keV/u) the stopping is extrapolated as velocity-proportional
(S ~ E^0.5), which is what SRIM-2013's SR Module does.

Straggling follows Bohr's formula with the effective-charge scaling, the Chu
correction and, optionally, Yang's charge-exchange term (Q. Yang et al., NIM B 61
(1991) 149).
"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

import numpy as np

from .constants import E2, SE_XS_TO_EV_A2

STOPPING_MODELS = ("srim13", "srim96")


@lru_cache(maxsize=4)
def _load(model: str):
    if model not in STOPPING_MODELS:
        raise ValueError(f"Unknown stopping model '{model}'. Choose from {STOPPING_MODELS}.")
    with resources.files("strata.data").joinpath(f"stopping_{model}.npz").open("rb") as fh:
        d = np.load(fh)
        e_u = np.asarray(d["energy_keV_per_u"], dtype=np.float64)
        se = np.asarray(d["Se"], dtype=np.float64)
    return e_u, np.log(e_u), np.log(np.maximum(se, 1e-30))


def low_energy_exponent(Z1: int, Z2: int, model: str = "srim13") -> float:
    """Velocity power law for the electronic stopping below the table range (1 keV/u).

    SRIM-2013 is velocity-proportional (S ~ E^0.5) below 1 keV/u for every ion/target
    pair; this was checked against 224 SR Module tables. The older ZBL-85 exponents are
    kept for the ``srim96`` model.
    """
    if model == "srim13":
        return 0.5
    if Z1 == 1:
        return 0.25 if Z2 <= 6 else 0.45
    if Z1 == 2:
        return 0.5
    if Z2 == 6 or (Z2 in (14, 32) and Z1 <= 19):
        return 0.375
    return 0.5


def electronic_xs(Z1: int, M1: float, Z2: int, E_eV, model: str = "srim13") -> np.ndarray:
    """Electronic stopping cross-section of ion (Z1, M1) in element Z2 [1e-15 eV cm^2].

    ``E_eV`` is the ion kinetic energy in eV (scalar or array).
    """
    e_u, log_eu, log_se = _load(model)
    E = np.atleast_1d(np.asarray(E_eV, dtype=np.float64))
    e_keV_u = E / (1000.0 * M1)
    out = np.empty_like(E)
    ls = log_se[Z1, Z2]
    lo = e_keV_u < e_u[0]
    hi = ~lo
    # log-log interpolation inside the table (and log-log extrapolation above it)
    x = np.log(np.maximum(e_keV_u[hi], 1e-300))
    out[hi] = np.exp(np.interp(x, log_eu, ls, right=np.nan))
    over = hi & (e_keV_u > e_u[-1])
    if np.any(over):
        slope = (ls[-1] - ls[-2]) / (log_eu[-1] - log_eu[-2])
        out[over] = np.exp(ls[-1] + slope * (np.log(e_keV_u[over]) - log_eu[-1]))
    if np.any(lo):
        p = low_energy_exponent(Z1, Z2, model)
        out[lo] = np.exp(ls[0]) * (e_keV_u[lo] / e_u[0]) ** p
    return out if np.ndim(E_eV) else out[0]


def bragg_xs(Z1: int, M1: float, Z2s, fractions, E_eV, model: str = "srim13", correction: float = 1.0):
    """Bragg's-rule stopping cross-section per target atom [1e-15 eV cm^2]."""
    fr = np.asarray(fractions, dtype=np.float64)
    fr = fr / fr.sum()
    tot = 0.0
    for z2, x in zip(Z2s, fr):
        tot = tot + x * electronic_xs(Z1, M1, int(z2), E_eV, model)
    return correction * tot


def stopping_power(Z1, M1, Z2s, fractions, atomic_density_A3, E_eV, model="srim13", correction=1.0):
    """Electronic stopping power [eV/Angstrom] in a layer of given atomic density [at/A^3]."""
    return atomic_density_A3 * SE_XS_TO_EV_A2 * bragg_xs(Z1, M1, Z2s, fractions, E_eV, model, correction)


# ---------------------------------------------------------------------------
# Nuclear stopping (ZBL universal)
# ---------------------------------------------------------------------------
def zbl_reduced_energy(Z1, M1, Z2, M2, E_eV):
    E_keV = np.asarray(E_eV, dtype=np.float64) / 1000.0
    return 32.53 * M2 * E_keV / (Z1 * Z2 * (M1 + M2) * (Z1 ** 0.23 + Z2 ** 0.23))


def zbl_reduced_sn(eps):
    eps = np.asarray(eps, dtype=np.float64)
    low = np.log(1.0 + 1.1383 * eps) / (2.0 * (eps + 0.01321 * eps ** 0.21226 + 0.19593 * np.sqrt(eps)))
    with np.errstate(divide="ignore", invalid="ignore"):
        high = np.log(eps) / (2.0 * eps)
    return np.where(eps <= 30.0, low, high)


def nuclear_xs(Z1, M1, Z2, M2, E_eV):
    """ZBL universal nuclear stopping cross-section [1e-15 eV cm^2]."""
    eps = zbl_reduced_energy(Z1, M1, Z2, M2, E_eV)
    return 8.462 * Z1 * Z2 * M1 * zbl_reduced_sn(eps) / ((M1 + M2) * (Z1 ** 0.23 + Z2 ** 0.23))


# ---------------------------------------------------------------------------
# Straggling
# ---------------------------------------------------------------------------
# Chu correction coefficients per target Z2 (index 0..92), from Yang et al. (1991).
_CHU = np.array([
    [0.0, 0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 0.0],
    [-0.3291, -0.8312, 0.2460, -1.0220], [-0.5615, -0.5898, 0.5205, -0.7258],
    [-0.5280, -0.4981, 0.5519, -0.5865], [-0.5125, -0.4625, 0.5660, -0.5190],
    [-0.5127, -0.8595, 0.5626, -0.8721], [-0.5174, -1.1930, 0.5565, -1.1980],
    [-0.5179, -1.1850, 0.5560, -1.2070], [-0.5209, -0.9355, 0.5590, -1.0250],
    [-0.5255, -0.7766, 0.5720, -0.9412], [-0.5776, -0.6665, 0.6598, -0.8484],
    [-0.6013, -0.6045, 0.7321, -0.7671], [-0.5781, -0.5518, 0.7605, -0.6919],
    [-0.5587, -0.4981, 0.7835, -0.6195], [-0.5466, -0.4656, 0.7978, -0.5771],
    [-0.5406, -0.4690, 0.8031, -0.5718], [-0.5391, -0.5061, 0.8024, -0.5974],
    [-0.5380, -0.6483, 0.7962, -0.6970], [-0.5355, -0.7722, 0.7962, -0.7839],
    [-0.5329, -0.7720, 0.7988, -0.7846], [-0.5335, -0.7671, 0.7984, -0.7933],
    [-0.5324, -0.7612, 0.7998, -0.8031], [-0.5305, -0.7300, 0.8031, -0.7990],
    [-0.5307, -0.7178, 0.8049, -0.8216], [-0.5248, -0.6621, 0.8165, -0.7919],
    [-0.5180, -0.6502, 0.8266, -0.7986], [-0.5084, -0.6408, 0.8396, -0.8048],
    [-0.4967, -0.6331, 0.8549, -0.8093], [-0.4861, -0.6508, 0.8712, -0.8432],
    [-0.4700, -0.6186, 0.8961, -0.8132], [-0.4545, -0.5720, 0.9227, -0.7710],
    [-0.4404, -0.5226, 0.9481, -0.7254], [-0.4288, -0.4778, 0.9701, -0.6850],
    [-0.4199, -0.4425, 0.9874, -0.6539], [-0.4131, -0.4188, 0.9998, -0.6332],
    [-0.4089, -0.4057, 1.0070, -0.6218], [-0.4039, -0.3913, 1.0150, -0.6107],
    [-0.3987, -0.3698, 1.0240, -0.5938], [-0.3977, -0.3608, 1.0260, -0.5852],
    [-0.3972, -0.3600, 1.0260, -0.5842], [-0.3985, -0.3803, 1.0200, -0.6013],
    [-0.3985, -0.3979, 1.0150, -0.6168], [-0.3968, -0.3990, 1.0160, -0.6195],
    [-0.3971, -0.4432, 1.0050, -0.6591], [-0.3944, -0.4665, 1.0010, -0.6825],
    [-0.3924, -0.5109, 0.9921, -0.7235], [-0.3882, -0.5158, 0.9947, -0.7343],
    [-0.3838, -0.5125, 0.9999, -0.7370], [-0.3786, -0.4976, 1.0090, -0.7310],
    [-0.3741, -0.4738, 1.0200, -0.7155], [-0.3969, -0.4496, 1.0320, -0.6982],
    [-0.3663, -0.4297, 1.0430, -0.6828], [-0.3630, -0.4120, 1.0530, -0.6689],
    [-0.3597, -0.3964, 1.0620, -0.6564], [-0.3555, -0.3809, 1.0720, -0.6454],
    [-0.3525, -0.3607, 1.0820, -0.6289], [-0.3505, -0.3465, 1.0900, -0.6171],
    [-0.3397, -0.3570, 1.1020, -0.6384], [-0.3314, -0.3552, 1.1130, -0.6441],
    [-0.3235, -0.3531, 1.1230, -0.6498], [-0.3150, -0.3483, 1.1360, -0.6539],
    [-0.3060, -0.3441, 1.1490, -0.6593], [-0.2968, -0.3396, 1.1630, -0.6649],
    [-0.2935, -0.3225, 1.1760, -0.6527], [-0.2797, -0.3262, 1.1940, -0.6722],
    [-0.2704, -0.3202, 1.2100, -0.6770], [-0.2815, -0.3227, 1.2480, -0.6775],
    [-0.2880, -0.3245, 1.2810, -0.6801], [-0.3034, -0.3263, 1.3270, -0.6778],
    [-0.2936, -0.3215, 1.3430, -0.6835], [-0.3282, -0.3200, 1.3980, -0.6650],
    [-0.3260, -0.3070, 1.4090, -0.6552], [-0.3511, -0.3074, 1.4470, -0.6442],
    [-0.3501, -0.3064, 1.4500, -0.6442], [-0.3490, -0.3027, 1.4550, -0.6418],
    [-0.3487, -0.3048, 1.4570, -0.6447], [-0.3478, -0.3074, 1.4600, -0.6483],
    [-0.3501, -0.3283, 1.4540, -0.6669], [-0.3494, -0.3373, 1.4550, -0.6765],
    [-0.3485, -0.3373, 1.4560, -0.6774], [-0.3462, -0.3300, 1.4630, -0.6728],
    [-0.3462, -0.3225, 1.4690, -0.6662], [-0.3453, -0.3094, 1.4790, -0.6553],
    [-0.3844, -0.3134, 1.5240, -0.6412], [-0.3848, -0.3018, 1.5310, -0.6303],
    [-0.3862, -0.2955, 1.5360, -0.6237], [-0.4262, -0.2991, 1.5860, -0.6115],
    [-0.4278, -0.2910, 1.5900, -0.6029], [-0.4303, -0.2817, 1.5940, -0.5927],
    [-0.4315, -0.2719, 1.6010, -0.5829], [-0.4359, -0.2914, 1.6050, -0.6010],
    [-0.4365, -0.2982, 1.6080, -0.6080],
])

STRAGGLING_MODELS = ("srim", "none", "bohr", "chu", "yang")


def straggling_omega2(Z1, M1, Z2s, fractions, atomic_density_A3, E_eV, model="srim", stopping_model="srim13"):
    """Energy-loss straggling variance per unit path length [eV^2/Angstrom].

    Models: ``srim`` (Bohr x effective-charge fraction; the transport kernel samples it
    as a Gaussian clipped to [0, 2 x mean], which reproduces SRIM-2013), ``bohr``,
    ``chu`` (Chu correction) and ``yang`` (Chu + charge-exchange term).
    """
    E = np.atleast_1d(np.asarray(E_eV, dtype=np.float64))
    if model == "none":
        return np.zeros_like(E)
    fr = np.asarray(fractions, dtype=np.float64)
    fr = fr / fr.sum()
    total = np.zeros_like(E)
    e_mev_u = E / M1 * 1e-6
    for z2, x in zip(Z2s, fr):
        z2 = int(z2)
        n = atomic_density_A3 * x
        bohr = 4.0 * np.pi * Z1 * Z1 * z2 * E2 * E2 * n
        if model == "bohr":
            total += bohr
            continue
        s_ion = electronic_xs(Z1, M1, z2, E, stopping_model)
        s_h = electronic_xs(1, 1.008, z2, E / M1 * 1.008, stopping_model)
        charge2 = np.clip(s_ion / (s_h * Z1 * Z1), 0.0, 1.0)
        if model == "srim":
            # Bohr straggling scaled by the effective charge fraction (sampled with SRIM-like clipping)
            total += bohr * charge2
            continue
        chu = np.ones_like(E)
        if z2 > 1:
            c = _CHU[min(z2, len(_CHU) - 1)]
            chu = 1.0 / (1.0 + c[0] * e_mev_u ** c[1] + c[2] * e_mev_u ** c[3])
        term = charge2 * chu
        if model == "yang":
            if Z1 == 1:
                b1, b2, b3, b4 = 0.1955, 0.6941, 2.522, 1.040
                gam = b3 * (1.0 - np.exp(-b4 * e_mev_u))
                yang = b1 * gam / ((e_mev_u - b2) ** 2 + gam * gam)
            else:
                c1, c2, c3, c4 = 1.273e-2, 3.458e-2, 0.3931, 3.812
                eps = e_mev_u * Z1 ** -1.5 * z2 ** -0.5
                gam = c3 * (1.0 - np.exp(-c4 * eps))
                yang = (Z1 ** (4.0 / 3.0) / z2 ** (1.0 / 3.0)) * c1 * gam / ((eps - c2) ** 2 + gam * gam)
            term = term + yang
        total += bohr * np.maximum(term, 0.0)
    return total if np.ndim(E_eV) else total[0]


def csda_path_A(Z1: int, M1: float, E_keV: float, Z2s, M2s, fractions, density_g_cm3: float, model: str = "srim13") -> float:
    """Path length [Angstrom] an ion travels while slowing down from E_keV (continuous slowing down).

    Uses electronic plus ZBL nuclear stopping; the projected range is shorter, so twice
    this value is a safe target thickness.
    """
    fr = np.asarray(fractions, dtype=np.float64)
    fr = fr / fr.sum()
    m_avg = float(np.dot(fr, np.asarray(M2s, dtype=np.float64)))
    N = density_g_cm3 * 0.60221408 / m_avg  # atoms/A^3
    Eg = np.geomspace(10.0, max(E_keV * 1000.0, 20.0), 300)
    se = stopping_power(Z1, M1, list(Z2s), fr, N, Eg, model)
    sn = sum(f * nuclear_xs(Z1, M1, z, m, Eg) * SE_XS_TO_EV_A2 * N for f, z, m in zip(fr, Z2s, M2s))
    return float(np.trapezoid(1.0 / (se + sn), Eg))
