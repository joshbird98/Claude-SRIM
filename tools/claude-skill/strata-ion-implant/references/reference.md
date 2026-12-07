# STRATA reference (version 0.3)

## Contents
1. Command line
2. Python API
3. Job files
4. The summary JSON
5. Profile columns (profiles.csv)
6. Batches and sweeps
7. Materials and densities
8. Accuracy against SRIM-2013

## 1. Command line

`strata` may not be on PATH in a sandbox; `python3 -m strata.cli` always works.

| Command | Use |
|---|---|
| `strata new -i B -e 50 -t Si -n 20000 -o job.toml` | Write a job file. `-t` takes `FORMULA[:THICKNESS[:DENSITY]]` and can be repeated for layers (`-t "SiO2:50nm:2.2" -t Si`). Comma lists in `-i`/`-e` make a sweep file. |
| `strata run job.toml --json -q -o out -f json,csv,report [--fluence 1e15]` | Run; one JSON document on stdout. Also runs SRIM `TRIM.IN` files. |
| `strata batch sweep.toml --json -q -o out` | Run every combination in a `[sweep]` table; writes `batch_summary.csv/.xlsx/.json` and `batch_report.html`. |
| `strata stopping B Si --emin 10 --emax 1000 --points 21 --json [--density D]` | Stopping table (like SRIM's SR Module). |
| `strata convert TRIM.IN -o job.toml` | Convert between TRIM.IN and job files. |
| `strata schema` | JSON Schema of job files. |
| `strata library list --json` | Runs filed in the user's STRATA library (only meaningful on their own computer). |

Exit code 1 means an invalid job or a failed run, with the reason on stderr.

## 2. Python API

```python
import strata
job = strata.Job(
    ion=strata.Ion(species="Cr", energy_keV=30, angle_deg=0),
    target=[strata.Layer(name="SiO2", thickness="20 nm", density=2.2,
                         elements=[strata.Element(element="Si", fraction=1), strata.Element(element="O", fraction=2)]),
            strata.Layer(name="Si", thickness="auto", elements=[strata.Element(element="Si")])],
    simulation=strata.Simulation(mode="quick", ions=20000, seed=1),
)
res = strata.run(job)                 # also accepts a dict, a .toml/.json path or a TRIM.IN path
s = res.summary()                     # dict, see section 4
ions = res.profile("ions")            # .values (per depth bin), .error, .unit; res.depth_A gives bin centres
x = res.final_xyz[res.stopped_mask, 0]   # final depths of stopped ions [Angstrom]
from strata.output import write_outputs
write_outputs(res, "out", ["report", "csv", "json"], fluence_cm2=1e15)
```

Lengths are in Angstrom internally; thickness strings accept `nm`, `um`, `A`. `thickness="auto"`
(last layer only) makes the layer three times the ion's path length.

Profile names for `res.profile(name)`: `ions`, `ionization_by_ions`, `ionization_by_recoils`,
`phonons_by_ions`, `phonons_by_recoils`, `energy_to_recoils`, `vacancies_by_ions`,
`vacancies_by_recoils`, and per target element `vacancies_<El>`, `replacements_<El>`,
`recoils_at_rest_<El>`, `energy_absorbed_<El>`. Elements that appear in more than one layer are
numbered by atom index (`Si1`, `Si3`). `strata.output.tables.dpa_profile(res, fluence)` gives dpa.

## 3. Job files (TOML)

```toml
title = "As through an oxide"
notes = "optional"
[ion]
species = "As"
energy_keV = 150
angle_deg = 7
[simulation]
mode = "quick"          # quick | full | monolayer | ions-only
ions = 50000
seed = 1
# straggling = "srim" | "bohr" | "chu" | "yang" | "none";  stopping = "srim13" | "srim96"
# cascade_model = "srim" | "lin2023";  sputter_model = "srim" | "bca" | "displaced";  depth_bins = 100
[output]
formats = ["json", "csv", "report"]   # also srim, xlsx, hdf5, raw
fluence_cm2 = 1e15
[[target]]
name = "SiO2"
thickness = "50 nm"
density = 2.2
elements = [{element = "Si", fraction = 1}, {element = "O", fraction = 2}]
[[target]]
name = "Si"
thickness = "auto"
elements = [{element = "Si"}]          # optional per element: mass, Ed, El, Es (eV)
```

## 4. The summary JSON (`strata run --json`, `res.summary()`)

Lengths in Angstrom: `projected_range_A`, `projected_range_sem_A`, `straggling_A`, `skewness`,
`kurtosis`, `lateral_projected_range_A`, `lateral_straggling_A`, `radial_range_A`,
`radial_straggling_A`. `fractions`: `stopped`, `backscattered`, `transmitted` (0 to 1).
`damage`: `vacancies_per_ion`, `vacancies_by_ion`, `vacancies_by_recoils`, (full mode)
`replacements_per_ion`, `per_atom`. `sputtering`: `total_yield`, `per_atom`.
`energy_partition_percent`: ionisation, phonons, vacancies, backscattered, transmitted,
sputtered. `strata run --json` with a fluence adds `peak_concentration_cm3`,
`peak_concentration_depth_A` and `peak_dpa` (from Python: `strata.output.tables.summary_dict(res, fluence)`).
Also `ions`, `elapsed_s`, `ions_per_second`, `warnings`, and the job itself.

**Molecular ions** (`species = "N2"`, `"13CO2"` ...): `strata.run` returns a
`MolecularResults`. The JSON adds `molecule` (formula, mass, and per species `count`, `mass`,
`energy_keV`), `molecules`, `fragments` (per species: `projected_range_A`, `straggling_A`,
`fractions`, `vacancies_per_atom` ...) and `sibling_pairs`, keyed with an en dash (`"N–N"`,
`"13C–O"`): `pairs`, `mean_nm`, `median_nm`, `p10_nm`, `p90_nm`,
`mean_depth_difference_nm`, `mean_lateral_nm`, `fraction_within_nm` (`"2"`, `"5"`, `"10"`,
`"20"`). With a fluence (molecules/cm²): `peak_concentration_by_species` and `neighbours`
(`within_nm`, `nearest_is_sibling`, `within_nm_as_single_atoms`). The single-ion keys
describe the first species (`primary_species`); `damage` and `sputtering` are per molecule.
In Python: `res.parts[k]` is the full single-ion result for species k, `res.sibling_stats()`,
`res.neighbours(fluence)`, `res.profile("ions_N")`. Output folders add `pairs.csv` and
`fragments/<species>/`.

## 5. Profile columns (profiles.csv)

`depth_A`, `depth_nm`, then for each profile `<name> [unit]` and `<name>_err` (one standard
error): `ions [(atoms/cm3)/(atoms/cm2)]`, `ionization_by_ions [eV/(Angstrom ion)]`, ...,
`vacancies_by_ions [vacancies/(Angstrom ion)]`, per-element columns, and with a fluence
`ion_concentration [atoms/cm3]` and `dpa`. Multiply the `ions` column by the fluence for
atoms/cm³.

## 6. Batches and sweeps

A sweep is a job file plus:

```toml
[sweep]
"ion.energy_keV" = [10, 20, 50, 100]
"ion.species" = ["B", "P", "As"]
combine = "product"      # or "zip" to pair the lists
```

Any job path can be swept: `ion.angle_deg`, `simulation.ions`, `target.0.thickness`,
`target.1.elements.0.Ed`. `strata batch` writes one folder per run plus a summary table and
report; `--json` returns each run's `metrics` (`rp_nm`, `drp_nm`, `lat_nm`, `vac`, `sputter`,
`back_pct`, `trans_pct`, `peak_conc`, `peak_dpa`).

## 7. Materials and densities

Names the helper understands (densities in g/cm³; typical bulk values, thin films can be less
dense):

| Name | Formula | Density |
|---|---|---|
| si / silicon | Si | 2.3212 (SRIM default) |
| germanium | Ge | 5.35 (SRIM default) |
| diamond | C | 3.515 |
| graphite | C | 2.253 |
| sapphire / alumina | Al₂O₃ | 3.98 |
| quartz | SiO₂ | 2.65 |
| oxide / thermal oxide / fused silica / silica | SiO₂ | 2.20 |
| nitride / silicon nitride | Si₃N₄ | 3.17 |
| silicon carbide | SiC | 3.21 |
| gallium nitride | GaN | 6.15 |
| gallium arsenide | GaAs | 5.317 |
| indium phosphide | InP | 4.81 |
| aluminium nitride | AlN | 3.26 |
| zinc oxide | ZnO | 5.61 |
| rutile | TiO₂ | 4.23 |
| hafnia | HfO₂ | 9.68 |
| magnesium oxide | MgO | 3.58 |
| lithium niobate | LiNbO₃ | 4.65 |
| calcium fluoride | CaF₂ | 3.18 |
| pmma | C₅H₈O₂ | 1.18 |
| kapton | C₂₂H₁₀N₂O₅ | 1.42 |
| mylar | C₁₀H₈O₄ | 1.39 |
| water | H₂O | 1.00 |

Pure elements default to SRIM's density for that element. Note that plain `C` gets SRIM's
graphite-like 2.253, so write `diamond` for diamond.

## 8. Accuracy against SRIM-2013

STRATA was checked against 40 SRIM-2013 reference runs. In most cases, projected ranges,
straggling, lateral spread, vacancies (quick and full) and stopping agree to about 1%, within
the statistics. Known differences:
- sputtering yields 18 to 51% below SRIM's;
- replacement collisions 6 to 20% below SRIM's;
- H at 10 keV: Rp about 5% and lateral spread about 9% longer; H at 1 MeV: vacancies 6 to 8%
  lower; 5 keV He on W: backscattering about 12% higher;
- in quick mode, SRIM's phonon/ionisation split is not reproduced (SRIM double-counts).

STRATA, like SRIM, treats every target as amorphous with a sharp, static composition. It has no
channelling, no dose-dependent changes in the target, and no diffusion or annealing.
