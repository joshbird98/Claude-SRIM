# Validation

STRATA is checked against SRIM-2013 output. The goal is agreement within Monte Carlo
uncertainty: SRIM is closed source, so bit-for-bit identity is impossible.

## Status

| Quantity | Status | Evidence |
|---|---|---|
| Electronic stopping | SRIM-2013 tables used directly | SR Module spot-checks pending (reference kit) |
| Nuclear scattering | Magic formula within ~5% of the exact integral; nuclear stopping within ~5% of the ZBL fit | `tests/test_physics.py` |
| Quick-calculation damage | Within ±1.3% of SRIM for Al, Fe and Au projectiles in 15 targets; H and He 2-5% high | 75-case benchmark below |
| Ranges and lateral spread | Plausible (e.g. 50 keV B in Si: Rp = 173 nm); direct SRIM comparison pending | reference kit |
| Full-cascade damage | Being calibrated: 1-30% differences in a first comparison | reference kit |
| Sputtering | Being calibrated: yields currently low at normal incidence | reference kit |

## Quick-calculation damage benchmark

The reference values are SRIM-2013 vacancies per ion (quick calculation), published with
OpenTRIM's validation suite: 5 projectiles (1 MeV H, 1 MeV He, 3 MeV Al, 5 MeV Fe, 10 MeV Au)
into 15 elemental targets, Li to U.

Run it with:

```bash
python validation/opentrim_damage_benchmark.py --ions 2000
```

## SRIM reference kit

The [reference kit](srim-kit.md) runs 40 TRIM cases and 224 SR Module stopping checks on a
local SRIM-2013 installation. The comparison report built from its output will replace the
"pending" entries above.
