# Physics

STRATA reimplements the published physics of SRIM/TRIM. No SRIM code is used.

## Model

- **Binary collision approximation** in an **amorphous** target: the ion collides with one
  target atom at a time, at random positions. Crystal channelling is not modelled (as in SRIM).
- **Nuclear scattering**: ZBL universal screened-Coulomb potential. The centre-of-mass
  scattering angle comes from Biersack and Haggmark's "magic formula", with the
  universal-potential coefficients (ZBL 1985). The test suite checks it against the exact
  scattering integral and the ZBL nuclear stopping.
- **Electronic stopping**: SRIM-2013 stopping cross-sections for every ion/element pair,
  tabulated from SRIM's SR Module (via libdedx). Compounds use Bragg's rule, with an optional
  correction factor. Below 1 keV/u the stopping is proportional to velocity ($S \propto E^{1/2}$),
  which is what SRIM-2013 does for every ion and target (checked against 224 SR Module tables).
- **Energy-loss straggling** (`straggling = "srim"`, default): Bohr's formula scaled by the
  effective-charge fraction, sampled as a Gaussian clipped to [0, 2 x mean]. The clipping keeps
  the average loss equal to the stopping power and makes straggling fade out for slow ions on
  short steps, which reproduces SRIM. `bohr`, `chu` (Chu correction) and `yang` (plus Yang's
  charge-exchange term) are sampled without clipping (a Gamma distribution when broad).
- **Free flight path**: TRIM's scheme. The maximum impact parameter is set by a minimum energy
  transfer (`tmin_eV`, 1 eV). The path is $\ell = 1/(\pi p_{max}^2 N)$, never longer than needed
  to keep one collision per monolayer at low energy. Above 100 keV/u a step loses at most 2% of
  the energy electronically; collisions are thinned so the collision rate is unchanged. In
  monolayer mode every step is one monolayer. Alternatives: `trim85`, `poisson`, `monolayer`.
- **Collision step**: as in TRIM, the particle flies, loses electronic energy along the path,
  then collides; the collision is evaluated with the energy at the start of the step and the
  stopping and replacement tests use the energy after both losses.

## Damage

| Mode | What happens at each collision with energy transfer $T$ |
|---|---|
| quick | If the recoil's damage energy (Lindhard partition, Robinson's fit) reaches $E_d$: one vacancy by the ion (a knock-on), plus Kinchin-Pease (NRT) vacancies from the damage energy. The recoil is not followed. |
| full / monolayer | If $T > E_d$: the target atom recoils with $T - E_l$ and is followed. If the projectile is left below the *replacement energy* it stops there: a replacement collision if it is the same element (no vacancy), an interstitial otherwise. Sub-threshold energy goes to phonons. |

**Cascade model** (`cascade_model`). `srim` (default) reproduces SRIM-2013: moving atoms stop at
1 eV and the replacement energy is that final energy. This is known to under-count replacements
and over-count vacancies (Agarwal et al. 2021, Lin et al. 2023). `lin2023` sets both energies to
$E_d$, as Lin et al. recommend and as OpenTRIM does by default.

**Sputtering**: target atoms reaching the surface escape if their energy perpendicular to the
surface exceeds the surface binding energy $E_s$ (planar barrier) and are refracted on the way
out; atoms below the barrier are reflected back. With `sputter_model = "srim"` (default), atoms
that receive more than $E_s$ but less than $E_d$ within about ten monolayers of the surface are
also followed, only to see whether they escape: their energy stays in the phonon tally, as in
SRIM's tables. `bca` follows them with full energy bookkeeping (as TRIM.SP and SDTrimSP do);
`displaced` lets only displaced atoms escape.

## Reproducibility

Each ion history has its own random-number stream, derived from the run seed and the ion's
index. The same job therefore follows exactly the same ion histories on 1 or 32 cores, and
results can be extended later by running more ions. (Summed profiles can differ in the last
digit or so, because the cores add their parts up in whatever order they finish.)

## Limits STRATA checks

Before a run starts, STRATA refuses settings where the physics, or the computer, would give
out, and says what to change:

- **Energy per atom from 10 eV to 1 GeV per nucleon.** 10 eV is SRIM's own lower limit (an atom
  that slow sticks at the surface); the stopping tables end at 1 GeV per nucleon, where
  collisions are no longer non-relativistic. For a molecule this applies to each atom's share.
- **Molecules of up to 100 atoms** (bigger clusters break up together, which is not modelled),
  **targets of up to 1000 layers** and 2000 elements over all layers.
- **Memory.** A run needs about 136 bytes per ion (per atom of a molecule), plus buffers for
  full cascades. If that is more than the computer has, STRATA says so before starting instead
  of running out part-way; the desktop app also asks before a run that would take most of it.
- **Settings that would break the engine**: final energies of zero or below, a replacement
  energy above 1000 eV, seeds beyond 2⁶³−1, more than 10,000 depth intervals, fluences above
  10²⁰ /cm².
- **Ion names that would be misread**: `p` (proton or phosphorus?) and charges (`Si-`, `N2+`:
  leave the charge out, as SRIM does). `proton`, `alpha`, `deuteron` and `triton` are accepted.

It also warns, with the results, when a fluence takes them past what a static target can
describe: when the implanted atoms reach more than 10 % of the target's atoms at the peak, or
when sputtering at that fluence would remove a good part of the implanted layer.

## Known limitations

As in SRIM: no channelling, no target temperature, no dynamic composition change with fluence,
and the binary collision picture becomes approximate below a few hundred eV. See
[Validation](validation.md) for how closely STRATA follows SRIM-2013 and where it differs.
