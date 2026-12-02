# STRATA

**S**topping and **TRA**nsport of ions **T**hrough **A**morphous targets.

STRATA simulates ion implantation, ranges and radiation damage with the same physics as
SRIM/TRIM (binary collisions with the ZBL universal potential, SRIM-2013 electronic stopping,
TRIM's free-flight-path transport), but:

- uses **every CPU core**, with results that do not depend on how many cores you use;
- reads and writes SRIM's own files (`TRIM.IN`, `RANGE.txt`, `VACANCY.txt` ...) *and* modern
  formats (CSV, JSON, Excel with charts, HDF5);
- has a **command line** and a **Python API** designed to be driven by scripts and AI agents;
- comes with a growing **validation suite** against SRIM-2013.

!!! note "Status"
    STRATA is in early development. Ranges and quick (Kinchin-Pease) damage are working and
    validated; full-cascade damage and sputtering are being calibrated against SRIM reference
    runs. See [Validation](validation.md).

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
