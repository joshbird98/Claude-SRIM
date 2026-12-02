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
| `-f, --format LIST` | e.g. `srim,csv,json,xlsx,hdf5` |
| `--fluence F` | Fluence (ions/cm2): adds concentration and dpa |
| `--json` | Print the full summary as JSON on stdout |
| `-q, --quiet` | No progress messages |

## `strata new`

Create a job file without writing TOML by hand:

```bash
strata new -i N -e 10 -t "C:100nm:3.515" -n 50000 -o nv.toml
strata new -i As -e 150 -t "SiO2:50nm:2.32" -t "Si3N4:50nm:3.44" -t Si -o stack.toml
```

## `strata convert`

```bash
strata convert TRIM.IN -o job.toml     # SRIM input -> STRATA job
strata convert job.toml -o TRIM.IN     # STRATA job -> SRIM input
```

## `strata stopping`

A quick stopping-power table, like SRIM's "Stopping/Range Tables":

```bash
strata stopping B Si --emin 1 --emax 1000
strata stopping He SiO2 --density 2.32 --json
```

## `strata schema`

Prints the JSON Schema of a job, for editors, validation and AI agents.

## `strata info`

Version, CPU count and library versions.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | The job file is invalid or the simulation failed (message on stderr) |
| 2 | The command was used incorrectly |
