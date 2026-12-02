# STRATA

**S**topping and **TRA**nsport of ions **T**hrough **A**morphous targets: a modern,
multi-core reimplementation of the physics used by SRIM/TRIM, with a nicer interface,
batch runs with automatic reports, modern output formats and a command line that AI agents
can drive.

> Status: early development. The first milestone is a validated physics engine with a
> command-line interface. See the [plan](docs/plan.md).

## What is here so far

- [`srim_reference/`](srim_reference/README.md): a kit that runs a test matrix through your own
  SRIM-2013 installation in batch mode, to produce reference data for validation.

## Licence and credits

STRATA's code is MIT-licensed (see `LICENSE`). It reimplements physics published by
J. F. Ziegler, J. P. Biersack and co-workers (the ZBL universal potential, TRIM's transport
algorithm and the SRIM stopping powers). STRATA is not affiliated with or endorsed by SRIM.org.

Electronic stopping tables derived from SRIM-2013 are subject to SRIM's terms: free for personal,
non-commercial, experimental use, with commercial use requiring a licence from SRIM.org. See
[`NOTICE.md`](NOTICE.md).
