# Changelog

## 0.4.0 – 2026-12-07

- **A simpler, faster desktop app.** The window opens in about half a second. A setup bar
  along the top reads as a sentence, *ion* at *energy* into *target*, with Run beside it;
  everything else is in a *More settings* panel (F9) that stays out of the way until you
  need it. Ctrl+1 to Ctrl+5 switch between Results, Batch, Stopping powers, Library and Log.
- **Periodic tables for the ion and the target.** Click the ion box to pick an element, an
  isotope (right-click) or a recent ion, or just type (`B`, `10B`, `N2`, `13CO2`). The target
  box edits the layers: common materials, a periodic table that types the formula for you,
  density and thickness, and *+ Layer on top* for a cap.
- **A live estimate.** A quick run of 2,000 ions shows the range and straggling as you change
  the setup, in a fraction of a second; Run does the full calculation. If you change the
  setup after a run, a bar says that the results no longer match it.
- `D` and `T` work for deuterium and tritium.
- Fixed: run titles dropped the isotope (`10B` was filed as *B 20 keV -> Si*); long numbers
  such as 10000 keV were cut off in some boxes; the library's last column heading was
  clipped.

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
