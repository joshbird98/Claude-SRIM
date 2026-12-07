# Changelog

## 0.3.0 – 2026-12-07

- **Molecular ions.** Type a molecule as the ion: `N2`, `15N2`, `13CO2`, `BF2`, `CN`, `C2N3`.
  Each atom gets its share of the energy by mass, and STRATA follows them all from the same
  impact point: ranges and profiles for each kind of atom, damage per molecule, the distance
  between atoms of the same molecule, and how many atoms have a close neighbour at your
  fluence. See *Molecular ions* in the help.
- **Updates from inside STRATA.** `strata update` checks and installs with one Y/n; the
  desktop app shows a bar with *Update now*, then *Restart now*. Interactive commands check
  once a day. Works for git clones, GitHub releases and a folder of wheels. See *Updating
  STRATA* in the help.
- `strata convert` writes one TRIM.IN per atom type for a molecule; `strata stopping` says
  which atoms to look up instead.
- Fixed: in `strata new` sweeps, a last layer given as `auto` was fixed at the first run's
  thickness.

## 0.2.0 – 2026-12-03

- Install anywhere from a single wheel file, with the help guide inside it.
- The library: runs filed by project and experiment, with notes, tags, search and
  side-by-side comparison.
- `strata shortcut`: STRATA in the Start menu, with its own icon.
- A Claude skill that installs and runs STRATA for implant questions.
- The desktop app, batch runs with HTML reports, and Python 3.10 support.

## 0.1.0 – 2026-12-02

- First version: the engine (SRIM-2013 physics on all cores), outputs, command line and
  validation against SRIM-2013.
