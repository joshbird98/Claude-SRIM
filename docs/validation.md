# Validation

STRATA is checked against SRIM-2013 output. The goal is agreement within Monte Carlo
uncertainty: SRIM is closed source, so bit-for-bit identity is impossible, and a few of
SRIM's own quirks are documented below rather than copied.

The full comparison report is
[`validation/srim_comparison/report.html`](https://github.com/joshbird98/Claude-SRIM/blob/main/validation/srim_comparison/report.html)
(download it and open it in a browser). Every number is also in `comparison.csv`.

## Status (December 2026)

40 TRIM cases were run in SRIM-2013 and in STRATA from the same `TRIM.IN` with the same
number of ions, plus 224 SR Module stopping tables.

| Quantity | Agreement with SRIM-2013 |
|---|---|
| Electronic stopping | All 224 tables within 0.2%, including below 1 keV/u |
| Projected range, heavier ions | Median difference 0.4%; 90% of cases within 1.4% |
| Range straggling and lateral spread | Median 1-1.3%; 90% within about 3-4% |
| Vacancies, quick Kinchin-Pease mode | Median 0.2%; 90% within 0.5% (heavier ions) |
| Vacancies, full cascades | Median 0.7%; largest difference 6% (1 MeV H) |
| Ionisation (total) | Within 1% except shallow sputtering cascades |
| Light ions | H at 10 keV: range +5%, lateral +9%; 1 MeV H: vacancies 6-8% low; He at MeV energies within 1-2% |
| Replacement collisions | 6-20% fewer than SRIM (SRIM's count is a known artefact, see below) |
| Sputtering yields | 18-51% lower than SRIM (SRIM's sputtering has documented artefacts, see below) |
| Speed | 70-780 times faster per case (indicative: different machines) |

The 75-case quick-damage benchmark from OpenTRIM's validation suite (1 MeV H, 1 MeV He,
3 MeV Al, 5 MeV Fe and 10 MeV Au into 15 elements) gives mean differences of -0.3% (Au),
-0.6% (Fe), -0.4% (Al), -1.0% (He) and -3.9% (H).

## What the comparison changed in STRATA

The first comparison found real differences, which were traced to how SRIM-2013 actually
works and fixed:

- **Electronic stopping below 1 keV/u** is velocity-proportional (S ~ E^0.5) for every ion and
  target in SRIM-2013. STRATA had used older exponents (0.25-0.45 for H, 0.375 for C, Si
  and Ge targets), which overestimated the stopping of slow recoils by up to 2.4 times.
- **Replacement collisions** in SRIM need the moving atom to end the collision below its
  final energy (1 eV), not below Ed (Lin et al. 2023). Full-cascade vacancies went from
  37% low to within 1%.
- **Collision step order**: like TRIM, STRATA now evaluates each collision with the energy
  at the start of the free flight and only then applies the threshold tests. This fixed the
  energy split between recoil ionisation and phonons.
- **Quick-mode knock-ons**: SRIM counts a knock-on only when the recoil's LSS damage energy
  reaches Ed. This removed a 5-18% excess for light ions.
- **Energy-loss straggling**: SRIM's behaviour is matched by Bohr straggling (scaled by the
  effective charge) sampled as a Gaussian clipped to [0, 2 x mean].
- **Sputtering**: atoms that receive more than the surface binding energy but less than Ed are
  now followed to see whether they escape. Yields went from 2-13 times low to 0.5-0.8 of
  SRIM's.
- **Free flight path**: minimum energy transfer 1 eV; fast particles (above 100 keV/u) take at
  most 2% electronic loss per step.

## Known differences

- **Sputtering.** SRIM's sputtering has documented artefacts (Wittmaack, J. Appl. Phys. 96
  (2004) 2632; Hofsäss et al., Appl. Surf. Sci. 310 (2014) 134; Shulga, J. Surf. Invest. 13
  (2019) 562), and its own energy tables count sputtered energy twice. Treat yields from
  either program as estimates; use SDTrimSP or measurements when sputtering matters.
- **Replacements.** SRIM's replacement count is known to be too low and its full-cascade
  vacancy count too high (Agarwal et al., NIM B 503 (2021) 11; Lin et al., Curr. Opin.
  Solid State Mater. Sci. 27 (2023) 101120). STRATA reproduces SRIM by default; set
  `cascade_model = "lin2023"` for the corrected model.
- **Phonon bookkeeping in quick mode.** SRIM books part of the ion's sub-threshold energy as
  recoil phonons, sometimes twice (its tables can add up to 111% of the ion energy). STRATA's
  energy tables always add up to 100%.
- **Light ions at low energy.** See the table above; the cause is most likely TRIM's
  unpublished choice of free flight path for light ions.

## Re-running the comparison

1. Run the [SRIM reference kit](srim-kit.md) on a computer with SRIM-2013 and unzip the
   results.
2. Run

   ```bash
   python validation/compare_srim.py path/to/srim_reference_results
   ```

   This re-runs every case in STRATA (about a minute on a laptop) and writes
   `validation/srim_comparison/report.html`, `comparison.csv` and `comparison.json`.

To compare speed on the same computer as SRIM, run
`python validation/speed_benchmark.py path/to/srim_reference_results` there.

## Quick-calculation damage benchmark (OpenTRIM data)

```bash
python validation/opentrim_damage_benchmark.py --ions 2000
```
