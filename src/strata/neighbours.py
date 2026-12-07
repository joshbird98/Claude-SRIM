"""Nearest neighbours among implanted atoms (for molecular ions at a fluence).

Kept apart from ``strata.molecule`` so that reading a formula does not load numba.
"""

import numba
import numpy as np


@numba.njit(cache=True, nogil=True)
def nearest(x, y, z, side, rmax, group):
    """Nearest-neighbour distance (capped at rmax) of every point, periodic in y and z; and whether it is a sibling."""
    n = x.size
    nc = max(1, int(side // rmax))
    cs = side / nc
    head = -np.ones(nc * nc, np.int64)
    nxt = np.empty(n, np.int64)
    cy = np.empty(n, np.int64)
    cz = np.empty(n, np.int64)
    for i in range(n):
        cy[i] = min(int(y[i] // cs), nc - 1)
        cz[i] = min(int(z[i] // cs), nc - 1)
        c = cy[i] * nc + cz[i]
        nxt[i] = head[c]
        head[c] = i
    best = np.full(n, np.inf)
    sib = np.zeros(n, np.bool_)
    for i in range(n):
        for dy in range(-1, 2):
            for dz in range(-1, 2):
                c = ((cy[i] + dy) % nc) * nc + (cz[i] + dz) % nc
                j = head[c]
                while j >= 0:
                    if j != i:
                        ddy = y[j] - y[i]
                        ddy -= side * np.round(ddy / side)
                        ddz = z[j] - z[i]
                        ddz -= side * np.round(ddz / side)
                        ddx = x[j] - x[i]
                        d2 = ddx * ddx + ddy * ddy + ddz * ddz
                        if d2 < best[i]:
                            best[i] = d2
                            sib[i] = group[j] == group[i]
                    j = nxt[j]
    return np.sqrt(best), sib
