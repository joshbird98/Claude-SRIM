"""Screened-Coulomb scattering with the ZBL universal potential.

The centre-of-mass scattering angle is obtained with Biersack & Haggmark's
"magic formula" (NIM 174 (1980) 257) using the coefficients fitted to the ZBL
universal potential (Ziegler, Biersack & Littmark 1985). The distance of closest
approach is found by Newton iteration on the universal potential.
"""

import math

import numpy as np
from numba import njit

from .constants import BOHR

# universal screening function phi(x) = sum c_i exp(-d_i x)
_C1, _C2, _C3, _C4 = 0.18175, 0.50986, 0.28022, 0.028171
_D1, _D2, _D3, _D4 = 3.1998, 0.94229, 0.4029, 0.20162
# magic formula coefficients for the universal potential
_MC1, _MC2, _MC3, _MC4, _MC5 = 0.99229, 0.011615, 0.0071222, 9.3066, 14.813

TRIM_A_PREFACTOR = 0.8853 * 0.5292  # TRIM's universal screening-length prefactor [Angstrom]


def screening_length(Z1, Z2):
    """ZBL universal screening length [Angstrom] (TRIM's constants)."""
    return TRIM_A_PREFACTOR / (Z1 ** 0.23 + Z2 ** 0.23)


def reduced_energy_factor(Z1, M1, Z2, M2):
    """f such that the reduced energy is eps = f * E[eV] (TRIM uses e^2 = 14.4 eV A)."""
    a = screening_length(Z1, Z2)
    return a * M2 / (Z1 * Z2 * 14.4 * (M1 + M2))


@njit(cache=True)
def magic_scatter(eps, b):
    """Return (sin^2(theta/2), cos(theta), sin(theta)) of the CM scattering angle.

    eps: reduced energy, b: reduced impact parameter (p / a).
    """
    if eps > 10.0:
        # high-energy limit: Rutherford-like expression used by TRIM
        s2 = 1.0 / (1.0 + (1.0 + b * (1.0 + b)) * (2.0 * eps * b) ** 2)
        c2 = 1.0 - s2
        ct = 2.0 * c2 - 1.0
        st = math.sqrt(max(0.0, 1.0 - ct * ct))
        return s2, ct, st

    # distance of closest approach r (reduced units), Newton iteration
    r = b
    eb = eps * b
    if eb > 0.0:
        rr = -2.7 * math.log(eb)
        if rr >= b:
            rr2 = -2.7 * math.log(eps * rr)
            if rr2 >= b:
                r = rr2
    v = 0.0
    v1 = 0.0
    for _ in range(100):
        ex1 = _C1 * math.exp(-_D1 * r)
        ex2 = _C2 * math.exp(-_D2 * r)
        ex3 = _C3 * math.exp(-_D3 * r)
        ex4 = _C4 * math.exp(-_D4 * r)
        v = (ex1 + ex2 + ex3 + ex4) / r
        v1 = -(v + _D1 * ex1 + _D2 * ex2 + _D3 * ex3 + _D4 * ex4) / r
        fr = b * b / r + v * r / eps - r
        fr1 = -b * b / (r * r) + (v + v1 * r) / eps - 1.0
        q = fr / fr1
        r -= q
        if r <= 0.0:
            r = 1e-6
        if abs(q / r) <= 0.001:
            break

    roc = -2.0 * (eps - v) / v1
    sqe = math.sqrt(eps)
    cc = (_MC2 + sqe) / (_MC3 + sqe)
    aa = 2.0 * eps * (1.0 + _MC1 / sqe) * b ** cc
    ff = (math.sqrt(aa * aa + 1.0) - aa) * ((_MC4 + eps) / (_MC5 + eps))
    delta = (r - b) * aa * ff / (ff + 1.0)
    co = (b + delta + roc) / (r + roc)
    if co > 1.0:
        co = 1.0
    c2 = co * co
    s2 = 1.0 - c2
    ct = 2.0 * c2 - 1.0
    st = math.sqrt(max(0.0, 1.0 - ct * ct))
    return s2, ct, st


@njit(cache=True)
def scattering_integral_theta(eps, b, n=200):
    """Numerical CM angle (Gauss-Mehler quadrature) for testing the magic formula."""
    # closest approach by bisection on 1 - V(r)/eps - (b/r)^2 = 0
    lo = 1e-8
    hi = max(b, 1.0) * 10.0 + 50.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        phi = (_C1 * math.exp(-_D1 * mid) + _C2 * math.exp(-_D2 * mid)
               + _C3 * math.exp(-_D3 * mid) + _C4 * math.exp(-_D4 * mid))
        g = 1.0 - phi / (mid * eps) - (b / mid) ** 2
        if g > 0.0:
            hi = mid
        else:
            lo = mid
    r0 = 0.5 * (lo + hi)
    s = 0.0
    for j in range(1, n // 2 + 1):
        u = math.cos((2 * j - 1) * math.pi / (2 * n))
        r = r0 / u
        phi = (_C1 * math.exp(-_D1 * r) + _C2 * math.exp(-_D2 * r)
               + _C3 * math.exp(-_D3 * r) + _C4 * math.exp(-_D4 * r))
        g = 1.0 - phi / (r * eps) - (b / r) ** 2
        if g <= 0.0:
            g = 1e-30
        s += math.sqrt((1.0 - u * u) / g)
    return math.pi * (1.0 - 2.0 * b / r0 * s / n)
