# STRATA

**S**topping and **TRA**nsport of ions **T**hrough **A**morphous targets.

STRATA simulates ion implantation, ranges and radiation damage with the same physics as
SRIM/TRIM (binary collisions with the ZBL universal potential, SRIM-2013 electronic stopping,
TRIM's free-flight-path transport), but:

- uses **every CPU core**, with results that do not depend on how many cores you use;
- reads and writes SRIM's own files (`TRIM.IN`, `RANGE.txt`, `VACANCY.txt` ...) *and* modern
  formats (CSV, JSON, Excel with charts, HDF5);
- has a **desktop app** with live plots, a layer editor with common materials, batch runs and
  a stopping-power calculator (see [Desktop app](gui.md));
- has a **command line** and a **Python API** designed to be driven by scripts and AI agents;
- simulates **molecular ions** (`N2`, `13CO2`, `BF2` ...), tracking which atoms came from the
  same molecule (see [Molecular ions](molecules.md));
- runs **batches** (parameter sweeps) with automatic HTML reports and Excel summaries;
- comes with a growing **validation suite** against SRIM-2013.

!!! note "Status"
    STRATA is in early development. Ranges, damage and stopping agree with SRIM-2013 to about 1%
    in most of 40 reference cases; sputtering yields and some light-ion details still differ.
    See [Validation](validation.md).

## Thirty-second tour

```bash
strata new -i B -e 50 -t Si -o b50.toml      # describe the job
strata run b50.toml --fluence 1e15           # run it on all cores
```

```text
  Projected range      172.91 nm  (± 0.77 nm)
  Straggling           53.99 nm
  Lateral range        50.43 nm   radial 78.85 nm
  Vacancies per ion    334.96
  Peak concentration   8.466e+19 cm^-3 at 183.67 nm
```

A folder `b50_results/` now holds `summary.json`, `profiles.csv`, `results.xlsx` (with charts),
SRIM-format files in `srim/`, and the exact `job.toml` used.

Already have a SRIM setup? Run it directly:

```bash
strata run TRIM.IN --ions 100000
```
