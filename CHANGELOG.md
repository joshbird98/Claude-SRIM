# Changelog

## 0.6.1 – 2026-12-08

- **Fixed: isotope-labelled molecules such as `52Cr16O` were read as `52Cr` × 16 + O.** A number
  between two elements was always taken as a count, so ⁵²Cr¹⁶O became a 17-atom molecule whose
  sixteen Cr atoms shared the energy: at 30 keV each got 1.8 keV, which gave a projected range of
  2.8 nm instead of 14 nm, a sputtering yield of 43 instead of 6, and peak concentrations and
  dpa many times too high. A number of two or more digits between two elements is now the second
  one's mass number when it has a stable isotope of that mass (`52Cr16O`, `28Si16O`, `13C14N`,
  `12C13C`); one-digit numbers and the rest stay counts (`C2H4`, `B10H14`). Runs of such formulas
  made with earlier versions should be run again.
- The Batch page lists how it reads each molecule of an ion list (`52Cr16O = 52Cr + 16O (67.94 u)`),
  as the ion box already did for the setup.

## 0.6.0 – 2026-12-07

- **Batches write each run's files while the next run simulates**, so a batch takes little
  longer than its simulations (on a 4-core laptop, writing took about as long as simulating).
  After the last run the batch page says what it is still writing instead of standing at 100 %.
  Quitting during a batch stops it after the run in progress and still writes every finished
  run; quitting during a run waits for its files too.
- **STRATA checks a run before it starts** and says what to change:
  - memory: a run that will not fit in the computer's memory is refused (100 million ions need
    about 13 GB), and the app asks before one that would take most of it, instead of running out
    part-way, which could freeze the computer or crash with nothing saved;
  - the physics' range: at least 10 eV per atom (SRIM's own limit; for a molecule, each atom's
    share) and at most 1 GeV per nucleon, where the stopping tables end;
  - molecules of up to 100 atoms, targets of up to 1000 layers;
  - settings that broke the engine or gave nonsense: a negative recoil final energy (crashed),
    seeds beyond 2⁶³−1 (crashed), an ion final energy above the ion's energy, a replacement
    energy above 1000 eV (stopped every ion at its first collision), more than 10,000 depth
    intervals, fluences above 10²⁰ /cm²; values given on the command line (`--ions -5`) are
    checked as well;
  - ion names: `p` is refused as ambiguous (proton or phosphorus: it used to mean phosphorus),
    charges are explained (`Si-`, `N2+`: leave them out, as in SRIM), `proton`, `alpha`,
    `deuteron` and `triton` work, and `co2` suggests `CO2`.
- **Warnings where a fluence breaks the static picture**: when the implanted atoms reach more
  than 10 % of the target's atoms at the peak, or sputtering at that fluence would remove a
  good part of the implanted layer.
- **Targets of many layers are fast**: 1000 layers took a minute and 4.7 GB to prepare and two
  minutes to save; now half a second, 0.4 GB and a few seconds. Their profiles are drawn per
  element instead of one line per layer.
- **Less memory**: quick and ions-only runs no longer reserve full-cascade buffers (about 40 MB
  per thread), and live updates of big runs use a sample of the finished ions instead of
  copying them all several times a second.
- **Big molecules**: the distances between atoms of one molecule are worked out once per run,
  vectorised, from at most two million pairs. For 10,000 C₆₀ molecules that is 0.2 s and
  0.4 GB, where each of the several times the window and the files asked took 1.2 s and 0.9 GB.
  `pairs.csv` lists every sibling distance for molecules of up to 10 atoms (C₆₀'s 1770 columns
  made saving a run of 5,000 molecules take 30 s; it now takes 3 s), and the range statistics are
  worked out in the run's thread before the results are shown.
- Fixed: a library run whose information file was damaged (cut short, or edited by hand) could
  stop the whole Library page from opening. Library folder names are kept short so that every
  file stays within Windows' 260-character path limit, even in a OneDrive folder.
- Fixed: a molecule stopped before its first atom finished reported "the run failed"; opening a
  job file with values STRATA cannot use now says which, instead of quietly rounding them.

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
