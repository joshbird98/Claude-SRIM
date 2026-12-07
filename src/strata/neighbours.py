"""Nearest neighbours among implanted atoms (for molecular ions at a fluence).

Kept apart from ``strata.molecule`` so that reading a formula does not load numba.
"""

import numba
import numpy as np

MAX_CELLS = 1024  # per side of the lateral grid


@numba.njit(cache=True, nogil=True)
def nearest(x, y, z, side, rmax, group):
    """Distance from every point to its nearest neighbour, and whether that neighbour is in the same group.

    x is depth; y and z are periodic with period ``side`` (in [0, side)). The distance is exact up to
    ``rmax``; the search stops there, so beyond it the result is the nearest point seen (or inf).

    Points are sorted into a lateral grid of about four points per cell, and each point searches
    rings of cells outwards until no unseen point can be nearer than the nearest seen: a few
    dozen distances per point however dense the implant, where a grid of rmax-sized cells
    compared every point with every other one once the area was under about 3 rmax across.
    """
    n = x.size
    best = np.full(n, np.inf)
    sib = np.zeros(n, np.bool_)
    if n < 2:
        return best, sib
    nc = int(np.sqrt(n / 4.0))
    nc = min(max(nc, 1), MAX_CELLS)
    cs = side / nc
    cell = np.empty(n, np.int64)
    for i in range(n):
        a = min(max(int(y[i] / cs), 0), nc - 1)
        b = min(max(int(z[i] / cs), 0), nc - 1)
        cell[i] = a * nc + b
    # the points of cell c, in cell order: xs[start[c]:start[c + 1]] (and ys, zs, gs, idx)
    start = np.zeros(nc * nc + 1, np.int64)
    for i in range(n):
        start[cell[i] + 1] += 1
    for c in range(nc * nc):
        start[c + 1] += start[c]
    fill = start[:-1].copy()
    idx = np.empty(n, np.int64)
    for i in range(n):
        idx[fill[cell[i]]] = i
        fill[cell[i]] += 1
    xs = x[idx]
    ys = y[idx]
    zs = z[idx]
    gs = group[idx]
    lo = -((nc - 1) // 2)  # offsets lo..hi reach every cell of the periodic grid exactly once
    hi = nc // 2
    rlast = max(-lo, hi)
    half = 0.5 * side
    for i in range(n):
        ci = cell[i] // nc
        cj = cell[i] % nc
        xi = x[i]
        yi = y[i]
        zi = z[i]
        b2 = np.inf
        bs = False
        r = 0
        while True:
            for dy in range(max(lo, -r), min(hi, r) + 1):
                row = ((ci + dy) % nc) * nc
                if dy == r or dy == -r:
                    dz0, dz1, dzstep = max(lo, -r), min(hi, r), 1
                else:  # only the two ends of this row are on ring r
                    dz0, dz1, dzstep = -r, r, 2 * r
                dz = dz0
                while dz <= dz1:
                    if lo <= dz <= hi:
                        c = row + (cj + dz) % nc
                        for k in range(start[c], start[c + 1]):
                            if idx[k] == i:
                                continue
                            ddy = ys[k] - yi
                            if ddy > half:
                                ddy -= side
                            elif ddy < -half:
                                ddy += side
                            ddz = zs[k] - zi
                            if ddz > half:
                                ddz -= side
                            elif ddz < -half:
                                ddz += side
                            ddx = xs[k] - xi
                            d2 = ddx * ddx + ddy * ddy + ddz * ddz
                            if d2 < b2:
                                b2 = d2
                                bs = gs[k] == group[i]
                    dz += dzstep
            reach = r * cs  # every point nearer than this, laterally, has been seen
            if b2 <= reach * reach or reach >= rmax or r >= rlast:
                break
            r += 1
        best[i] = b2
        sib[i] = bs
    return np.sqrt(best), sib
