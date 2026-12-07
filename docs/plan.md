# Development plan

Each phase ends with something usable.

| Phase | Content | Gate | Status |
|---|---|---|---|
| 0. Setup and references | Repo, SRIM reference batch kit, SR Module stopping spot-checks | Reference data back from SRIM | Done |
| 1. Engine and CLI | Stopping tables, ZBL magic-formula scattering, free-flight path, multilayer targets, quick K-P damage, all cores, SRIM-format/CSV/JSON output | Ranges match SRIM within statistics; measured speed-up | Done ([validation](validation.md)) |
| 2. Full physics | Full cascades, sputtering, every SRIM output file, damage options (SRIM-compatible, NRT, corrected F-C, arc-dpa), per-ion HDF5 data, molecular ions | Damage and sputter-yield agreement report | Cascades, sputtering, SRIM-compatible / Lin 2023 damage and molecular ions done; arc-dpa next |
| 3. Batches, reports, agents | Sweep files, XLSX with native charts, HTML/PDF reports, Python API, MCP server | - | Sweeps, batch and run reports (HTML, XLSX), Python API done; PDF and MCP server next |
| 4. GUI | Qt desktop app: live plots, periodic table, layer editor, run comparison, SIMS overlay | - | [Desktop app](gui.md) and [library](library.md) done: job editor with materials, live plots, results, batch tab, stopping powers, projects/experiments with notes, search and run comparison; periodic table and SIMS overlay next |
| 5. Release | Per-user Windows installer built on GitHub Actions, help guide/wiki, self-updates, beta testing | - | Releases published by CI and self-updates (git clone, GitHub releases, wheel folder) done |
| 6. Extras | Recipe planner, dynamic (TRIDYN-like) mode, beam realism, co-location analytics | - | |

## Physics fidelity

STRATA reproduces SRIM's published physics: the ZBL universal potential with the
Biersack-Haggmark "magic" scattering formula, SRIM-2013 electronic stopping with Bragg's rule,
TRIM's free-flight-path scheme, and SRIM's three damage modes with per-element Ed, El and Es.
Where SRIM's implementation details are not documented, the alternatives are exposed as options
and chosen by comparison with real SRIM runs.

SRIM is closed source, so agreement is statistical (within Monte Carlo uncertainty), not
bit-for-bit.
