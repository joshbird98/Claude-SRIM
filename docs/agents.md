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

## Sweeps

Until the batch engine arrives (phase 3), a parameter sweep is a short loop:

```python
import strata
base = strata.io.load_job("p80.toml")
for e in [20, 40, 80, 160]:
    job = base.model_copy(update={"ion": base.ion.model_copy(update={"energy_keV": e})})
    print(e, strata.run(job).summary()["projected_range_A"])
```
