# Command line

Run `strata --help` or `strata COMMAND --help` for the built-in help.

## `strata run`

```bash
strata run JOB [options]
```

`JOB` is a `.toml`/`.json` job file or a SRIM `TRIM.IN` file.

| Option | Meaning |
|---|---|
| `-n, --ions N` | Override the number of ions |
| `-j, --threads N` | Threads (default: all cores) |
| `-s, --seed N` | Random seed |
| `-m, --mode MODE` | `quick`, `full`, `monolayer`, `ions-only` |
| `-o, --out DIR` | Output folder |
| `-f, --format LIST` | Any of `srim,csv,json,xlsx,hdf5,report` (default: all but `hdf5`) |
| `--fluence F` | Fluence (ions/cm2): adds concentration and dpa |
| `--json` | Print the full summary as JSON on stdout |
| `-q, --quiet` | No progress messages |

## `strata new`

Create a job file without writing TOML by hand:

```bash
strata new -i N -e 10 -t "C:100nm:3.515" -n 50000 -o nv.toml
strata new -i As -e 150 -t "SiO2:50nm:2.32" -t "Si3N4:50nm:3.44" -t Si -o stack.toml
strata new -i B,P -e 10,20,50,100 -t Si -o sweep.toml      # comma lists make a sweep file
strata new -i N2,CN2,C2N3 -e 5,10,20 -t "C::3.515" -o molecules.toml   # molecules too
```

The ion can be a molecule (`N2`, `13CO2`, `BF2`); see [Molecular ions](molecules.md).

Without a thickness the target is made thick enough to stop the ion; in a sweep the last
layer gets `thickness = "auto"` so it is sized for each run.

## `strata batch`

Runs a sweep file or several job files and writes a combined report and spreadsheet:

```bash
strata batch sweep.toml
strata batch a.toml b.toml TRIM.IN -o comparison
```

Options: `-o/--out`, `-n/--ions`, `-j/--threads`, `-s/--seed`, `-f/--format`, `--fluence`,
`--json`, `-q/--quiet`. See [Batch runs and reports](batch.md).

## `strata convert`

```bash
strata convert TRIM.IN -o job.toml     # SRIM input -> STRATA job
strata convert job.toml -o TRIM.IN     # STRATA job -> SRIM input
```

SRIM has no molecular ions, so a molecule becomes one TRIM.IN per atom type, each at its share
of the energy (`TRIM_13C.IN` and `TRIM_O.IN` for 13CO2).

## `strata stopping`

A quick stopping-power table, like SRIM's "Stopping/Range Tables":

```bash
strata stopping B Si --emin 1 --emax 1000
strata stopping He SiO2 --density 2.32 --json
```

Stopping powers belong to single atoms. Asked for a molecule, `strata stopping` says which
atoms to look up and at what energy.

## `strata schema`

Prints the JSON Schema of a job, for editors, validation and AI agents. `strata schema --batch`
prints the schema of a batch file (a job with a `[sweep]` table).

## `strata library`

Finds, annotates and organises the runs in the [library](library.md): `list`, `projects`,
`show`, `note`, `new`, `import` and `path`. `strata run` and `strata batch` take
`-p/--project` and `-e/--experiment` (plus `--notes`, and `--tag` for runs) to file their
results there.

## `strata gui`

Opens the [desktop app](gui.md), optionally with a job file: `strata gui b50.toml`. It needs the
GUI packages (`pip install -e ".[gui]"`). `strata-gui` does the same without a console window.
With `--profile` it records a [performance report](gui.md#if-it-is-slow-a-performance-report)
while you use it and prints where the report went when you close it.

## `strata shortcut`

Adds STRATA to the Windows Start menu (with `--desktop`, to the desktop too), so Windows Search
finds it and it can be pinned to the taskbar. On Linux it adds an applications-menu entry.
`--remove` takes the shortcuts away.

## `strata info`

Version, CPU count and library versions.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | The job file is invalid or the simulation failed (message on stderr) |
| 2 | The command was used incorrectly |
