"""Numba transport kernel: TRIM-style binary-collision Monte Carlo.

One call transports a contiguous block of ion histories (and, in cascade modes,
all their recoils) and accumulates results into the arrays it is given. Separate
threads call it on separate blocks with their own tally arrays; the kernel releases
the GIL, so threads run in parallel on all cores.

Units: eV, Angstrom, amu. x is depth below the surface, y/z are lateral.
"""

import math

import numpy as np
from numba import njit

from ..physics.scattering import magic_scatter
from .rng import energy_loss_sample, energy_loss_sample_clipped, seed_state, uniform

# ---------------------------------------------------------------- modes
MODE_IONS_ONLY = 0  # no damage bookkeeping beyond phonons (fastest)
MODE_QUICK = 1  # SRIM "Ion Distribution and Quick Calculation of Damage" (Kinchin-Pease)
MODE_FULL = 2  # SRIM "Detailed Calculation with full Damage Cascades"
MODE_MONOLAYER = 3  # SRIM "Monolayer Collision Steps / Surface Sputtering"

# ---------------------------------------------------------------- flight path algorithms
FP_TRIM85 = 0  # TRIM-85: p uniform within pmax(Tmin), path 1/(pi pmax^2 N)
FP_SRIM = 1  # TRIM-85 with pmax capped at the monolayer value (constant path at low energy)
FP_MONOLAYER = 2  # constant path N^-1/3 (SRIM monolayer mode)
FP_POISSON = 3  # p = pmax sqrt(-ln u), collision only if p < pmax (Biersack-Haggmark 1980)

# ---------------------------------------------------------------- tally rows (depth profiles)
T_ION_STOP = 0  # ions coming to rest
T_VAC_ION = 1  # displacements made by the ion (PKAs)
T_IONIZ_ION = 2  # electronic energy loss of the ion [eV]
T_IONIZ_REC = 3  # electronic energy loss of recoils [eV]
T_PHON_ION = 4  # sub-threshold nuclear loss of the ion + its final energy [eV]
T_PHON_REC = 5  # same for recoils [eV]
T_E2REC_ION = 6  # energy given by the ion to displaced recoils [eV]
T_VAC_REC = 7  # displacements made by recoils (all target species) / K-P estimate in quick mode
T_TDAM = 8  # damage energy of PKAs (quick mode) [eV]
T_EVAC = 9  # energy spent on lattice binding of displaced atoms [eV]
N_FIXED_ROWS = 10
# per target atom k: 4 rows starting at N_FIXED_ROWS + 4k
A_VAC = 0  # vacancies of atom k (any cause)
A_REPL = 1  # replacement collisions on atom k
A_INT = 2  # atoms of type k coming to rest (interstitials)
A_EABS = 3  # recoil energy absorbed by atoms of type k [eV]
ROWS_PER_ATOM = 4

# ---------------------------------------------------------------- scalar counters
S_BACK = 0  # backscattered ions
S_TRANS = 1  # transmitted ions
S_E_BACK = 2  # energy carried out by backscattered ions
S_E_TRANS = 3  # energy carried out by transmitted ions
S_PKA = 4
S_STACK_OVERFLOW = 5
S_SPUT_EVENTS_LOST = 6
S_TRANS_RECOILS = 7
S_E_TRANS_RECOILS = 8
S_E_SPUT = 9
S_REC_BACK_NOT_SPUT = 10
S_COLLISIONS = 11
S_RECOILS_FOLLOWED = 12
S_E_LOST_RECOILS_OUT = 13
S_E_SPUT_CANDIDATES = 14  # energy of sputtered sub-threshold atoms (see sub_follow)
S_SPUT_CANDIDATES = 15  # number of sputtered sub-threshold atoms
N_FIXED_SCALARS = 16
# per atom: sputtered count, sputtered energy -> at N_FIXED_SCALARS + 2k (+1)

# ---------------------------------------------------------------- per-ion record columns
I_X, I_Y, I_Z, I_E, I_CX, I_CY, I_CZ, I_STATUS = 0, 1, 2, 3, 4, 5, 6, 7
STATUS_STOPPED, STATUS_BACK, STATUS_TRANS, STATUS_REPLACED = 0.0, 1.0, 2.0, 3.0

# stack columns
K_X, K_Y, K_Z, K_CX, K_CY, K_CZ, K_E, K_SP, K_FL = 0, 1, 2, 3, 4, 5, 6, 7, 8
STACK_COLS = 9
# particle kinds (stack column K_FL)
P_RECOIL = 0  # displaced recoil (T > Ed): full bookkeeping, interstitial when it stops
P_GHOST = 1  # sub-threshold atom followed only to see whether it is sputtered (no tallies)
P_SUBTHR = 2  # sub-threshold atom followed with full energy bookkeeping, no defects

# sub_follow settings
SUB_NONE = 0
SUB_GHOST = 1
SUB_FULL = 2


@njit(cache=True, inline="always")
def _rotate(cx, cy, cz, cpsi, spsi, cphi, sphi):
    """Rotate direction (cx,cy,cz) by polar angle psi and azimuth phi."""
    w = cx
    u = cy
    v = cz
    if abs(w) > 0.99999:
        nu = spsi * cphi
        nv = spsi * sphi
        nw = cpsi if w > 0 else -cpsi
    else:
        t = math.sqrt(1.0 - w * w)
        nu = u * cpsi + spsi * (u * w * cphi - v * sphi) / t
        nv = v * cpsi + spsi * (v * w * cphi + u * sphi) / t
        nw = w * cpsi - spsi * cphi * t
    norm = math.sqrt(nu * nu + nv * nv + nw * nw)
    return nw / norm, nu / norm, nv / norm


@njit(cache=True, inline="always")
def _interp(table, s, L, lnE0, inv_dlnE, nE, E):
    """Piecewise-linear interpolation of table[s, L, :] on the log-energy grid."""
    if E <= 0.0:
        return 0.0
    fi = (math.log(E) - lnE0) * inv_dlnE
    if fi <= 0.0:
        # below the grid: velocity-proportional scaling from the first point
        return table[s, L, 0] * math.sqrt(E / math.exp(lnE0))
    i = int(fi)
    if i >= nE - 1:
        return table[s, L, nE - 1]
    w = fi - i
    return table[s, L, i] * (1.0 - w) + table[s, L, i + 1] * w


@njit(cache=True, inline="always")
def _layer_of(x, layer_x1, n_layers):
    """The layer at depth x: the first L with x < layer_x1[L] (the last layer past the end)."""
    if n_layers <= 8:
        for L in range(n_layers):
            if x < layer_x1[L]:
                return L
        return n_layers - 1
    lo = 0  # many layers: a binary search, not a scan at every step
    hi = n_layers - 1
    while lo < hi:
        mid = (lo + hi) >> 1
        if x < layer_x1[mid]:
            hi = mid
        else:
            lo = mid + 1
    return lo


@njit(cache=True, inline="always")
def _bin(x, inv_bin, nbins):
    b = int(x * inv_bin)
    if b < 0:
        return 0
    if b >= nbins:
        return nbins - 1
    return b


@njit(cache=True)
def lss_damage_energy(T, Z, M, kd_const, eps_const):
    """Robinson's fit to the Lindhard partition: damage energy of a recoil of energy T."""
    eps = eps_const * T * Z ** (-7.0 / 3.0)
    g = eps + 3.4008 * eps ** (1.0 / 6.0) + 0.40244 * eps ** 0.75
    kd = kd_const * Z ** (2.0 / 3.0) / math.sqrt(M)
    return T / (1.0 + kd * g)


@njit(cache=True)
def nrt_displacements(Tdam, Ed):
    if Tdam < Ed:
        return 0.0
    if Tdam < 2.5 * Ed:
        return 1.0
    return 0.8 * Tdam / (2.0 * Ed)


@njit(cache=True, nogil=True)
def transport(
    i0, i1, seed,
    # beam
    E0, cos_a, sin_a,
    # geometry
    layer_x1, layer_N, layer_pmax0, layer_ls0, layer_atom_start, layer_atom_n,
    # target atoms
    atom_Z, atom_M, atom_Ed, atom_El, atom_Es, atom_cumfrac,
    # species (0 = ion, k+1 = target atom k); sp_row[s]: its row in the fp_* and *_tab tables, which are
    # kept once per kind of moving atom (Z, mass) rather than once per target atom
    sp_Z, sp_row,
    pair_a, pair_f, pair_gamma, pair_mr,
    fp_a, fp_f, fp_epsdg,
    # tables on log-energy grid
    se_tab, om_tab, lnE0, inv_dlnE, nE,
    # settings
    mode, fp_algo, straggling, sp_Ef, atom_Er, kd_const, eps_const, nrt_average_Ed,
    rand_first, sub_follow, sub_depth, qc_tdam_rule, de_frac_max, sp_Efast,
    # output
    inv_bin, nbins, tally, scal, ion_rec, stack, sput_buf, sput_n,
):
    """Transport ions i0..i1-1 (and their cascades), accumulating into the outputs.

    Collision step (as in TRIM): choose the free path and impact parameter, move,
    subtract the electronic loss of the path, then evaluate the collision with the
    energy the particle had at the start of the step and subtract the recoil energy.
    Threshold tests (stopping, replacement) use the energy after both losses.
    """
    n_layers = layer_x1.shape[0]
    W = layer_x1[n_layers - 1]
    max_stack = stack.shape[0]
    max_sput = sput_buf.shape[0]
    state = np.zeros(4, dtype=np.uint64)
    cascade = mode == MODE_FULL or mode == MODE_MONOLAYER
    algo = FP_MONOLAYER if mode == MODE_MONOLAYER else fp_algo

    for ion in range(i0, i1):
        seed_state(state, seed, ion)
        # ------------------------------------------------ start the ion
        x = 0.0
        y = 0.0
        z = 0.0
        cx = cos_a
        cy = sin_a
        cz = 0.0
        E = E0
        s = 0
        is_ion = True
        kind = P_RECOIL
        top = 0  # recoil stack pointer
        rec_index = ion - i0

        while True:
            ghost = kind == P_GHOST
            # ============================== transport one particle until it stops/leaves
            first = True
            replaced = False
            Ef = sp_Ef[s]
            sr = sp_row[s]
            while True:
                if x < 0.0 or x >= W:
                    break
                L = _layer_of(x, layer_x1, n_layers)
                N = layer_N[L]

                # ---- free flight path and impact parameter
                if algo == FP_MONOLAYER:
                    pmax = layer_pmax0[L]
                    ls = layer_ls0[L]
                else:
                    eps = E * fp_f[sr, L]
                    eeg = math.sqrt(eps * fp_epsdg[sr, L])
                    pmax = fp_a[sr, L] / (eeg + math.sqrt(eeg) + 0.125 * eeg ** 0.1)
                    if algo == FP_SRIM and pmax > layer_pmax0[L]:
                        pmax = layer_pmax0[L]
                    ls = 1.0 / (math.pi * pmax * pmax * N)
                collide = True
                if de_frac_max > 0.0 and algo != FP_MONOLAYER and E > sp_Efast[s]:
                    # fast particles (> 100 keV/u): keep the electronic loss of one step below
                    # de_frac_max so the collision rate follows the falling energy; the rate per
                    # unit length is preserved by thinning (Poisson)
                    se0 = _interp(se_tab, sr, L, lnE0, inv_dlnE, nE, E)
                    if se0 > 0.0 and ls > layer_ls0[L]:
                        lmax = de_frac_max * E / se0
                        if lmax < layer_ls0[L]:
                            lmax = layer_ls0[L]  # never shorter than one monolayer
                        if ls > lmax:
                            if uniform(state) > lmax / ls:
                                collide = False
                            ls = lmax
                if first:
                    if is_ion and (rand_first & 1):
                        ls *= uniform(state)
                    first = False
                if algo == FP_POISSON:
                    p = pmax * math.sqrt(-math.log(uniform(state)))
                    if p > pmax:
                        collide = False
                else:
                    p = pmax * math.sqrt(uniform(state))

                # ---- stop the step at the target surfaces
                exit_flag = 0
                xn = x + ls * cx
                if xn < 0.0:
                    ls = -x / cx
                    exit_flag = 1
                    collide = False
                elif xn >= W:
                    ls = (W - x) / cx
                    exit_flag = 2
                    collide = False

                # ---- electronic energy loss along the path
                se = _interp(se_tab, sr, L, lnE0, inv_dlnE, nE, E)
                dEe = se * ls
                if straggling:
                    om = _interp(om_tab, sr, L, lnE0, inv_dlnE, nE, E)
                    if straggling == 2:
                        dEe = energy_loss_sample_clipped(state, dEe, om * math.sqrt(ls))
                    else:
                        dEe = energy_loss_sample(state, dEe, om * math.sqrt(ls))
                if dEe > E:
                    dEe = E
                if not ghost:
                    b = _bin(x + 0.5 * ls * cx, inv_bin, nbins)
                    if is_ion:
                        tally[T_IONIZ_ION, b] += dEe
                    else:
                        tally[T_IONIZ_REC, b] += dEe
                Ecoll = E  # the collision is evaluated with the energy at the start of the step
                E -= dEe
                x += ls * cx
                y += ls * cy
                z += ls * cz

                if exit_flag == 1:
                    x = 0.0
                    if (not is_ion) and E > Ef and E * cx * cx <= atom_Es[s - 1]:
                        # below the planar surface barrier: reflected back into the target
                        cx = -cx
                        x = 1e-9
                        continue
                    break
                if exit_flag == 2:
                    x = W
                    break
                if not collide:
                    if E <= Ef:
                        break
                    continue
                if E <= 0.0:
                    break

                # ---- collision partner
                hh = uniform(state)
                k = layer_atom_start[L]
                kend = k + layer_atom_n[L]
                while k < kend - 1 and hh > atom_cumfrac[k]:
                    k += 1
                if not ghost:
                    scal[S_COLLISIONS] += 1.0

                eps = pair_f[s, k] * Ecoll
                bred = p / pair_a[s, k]
                s2, ct, st = magic_scatter(eps, bred)
                T = pair_gamma[s, k] * Ecoll * s2
                if T > E:
                    T = E
                E1 = E - T

                # lab-frame angles
                mr = pair_mr[s, k]
                psi = math.atan2(st, ct + mr)
                phi = 2.0 * math.pi * uniform(state)
                cphi = math.cos(phi)
                sphi = math.sin(phi)
                ncx, ncy, ncz = _rotate(cx, cy, cz, math.cos(psi), math.sin(psi), cphi, sphi)
                # recoil leaves at (pi - theta)/2 from the projectile's incoming direction
                half = math.sqrt(max(0.0, s2))  # sin(theta/2) = cos(recoil angle)
                rcx, rcy, rcz = _rotate(cx, cy, cz, half, math.sqrt(max(0.0, 1.0 - s2)), -cphi, -sphi)

                b = _bin(x, inv_bin, nbins)
                row = N_FIXED_ROWS + ROWS_PER_ATOM * k
                Ed = atom_Ed[k]
                El = atom_El[k]
                stop_here = False

                displace = T > Ed and not ghost
                if displace and mode == MODE_QUICK and qc_tdam_rule:
                    # SRIM's quick mode counts a knock-on only if the LSS damage energy of the
                    # recoil reaches Ed (checked against SRIM's VACANCY.txt knock-on column)
                    if lss_damage_energy(T, atom_Z[k], atom_M[k], kd_const, eps_const) < Ed:
                        displace = False
                if displace:
                    # ---------------- displacement
                    if not cascade:
                        if is_ion:
                            scal[S_PKA] += 1.0
                            tally[T_VAC_ION, b] += 1.0
                            tally[row + A_VAC, b] += 1.0
                            tally[T_E2REC_ION, b] += T
                            tally[row + A_EABS, b] += T
                            if mode == MODE_QUICK:
                                tdam = lss_damage_energy(T, atom_Z[k], atom_M[k], kd_const, eps_const)
                                edq = nrt_average_Ed if nrt_average_Ed > 0.0 else Ed
                                nd = nrt_displacements(tdam, edq)
                                extra = nd - 1.0 if nd > 1.0 else 0.0
                                tally[T_VAC_REC, b] += extra
                                tally[T_TDAM, b] += tdam
                                tally[T_IONIZ_REC, b] += T - tdam
                                tally[T_EVAC, b] += El * (1.0 + extra)
                                ph = tdam - El * (1.0 + extra)
                                tally[T_PHON_REC, b] += ph if ph > 0.0 else 0.0
                            else:
                                tally[T_PHON_ION, b] += T
                        else:
                            tally[T_PHON_REC, b] += T
                    else:
                        E2 = T - El
                        if is_ion:
                            scal[S_PKA] += 1.0
                            tally[T_E2REC_ION, b] += T
                        tally[row + A_EABS, b] += T
                        tally[T_EVAC, b] += El
                        if E2 > sp_Ef[k + 1] and top < max_stack:
                            stack[top, K_X] = x
                            stack[top, K_Y] = y
                            stack[top, K_Z] = z
                            stack[top, K_CX] = rcx
                            stack[top, K_CY] = rcy
                            stack[top, K_CZ] = rcz
                            stack[top, K_E] = E2
                            stack[top, K_SP] = k + 1
                            stack[top, K_FL] = P_RECOIL
                            top += 1
                            scal[S_RECOILS_FOLLOWED] += 1.0
                        else:
                            # displaced but too slow to follow (or no room): it stops on the spot
                            if top >= max_stack:
                                scal[S_STACK_OVERFLOW] += 1.0
                            tally[row + A_INT, b] += 1.0
                            tally[T_PHON_REC, b] += E2 if E2 > 0.0 else 0.0
                        # fate of the projectile at the displaced site. SRIM tests the
                        # projectile's remaining energy against its final energy (1 eV);
                        # cascade_model 'lin2023' uses Ed instead (atom_Er holds the choice).
                        if E1 < atom_Er[k]:
                            if sp_Z[s] == atom_Z[k] and kind == P_RECOIL:
                                replaced = True  # replacement collision: no vacancy
                                tally[row + A_REPL, b] += 1.0
                            else:
                                tally[row + A_VAC, b] += 1.0
                                if is_ion:
                                    tally[T_VAC_ION, b] += 1.0
                                else:
                                    tally[T_VAC_REC, b] += 1.0
                            stop_here = True
                        else:
                            tally[row + A_VAC, b] += 1.0
                            if is_ion:
                                tally[T_VAC_ION, b] += 1.0
                            else:
                                tally[T_VAC_REC, b] += 1.0
                else:
                    # ---------------- sub-threshold transfer: the struck atom stays put (heat),
                    # but it may still be followed to see whether it escapes the surface
                    spawn = (cascade and sub_follow != SUB_NONE and T > atom_Es[k]
                             and x < sub_depth and top < max_stack)
                    if spawn:
                        stack[top, K_X] = x
                        stack[top, K_Y] = y
                        stack[top, K_Z] = z
                        stack[top, K_CX] = rcx
                        stack[top, K_CY] = rcy
                        stack[top, K_CZ] = rcz
                        stack[top, K_E] = T
                        stack[top, K_SP] = k + 1
                        if ghost or sub_follow == SUB_GHOST:
                            stack[top, K_FL] = P_GHOST
                        else:
                            stack[top, K_FL] = P_SUBTHR
                        top += 1
                    if not ghost and not (spawn and sub_follow == SUB_FULL):
                        if is_ion:
                            tally[T_PHON_ION, b] += T
                        else:
                            tally[T_PHON_REC, b] += T

                E = E1
                cx = ncx
                cy = ncy
                cz = ncz
                if stop_here:
                    if replaced:
                        # projectile takes the lattice site; its energy becomes heat
                        if is_ion:
                            tally[T_PHON_ION, b] += E
                        else:
                            tally[T_PHON_REC, b] += E
                        E = 0.0
                    break
                if E <= Ef:
                    break

            # ============================== the particle has stopped or left the target
            if is_ion:
                ion_rec[rec_index, I_X] = x
                ion_rec[rec_index, I_Y] = y
                ion_rec[rec_index, I_Z] = z
                ion_rec[rec_index, I_E] = E
                ion_rec[rec_index, I_CX] = cx
                ion_rec[rec_index, I_CY] = cy
                ion_rec[rec_index, I_CZ] = cz
                if x <= 0.0 and cx < 0.0:
                    ion_rec[rec_index, I_STATUS] = STATUS_BACK
                    scal[S_BACK] += 1.0
                    scal[S_E_BACK] += E
                elif x >= W:
                    ion_rec[rec_index, I_STATUS] = STATUS_TRANS
                    scal[S_TRANS] += 1.0
                    scal[S_E_TRANS] += E
                else:
                    b = _bin(x, inv_bin, nbins)
                    tally[T_ION_STOP, b] += 1.0
                    tally[T_PHON_ION, b] += E
                    ion_rec[rec_index, I_STATUS] = STATUS_REPLACED if replaced else STATUS_STOPPED
            else:
                ksp = s - 1
                row = N_FIXED_ROWS + ROWS_PER_ATOM * ksp
                if x <= 0.0 and cx < 0.0:
                    # recoil reaching the surface: planar surface binding barrier
                    Es = atom_Es[ksp]
                    En = E * cx * cx
                    if En > Es:
                        cnt = sput_n[0]
                        if cnt < max_sput:
                            Eout = E - Es
                            # refraction at the planar barrier
                            ncx2 = -math.sqrt(max(0.0, (En - Es) / Eout)) if Eout > 0.0 else -1.0
                            tr = math.sqrt(max(0.0, 1.0 - ncx2 * ncx2))
                            lat = math.sqrt(cy * cy + cz * cz)
                            sput_buf[cnt, 0] = ksp
                            sput_buf[cnt, 1] = Eout
                            sput_buf[cnt, 2] = y
                            sput_buf[cnt, 3] = z
                            sput_buf[cnt, 4] = ncx2
                            sput_buf[cnt, 5] = cy / lat * tr if lat > 0.0 else 0.0
                            sput_buf[cnt, 6] = cz / lat * tr if lat > 0.0 else 0.0
                            sput_buf[cnt, 7] = ion
                            sput_n[0] = cnt + 1
                        else:
                            scal[S_SPUT_EVENTS_LOST] += 1.0
                        scal[N_FIXED_SCALARS + 2 * ksp] += 1.0
                        scal[N_FIXED_SCALARS + 2 * ksp + 1] += E - Es
                        if ghost:
                            # its energy is already booked as heat where it was struck
                            scal[S_SPUT_CANDIDATES] += 1.0
                            scal[S_E_SPUT_CANDIDATES] += E - Es
                        else:
                            scal[S_E_SPUT] += E - Es
                            tally[T_PHON_REC, 0] += Es
                    elif not ghost:
                        # cannot escape: comes to rest at the surface
                        scal[S_REC_BACK_NOT_SPUT] += 1.0
                        if kind == P_RECOIL:
                            tally[row + A_INT, 0] += 1.0
                        tally[T_PHON_REC, 0] += E
                elif x >= W:
                    if not ghost:
                        scal[S_TRANS_RECOILS] += 1.0
                        scal[S_E_TRANS_RECOILS] += E
                elif not ghost:
                    b = _bin(x, inv_bin, nbins)
                    if not replaced and kind == P_RECOIL:
                        tally[row + A_INT, b] += 1.0
                    tally[T_PHON_REC, b] += E

            # ============================== next recoil from the stack
            if top == 0:
                break
            top -= 1
            x = stack[top, K_X]
            y = stack[top, K_Y]
            z = stack[top, K_Z]
            cx = stack[top, K_CX]
            cy = stack[top, K_CY]
            cz = stack[top, K_CZ]
            E = stack[top, K_E]
            s = int(stack[top, K_SP])
            kind = int(stack[top, K_FL])
            is_ion = False
    return 0
