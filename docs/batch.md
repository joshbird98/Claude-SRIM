# Batch runs and reports

Every run writes an HTML report (`report.html`) next to its other outputs. A batch runs
many jobs in one go (an energy series, several ions, a range of angles or layer
thicknesses) and adds a combined report and spreadsheet.

## A sweep in one line

```bash
strata new -i B,P,As -e 5,10,20,50,100,200 -t Si -n 20000 -o dopants.toml
strata batch dopants.toml
```

That is 18 runs (3 ions x 6 energies). When it finishes, open
`dopants_batch/batch_report.html`.

## Sweep files

A sweep is an ordinary [job file](job-files.md) with a `[sweep]` table that lists the values
to try:

```toml
[ion]
species = "B"
energy_keV = 50

[[target]]
name = "Si"
thickness = "auto"          # sized for each run so the ions always stop inside
elements = [{element = "Si"}]

[simulation]
ions = 20000

[sweep]
"ion.energy_keV" = [10, 20, 50, 100, 200]
"ion.species" = ["B", "P"]
combine = "product"         # every combination (default); "zip" pairs the lists
name = "B and P implants"   # optional title for the report
```

Parameter names are paths into the job file:

| Path | What it changes |
|---|---|
| `ion.energy_keV`, `ion.angle_deg`, `ion.species`, `ion.mass` | The ion (`ion.species` can list molecules, e.g. `["N2", "CN2", "C2N3"]`; batches with molecules gain a *Median sibling distance* metric) |
| `target.0.thickness`, `target.1.density` | A layer (counting from 0 at the surface) |
| `target.0.elements.1.Ed` | One element's damage energy in a layer |
| `simulation.ions`, `simulation.mode`, `simulation.seed` | Simulation settings |

With `combine = "zip"`, the lists must have the same length and are taken in step, e.g.
energies paired with tilt angles.

`thickness = "auto"` (allowed for the last layer) makes the layer about three times the
ion's slowing-down path, so each run of an energy series gets a target that fits it and
keeps good depth resolution.

## Running a batch

```bash
strata batch dopants.toml                 # one sweep file
strata batch a.toml b.toml TRIM.IN        # several jobs, one run each (or their sweeps)
strata batch dopants.toml -n 5000 -o quick_look
```

| Option | Meaning |
|---|---|
| `-o, --out DIR` | Batch folder (default: `<file>_batch`) |
| `-n, --ions N` | Ions per run, overriding the files |
| `-j, --threads N` | Threads per run (default: all cores) |
| `-s, --seed N` | Seed for every run |
| `-f, --format LIST` | Outputs written for each run (default `json,csv,srim,report`) |
| `--fluence F` | Adds peak concentration and peak dpa to every run |
| `--json` | Print the batch summary as JSON (for scripts and AI agents) |

Runs go one after another, each using every core.

Each run's files are written in the background while the next run simulates, so a batch
takes little longer than its simulations. After the last run the desktop app says what it is
still writing (the last run's files, then the summary and report); quitting during a batch
stops it after the run in progress and still writes every finished run.

## Filing batches in the library

`strata batch sweep.toml -p PROJECT -e EXPERIMENT` (or *Run batch* in the desktop app) puts the
whole batch in the [library](library.md) as one item, with each run reopenable on its own.

## What a batch writes

```
dopants_batch/
  batch_report.html     charts of every result against the swept parameter, overlaid ion profiles, run table
  batch_summary.xlsx    run table, chart data and native Excel charts, ion profiles of every run
  batch_summary.csv     one row per run
  batch_summary.json    the same, for scripts
  runs/
    001_5keV_B/         the usual outputs of each run, including its own report.html
    002_5keV_P/
    ...
```

The batch report puts the first numeric parameter on the x axis (logarithmic when it spans
more than a factor of 20) and draws one line per value of the other parameter. The run
table links to each run's own report.

## The single-run report

`report.html` shows the projected range, straggling, lateral spread, vacancies, sputtering
and backscattering; depth profiles of the implanted ions, damage and deposited energy (with
layer boundaries marked); where the ion's energy went; the target and the settings used; and
links to the other files in the folder. With a fluence it shows concentration (atoms/cm³)
and dpa instead of per-ion values.

The reports are single HTML files that work offline: email them, or open them from any
folder. Hover over a chart to read values; every number is also in the CSV and Excel files.

## From Python

```python
import strata
batch = strata.run_batch("dopants.toml", "dopants_batch")
for r in batch.runs:
    print(r["params"], r["metrics"]["rp_nm"], r["metrics"]["vac"])
```
