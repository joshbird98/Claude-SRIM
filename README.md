# STRATA

**S**topping and **TRA**nsport of ions **T**hrough **A**morphous targets: a modern,
multi-core reimplementation of the physics used by SRIM/TRIM, with a nicer interface,
batch runs with automatic reports, modern output formats and a command line that AI agents
can drive.

> Status: early development. The physics engine and command line work; ranges and quick
> (Kinchin-Pease) damage are validated against SRIM-2013, while full cascades and sputtering
> are being calibrated. See [validation](docs/validation.md) and the [plan](docs/plan.md).

## Quick start

```bash
pip install -e ".[all]"
strata new -i B -e 50 -t Si -o b50.toml      # describe a job
strata run b50.toml --fluence 1e15           # run on all cores
strata run TRIM.IN                           # or run an existing SRIM input
```

Results (JSON summary, CSV profiles, Excel workbook with charts, SRIM-format text files) go to
`b50_results/`. The help guide is in [`docs/`](docs/index.md); build it with `mkdocs serve`.

## What is here

- `src/strata/`: the engine (Numba kernel, physics, job model, outputs, CLI)
- `tests/`: automated tests, including a SRIM-2013 regression check
- `validation/`: benchmarks against SRIM-2013
- [`srim_reference/`](srim_reference/README.md): a kit that runs a test matrix through your own
  SRIM-2013 installation in batch mode, to produce reference data for validation
- `docs/`: the help guide/wiki (MkDocs)

## Licence and credits

STRATA's code is MIT-licensed (see `LICENSE`). It reimplements physics published by
J. F. Ziegler, J. P. Biersack and co-workers (the ZBL universal potential, TRIM's transport
algorithm and the SRIM stopping powers). STRATA is not affiliated with or endorsed by SRIM.org.

Electronic stopping tables derived from SRIM-2013 are subject to SRIM's terms: free for personal,
non-commercial, experimental use, with commercial use requiring a licence from SRIM.org. See
[`NOTICE.md`](NOTICE.md).
