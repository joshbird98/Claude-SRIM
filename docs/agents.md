# For scripts and AI agents

STRATA is built to be driven by other programs, including AI agents such as Claude.

## Principles

- **One command, one JSON answer.** `strata run JOB --json -q` prints a single JSON document
  on stdout and nothing else. Progress and messages go to stderr.
- **Schema first.** `strata schema` prints the JSON Schema for job files. Validate a job
  before running it, or generate jobs from it.
- **Deterministic.** The same job and seed give identical results on any machine and any
  number of threads.
- **Clear failures.** Exit code 1 means the job was invalid or the run failed, with a
  human-readable reason on stderr.

## Typical agent workflow

```bash
strata schema > job.schema.json
strata new -i P -e 80 -t Si -n 20000 -o p80.toml
strata run p80.toml --json -q -f json,csv > p80.json
```

Then read `projected_range_A`, `straggling_A`, `damage.vacancies_per_ion` and so on from
`p80.json`. Depth profiles are in `<output_directory>/profiles.csv`.

## Python API

```python
import strata
res = strata.run("p80.toml")           # also accepts dicts, Job objects and TRIM.IN files
s = res.summary()
ions = res.profile("ions")             # .values, .error, .unit
```

## Molecular ions

A molecule is just another `species` (`"N2"`, `"13CO2"`, `"BF2"`). The JSON then has a
`molecule` entry (formula, mass, and each species' count and energy), `fragments` (statistics
per species), `sibling_pairs` (distances between atoms of the same molecule, keyed like
`"13C–O"` with an en dash) and, with a fluence, `peak_concentration_by_species` and
`neighbours`. The single-ion keys (`projected_range_A` and so on) describe the first species
of the formula, named in `primary_species`, and `damage`/`sputtering` are per molecule. Check
for the `molecule` key before reading a result as a single ion. See
[Molecular ions](molecules.md).

## Sweeps and batches

A sweep is a job file with a `[sweep]` table (`strata schema --batch` gives its schema).
`strata batch FILE --json -q` runs it and prints one JSON document: the swept parameters and,
for every run, its parameters, `metrics` (`rp_nm`, `drp_nm`, `lat_nm`, `vac`, `sputter`,
`back_pct`, `trans_pct`, and with a fluence `peak_conc`, `peak_dpa`), ion count, run time and
output folder.

```bash
strata new -i B,P -e 10,20,50,100 -t Si -n 20000 -o sweep.toml
strata batch sweep.toml --json -q -f json,csv > sweep.json
```

From Python: `strata.run_batch("sweep.toml", "out")` returns the same data
(`batch.runs`).

## Filing runs in the library

Give runs a project and experiment and they land in the shared [library](library.md), where
the person using the desktop app will find them, with your notes:

```bash
strata run p80.toml -p "Dopants" -e "Agent checks" --notes "P 80 keV for the contact implant" --json -q
strata library list -p "Dopants" --json          # find earlier runs and their key results
strata library note 2026-12-03_1142 "Matches the SIMS within 3 nm" --append --tag checked
```

The JSON from `strata run` then has a `library` entry (project, experiment, id) and the
`output_directory` of the run's folder.

## A skill for Claude

`tools/claude-skill/` holds a Claude skill, *strata-ion-implant*. It bundles a STRATA wheel,
instructions and a helper script, so any Claude chat can install STRATA and answer implant
questions with real simulations: depth, straggling, energy for a target depth, mask
thickness, damage, stopping powers. `python tools/claude-skill/build.py` builds
`dist/strata-ion-implant.skill` from the current code. CI also builds it on every push (the
*claude-skill* artifact). Add the file as a skill in Claude, and rebuild it when STRATA
changes.
