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
  correction factor. Below 1 keV/u, SRIM's low-velocity power laws are used.
- **Energy-loss straggling**: Bohr's formula with the effective-charge scaling and the Chu
  correction (default), optionally Yang's charge-exchange term. Losses are sampled without bias:
  a Gamma distribution replaces the Gaussian when the spread is comparable to the mean, so the
  average loss always equals the stopping power.
- **Free flight path**: TRIM's scheme. The maximum impact parameter is set by a minimum energy
  transfer (`tmin_eV`). The path is $\ell = 1/(\pi p_{max}^2 N)$, capped at the monolayer value at
  low energy. Alternatives are available for comparison (`trim85`, `poisson`, `monolayer`).

## Damage

| Mode | What happens at each collision with energy transfer $T$ |
|---|---|
| quick | If $T > E_d$: one vacancy by the ion. The recoil is not followed. Its damage energy (Lindhard partition, Robinson's fit) gives extra vacancies via Kinchin-Pease (NRT). |
| full / monolayer | If $T > E_d$: the target atom recoils with $T - E_l$ and is followed. If the projectile is left with less than $E_d$, it stops there: a *replacement collision* if it is the same element, an interstitial otherwise. Sub-threshold energy goes to phonons. |

**Sputtering**: target atoms reaching the surface escape if their energy perpendicular to the
surface exceeds the surface binding energy $E_s$ (planar barrier), and are refracted on the way out.

## Reproducibility

Each ion history has its own random-number stream, derived from the run seed and the ion's
index. The same job therefore gives bit-identical results on 1 or 32 cores, and results can be
extended later by running more ions.

## Known limitations

As in SRIM: no channelling, no target temperature, no dynamic composition change with fluence,
and the binary collision picture becomes approximate below a few hundred eV.
