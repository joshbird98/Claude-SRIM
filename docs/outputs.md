# Output files

Every run writes into its output folder:

| File | Contents |
|---|---|
| `summary.json` | Everything important: ranges and moments, fractions, damage, sputtering, energy partition, run time, the job itself |
| `profiles.csv` | Depth profiles (one row per depth interval) with one-standard-error columns |
| `ions.csv` | Final position, energy and direction of every ion |
| `sputtered.csv` | Every sputtered atom (monolayer/full modes) |
| `results.xlsx` | Summary sheet, profile table, native Excel charts, and the first 50,000 ions (`ions.csv` has every ion) |
| `results.h5` | HDF5 archive with all of the above (optional) |
| `srim/` | SRIM-format text files (below) |
| `job.toml` | The exact job that produced these results; re-running it reproduces them |
| `report.html` | Self-contained report with the key numbers, depth profiles, energy partition, target and settings ([more](batch.md#the-single-run-report)) |
| `results.npz` | The raw tallies, so the run can be reopened later with every plot (format `raw`; always written for runs in the [library](library.md)) |
| `strata_run.json` | For runs in the library: title, notes, tags, setup, key results and status |

## Profile units

| Profile | Unit | SRIM file |
|---|---|---|
| `ions` | (atoms/cm3)/(atoms/cm2): multiply by fluence for atoms/cm3 | RANGE.txt |
| `vacancies_by_ions`, `vacancies_by_recoils`, `vacancies_<El>` | vacancies/(Angstrom ion) | VACANCY.txt |
| `replacements_<El>` | replacements/(Angstrom ion) | NOVAC.txt |
| `ionization_by_ions`, `ionization_by_recoils` | eV/(Angstrom ion) | IONIZ.txt |
| `phonons_by_ions`, `phonons_by_recoils` | eV/(Angstrom ion) | PHONON.txt |
| `energy_to_recoils`, `energy_absorbed_<El>` | eV/(Angstrom ion) | E2RECOIL.txt |
| `recoils_at_rest_<El>` | (atoms/cm3)/(atoms/cm2) | RANGE.txt |

With `--fluence`, `profiles.csv` also has `ion_concentration [atoms/cm3]` and `dpa`.

## SRIM-format files

`srim/` holds `RANGE.txt`, `VACANCY.txt`, `IONIZ.txt`, `PHONON.txt`, `E2RECOIL.txt`,
`NOVAC.txt` (cascade modes), `RANGE_3D.txt`, `BACKSCAT.txt`, `TRANSMIT.txt`, `SPUTTER.txt` and a
`TDATA.txt` summary. They use SRIM's units and 100-row depth tables, and existing parsers such as
pysrim read them.

## Uncertainties

Each profile comes with a one-standard-error column, estimated from the spread between
independent batches of ions. The projected range in the summary has its standard error too
(`projected_range_sem_A`). SRIM does not report uncertainties.

## Molecular runs

A run with a molecular ion adds `pairs.csv` (each atom's final position and the distances
between atoms of the same molecule) and a `fragments/<species>/` folder with the full outputs
for each kind of atom; profiles are per molecule. See [Molecular ions](molecules.md#output-files).

## Batch outputs

`strata batch` adds `batch_report.html`, `batch_summary.xlsx`, `batch_summary.csv` and
`batch_summary.json`, with one folder per run under `runs/`. See [Batch runs and reports](batch.md).
