# SRIM reference kit

The folder `srim_reference/` runs a fixed test matrix through a local **SRIM-2013**
installation in batch mode. The resulting files are STRATA's ground truth for validation.

It uses SRIM's own batch mechanisms (`TRIM.IN` with `TRIMAUTO=1`, and `SR.IN` for SR Module).
It works on copies of the SRIM folder, so the installation itself is never modified.

## Running it

```bat
cd srim_reference
python run_srim_batch.py --srim "C:\SRIM-2013" --only R04,H_in_Si --ion-scale 0.05   :: smoke test
python run_srim_batch.py --srim "C:\SRIM-2013"                                       :: full run
```

The full run takes several hours (leave it overnight) and ends by writing
`srim_reference_results_<date>.zip`. See `srim_reference/README.md` for options and
troubleshooting.

## The test matrix

| Group | Cases | SRIM mode |
|---|---|---|
| `R01`-`R24` | Light, heavy and self ions; Si, diamond, sapphire, SiC, GaN, W, Au, Ge; angles; a three-layer stack; a transmission case | Quick K-P |
| `D01`-`D09` | The same kinds of ions and targets | Full cascades |
| `S01`-`S07` | Ar, Ga, Si and Xe sputtering of Si, Cu, SiO2 and Au | Monolayer / sputtering |
| Stopping | 16 ions x 14 targets, 1 eV/u to 10 MeV/u | SR Module |

Every parameter (mass, density, Ed, El, Es, seed) is written explicitly in each `TRIM.IN`, and
STRATA reads the same files, so both codes get identical input.
