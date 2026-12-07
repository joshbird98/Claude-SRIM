# Changelog

## 0.5.2 – 2026-12-07

- Fixed: after running a molecule with two or more of the same atom (CO2, N2, BF2 and so on) with
  a fluence set, the window froze for minutes, long enough for Windows to offer to close it. The
  "within 10 nm at your fluence" statistic searched a grid that, for a big run at more than
  about 5×10¹⁴ molecules/cm², compared every atom with every other one (40,000 atoms: over half
  a minute), and the window and the saving thread each worked it out twice. It now searches
  outwards through a finer grid and gives the same numbers in a few hundredths of a second,
  once per run, before the results are shown. Found from the crash records that 0.5.1 started
  keeping.

## 0.5.1 – 2026-12-07

- Fixed a crash, most likely while recording a performance report: the freeze watchdog briefly
  held on to the window's drawing code, and a painter that outlived its paint could crash Qt on
  Windows. The watchdog now only looks when the window is stuck, keeps nothing, and every
  picture ends its painting itself.
- Crashes leave a record. Each session keeps a log that is written as things happen; if STRATA
  crashes, or stops responding for six seconds, the place in the code where every part of it
  was is added to that log, and the next start says where the file is. While recording, the
  performance report is saved every minute, and it includes the log.
- Recording a report slows STRATA down less (it samples every 10 ms instead of 4, and keeps
  far less in memory), and the chart library loads after the first estimate instead of
  during it.
- `ions.csv` and `sputtered.csv` are written in less than half the time (the same bytes as
  before), which also keeps the window livelier while a batch saves its runs.
- Boron nitride (hexagonal and cubic) is in the list of materials.

## 0.5.0 – 2026-12-07

- **No more hanging after a run.** The results appear the moment the last ion is done; the
  files are written afterwards, in the background, while you look at the results or start the
  next run. Before, every file was written first, and big runs could leave the window "Not
  responding" for seconds.
- **Smoother while running.** Live updates redraw only what changed and slow down for big
  runs; the chart library loads in the background at start-up; the app's own long-lived
  objects are kept out of Python's garbage collector, which used to pause everything for a
  tenth of a second or more at a time.
- **Performance reports.** *Help › Record a performance report…* (or `strata gui --profile`)
  writes a text file of how long start-up and each step took and where the window froze, to
  send when something is slow. Freezes of half a second or more are noted on the Log page.
- **Easier to find your way.** The pages are down the left edge with icons; the result tabs,
  buttons and the setup bar's own buttons look clickable; the ion box shows the ion as a
  periodic-table cell with its name, the target box a cross-section of the layers, and the
  estimate a picture of the ion distribution.
- `results.xlsx` lists the first 50,000 ions (all of them are in `ions.csv`): writing 200,000
  rows into Excel took several seconds.
- Fixed: the first estimate could fail to appear until the setup was changed; the Results page
  could draw its parts on top of each other in a short window; the start-up estimate's chart
  froze the window while the chart library loaded.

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
