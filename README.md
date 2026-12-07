# STRATA

**S**topping and **TRA**nsport of ions **T**hrough **A**morphous targets: a modern,
multi-core reimplementation of the physics used by SRIM/TRIM, with a nicer interface,
batch runs with automatic reports, modern output formats and a command line that AI agents
can drive.

> Status: early development. The engine, desktop app, command line, batch runs and HTML/Excel
> reports work. Ranges, damage and stopping agree with SRIM-2013 to about 1% in most of 40
> reference cases (sputtering and some light-ion details differ; see
> [validation](docs/validation.md)). A Windows installer is next; see the [plan](docs/plan.md).

## Quick start

```bash
pip install -e ".[all]"
strata new -i B -e 50 -t Si -o b50.toml      # describe a job
strata run b50.toml --fluence 1e15           # run on all cores
strata run TRIM.IN                           # or run an existing SRIM input
strata new -i B,P -e 10,20,50,100 -t Si -o sweep.toml
strata batch sweep.toml                      # 8 runs, one combined report
strata run -h                                # every option
```

Molecular ions work like any other: `strata new -i 13CO2 -e 30 -t Si` follows every atom of the
molecule and reports per-species ranges, damage per molecule and how far apart the atoms of one
molecule end up (see [Molecular ions](docs/molecules.md)).

Updating: `strata update`, or the *Update now* button in the app (see
[Updating STRATA](docs/updating.md)).

On a computer without access to this repository, install from the wheel file instead; see
[Installing on another computer](docs/installing.md).

Results (HTML report, JSON summary, CSV profiles, Excel workbook with charts, SRIM-format text
files) go to `b50_results/`; a batch adds `batch_report.html` and `batch_summary.xlsx`. The help
guide is in [`docs/`](docs/index.md); build it with `mkdocs serve`.

## Desktop app

```bash
pip install -e ".[gui]"
strata shortcut      # once: adds STRATA to the Start menu, to search for and pin
strata-gui
```

It opens in about half a second, like a calculator: pick the ion and the target from a periodic
table (or type them, molecules included), and an estimate of the range updates as you type.
Press Run for the full calculation, then explore depth profiles and ion positions, run batches
and plot stopping powers. Every run is filed in a [library](docs/library.md) by project and
experiment, with notes, tags, search, and side-by-side comparison of what differs between runs.
See the [desktop app guide](docs/gui.md).

![The STRATA desktop app](docs/images/gui-estimate.png)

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
