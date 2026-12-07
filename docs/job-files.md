# Job files

A job file describes one simulation. It can be TOML (easiest to edit), JSON, or a SRIM
`TRIM.IN` file. `strata schema` prints the full JSON Schema.

## Example

```toml
title = "As implant through an oxide/nitride stack"
notes = "Checks the dose that reaches the silicon"   # optional, kept with the results
tags = ["stack", "As"]                               # optional

[ion]
species = "As"          # symbol, name, isotope ("Si-28", "28Si") or molecule ("N2", "13CO2")
energy_keV = 150
angle_deg = 7           # from the surface normal

[simulation]
mode = "quick"          # quick | full | monolayer | ions-only
ions = 50000
seed = 1
threads = 0             # 0 = all cores

[output]
formats = ["srim", "csv", "json", "xlsx"]
fluence_cm2 = 1e15      # optional: adds concentration and dpa profiles

[[target]]
name = "SiO2"
thickness = "50 nm"
density = 2.32
elements = [{element = "Si", fraction = 1}, {element = "O", fraction = 2}]

[[target]]
name = "Si3N4"
thickness = "50 nm"
density = 3.44
elements = [{element = "Si", fraction = 3}, {element = "N", fraction = 4}]

[[target]]
name = "Si"
thickness = "500 nm"
elements = [{element = "Si"}]      # density defaults to SRIM's value for pure elements
```

Layers are listed from the surface downwards.

## Reference

### `[ion]`

| Key | Meaning | Default |
|---|---|---|
| `species` | Ion symbol, name or isotope, or a molecule such as `N2`, `BF2` or `13CO2` ([Molecular ions](molecules.md)) | required |
| `energy_keV` | Kinetic energy (keV) | required |
| `angle_deg` | Angle from the surface normal (0-89.9) | 0 |
| `mass` | Mass (amu); not allowed for molecules, whose atoms keep their own masses | most abundant isotope (SRIM's convention) |

### `[[target]]` (one block per layer)

| Key | Meaning | Default |
|---|---|---|
| `name` | Label | formula |
| `thickness` | Number in Angstrom, a string with units (`"200 nm"`, `"2 um"`), or `"auto"` for the last layer (about three times the ion's slowing-down path) | required |
| `density` | g/cm3 | SRIM default for pure elements; required for compounds |
| `elements` | List of `{element, fraction, mass, Ed, El, Es}` | required |
| `compound_correction` | Multiplier on Bragg's-rule electronic stopping | 1 |

Per-element damage energies follow SRIM's meaning: `Ed` displacement energy, `El` lattice
binding energy, `Es` surface binding energy (eV). Defaults are SRIM's element defaults
(`Es` = heat of sublimation).

### `[simulation]`

| Key | Meaning | Default |
|---|---|---|
| `mode` | `quick`, `full`, `monolayer`, `ions-only` | `quick` |
| `ions` | Number of ion histories (STRATA first checks that the run fits in the computer's memory) | 10000 |
| `seed` | Random seed, 0 to 2⁶³−1; the same seed gives the same results | 1 |
| `threads` | CPU threads, 0 = all (at most four per core are used) | 0 |
| `flight_path` | `srim`, `trim85`, `poisson`, `monolayer` | `srim` |
| `tmin_eV` | Minimum energy transfer that sets the free flight path (up to 1000) | 1 |
| `straggling` | Electronic energy-loss straggling: `srim`, `none`, `bohr`, `chu`, `yang` | `srim` |
| `cascade_model` | Full-cascade rules: `srim` (as SRIM-2013) or `lin2023` (final and replacement energies = Ed) | `srim` |
| `replacement_energy_eV` | Override the replacement energy (0 to 1000 eV) | from `cascade_model` |
| `sputter_model` | Which struck atoms can be sputtered: `srim`, `bca`, `displaced` (see [Physics](physics.md)) | `srim` |
| `stopping` | `srim13` or `srim96` electronic stopping tables | `srim13` |
| `ion_final_energy_eV` / `recoil_final_energy_eV` | Energy below which particles stop (above 0; the ion's must be below its own energy) | 1 (recoils: Ed with `lin2023`) |
| `depth_bins` | Number of depth intervals in the profiles (10 to 10,000) | 100 |
| `nrt_ed` | Kinchin-Pease threshold: per element, or the compound average | `element` |

### `[output]`

| Key | Meaning | Default |
|---|---|---|
| `directory` | Output folder | `<jobname>_results` |
| `formats` | Any of `srim`, `csv`, `json`, `xlsx`, `hdf5`, `report`, `raw` | srim, csv, json, xlsx, report |
| `fluence_cm2` | Fluence for concentration/dpa conversion (up to 10²⁰ /cm²) | none |
| `project`, `experiment` | File the results in the [library](library.md) instead of `directory` | none |

### Top-level keys

| Key | Meaning | Default |
|---|---|---|
| `title` | A name for the run | `"<ion> <energy> keV -> <layers>"` |
| `notes` | Free text: what the run is for; kept with the results and searchable in the library | empty |
| `tags` | Labels for finding the run in the library | none |
