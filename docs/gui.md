# Desktop app

STRATA has a desktop app for setting up runs, watching them and looking at the results. It
uses the same engine as the command line and writes the same files, so you can mix the two:
open a job file you wrote by hand, or save one from the app and run it later with
`strata run` or `strata batch`.

![The STRATA window after a full-cascade run of P into SiO2 on Si](images/gui-summary.png)

## Install and start

The app needs two extra packages (PySide6 for the window, pyqtgraph for the charts). In the
STRATA folder:

```bash
pip install -e ".[gui]"
```

Then start it with either of these:

```bash
strata-gui                 # no console window
strata gui my_job.toml     # from a terminal, optionally opening a job
```

To start it like any other program, add it to the Start menu once:

```bash
strata shortcut              # add --desktop for a desktop icon too
```

Then press the Windows key and type *STRATA*. Right-click it and choose *Pin to taskbar* (or
*Pin to Start*) to keep it there. The shortcut has the STRATA icon, and the open window and the
pinned icon share one taskbar button. Run `strata shortcut` again if you reinstall or move
Python, and `strata shortcut --remove` to take it away. **Help › Add STRATA to the Start menu**
in the app does the same. (A proper installer is planned; see the [plan](plan.md).)

The first run after installing compiles the simulation engine, which takes about a minute.
The app starts this in the background as soon as it opens, so it is usually done by the time
you press Run. After that the compiled engine is cached.

## Setting up a run

The panel on the left holds everything that defines a run. It is saved with **File › Save**
as an ordinary [job file](job-files.md) (TOML or JSON), and the app reopens where you left
off.

**This run** says where the run belongs in the [library](library.md): a project and an
experiment (pick one, or type a new name), an optional title, notes on what the run is for, and
tags. Every run is then filed automatically, so you never have to think about folders or file
names.

**Ion.** Type a symbol, a name or an isotope (`B`, `boron`, `Si-28`, `28Si`); the line under
it confirms what STRATA understood and which mass it will use. Leave *Mass* at *default* for
the most abundant isotope (or the isotope you named).

A molecule works too: `N2`, `15N2`, `13CO2`, `BF2`, `C2N3`. The line under the box then shows
each atom's share of the energy (*"Molecule: 13C + 2 O (44.99 u): 13C 8.67 keV, O 10.66 keV
each"*), and *Mass* is greyed out because every atom keeps its own. See
[Molecular ions](molecules.md) for how molecules are simulated.

**Target.** Layers are listed from the surface down. Click a cell to edit it:

- *Thickness* takes units (`200 nm`, `1.5 um`, `5000 A`). The last layer can be `auto`, which
  makes it thick enough to stop the ion (three times its path length), worked out again for
  every run of a batch.
- *Density* in g/cm³. A grey value is the element's default (SRIM's value); type a number to
  change it. Compounds need a density.
- *Composition* is a chemical formula: `Si`, `SiO2`, `Al2O3`, or `28Si` for an isotope.
- **Material ▾** sets the selected layer to a common material with a typical density
  (silicon, diamond, sapphire, oxides, nitrides, metals, polymers). Check the density for your
  own samples: deposited films are often less dense than bulk crystals.

The table below the layers shows the elements of the selected layer. Grey values are defaults;
type a value to set the mass or the displacement (Ed), lattice binding (El) or surface binding
(Es) energy, and clear the cell to go back to the default.

**Simulation.** *Calculation* chooses between the same modes as SRIM (see
[Getting started](getting-started.md#choosing-a-calculation-mode)). *Threads* defaults to all
the cores. The same *Seed* and settings always give the same result. *Advanced physics
settings* holds the options described in [Job files](job-files.md); hover over any of them for
an explanation.

**Output.** Give a *Fluence* to get concentrations (atoms/cm³) and dpa as well as per-ion
profiles. With *Save every run in the library* ticked, each run is filed in its own folder
(named after the date and the run, never overwriting an earlier one) with the formats ticked
below. If you untick it, **Save to library** files the last run later, and
**File › Export results to a folder…** writes the files anywhere you like.

## Running

Press **Run** (F5). The Summary tab updates as the ions finish: range statistics, damage and
the ion distribution build up live, and the status bar shows the speed and the time left.
**Stop** (Shift+F5) ends the run early and keeps the ions finished so far.

When the run finishes:

- **Summary** shows the key numbers, any warnings, the full statistics and where the ion's
  energy went (ionisation, phonons, displacements, backscattering and so on).
- **Depth profiles** plots the ion distribution, vacancies, replacements, recoils at rest,
  dpa and energy loss against depth, with the layer boundaries marked. Tick *Log scale* for
  tails, or *Statistical error* to shade one standard error of the Monte Carlo estimate.
- **Ion positions** shows where each ion stopped, from the side or along the beam.
- **Open report** opens the run's [HTML report](batch.md#the-single-run-report) in your browser, and
  **Open results folder** the folder with all the files.

![Vacancy profiles of the same run, per element and in total](images/gui-profiles.png)

For a molecule the Summary shows the range of each kind of atom, damage per molecule and the
typical distance between atoms of the same molecule, and with a fluence set, how many atoms
have a neighbour of the same kind within 10 nm (and how many would if the same dose arrived as
single atoms). *Depth profiles* gains a profile for each kind of atom and a
*Distances between atoms of one molecule* view, and *Ion positions* colours the atoms by kind.

![N2 at 10 keV into diamond: the range of N, damage per molecule, and how far apart the two N atoms of each molecule end up](images/gui-molecule.png)

### Working with charts

Hover over a chart to read the values at that depth. Drag to pan and scroll to zoom
(right-click and *View All*, or *Reset zoom* in the ⋯ menu, to go back). The ⋯ menu at the top
right of each chart can show the numbers as a table, copy them (they paste straight into
Excel or Origin), save them as CSV, or copy and save the chart as a PNG or SVG image. Any table
in the app can be copied with Ctrl+C.

## The library

The **Library** tab lists every run and batch, filed by project and experiment, with their
notes and key results. Search it, reopen any run with all its plots, load an old setup to run
it again, move and rename things, and select several runs to compare them: their profiles are
overlaid and a table shows exactly which settings differ. See [The library](library.md).

![The Library tab](images/gui-library.png)

## Batch runs

The **Batch** tab runs the job on the left once for every combination of the values you list,
for example several energies and ions. Pick a parameter (or type a path into the job, as
described in [Batch runs](batch.md)), type the values separated by commas and press
**Run batch**. Choose *pair the lists in order* instead of *every combination* to step two
parameters together.

As each run finishes, it is added to the table, and the chart compares any result (projected
range, straggling, vacancies, sputtering yield, peak concentration...) across the batch, or
overlays the ion distributions. Double-click a run to open its report. The batch is filed in
the library under the project and experiment set on the left, with the same
`batch_summary.csv`, `batch_summary.xlsx` (with charts) and `batch_report.html` as
`strata batch`, and a copy of the batch file. **Save batch file…** writes the job and its
sweep as a file you can run again from the app or with `strata batch`.

![A batch of 18 runs: three dopants at six energies](images/gui-batch.png)

## Stopping powers

The **Stopping powers** tab plots the electronic, nuclear and total stopping of the ion in any
of the layers, like SRIM's SR Module, in eV/(10¹⁵ atoms/cm²), keV/µm, MeV·cm²/mg or eV/Å. It
uses the same stopping tables as the simulations, so it shows exactly what the runs use.

![Stopping powers in the dark theme](images/gui-stopping-dark.png)

## Updates

When a newer STRATA is available, a bar at the top of the window says so. Click
**Update now** and keep working while it gets ready, then **Restart now**: STRATA closes,
installs the new version and opens again, back where you left off. (Windows cannot replace a
program while it runs, which is why the restart does the installing. With *Later*, it
installs when you next close STRATA.) **What's new** lists the changes; **Not now** hides the
bar until tomorrow. *Help → Check for updates* checks straight away and holds the update
settings. See [Updating STRATA](updating.md).

## Files and settings

- **File › Open** reads STRATA job files (`.toml`, `.json`), batch files (a job with a
  `[sweep]` table, which opens in the Batch tab) and SRIM `TRIM.IN` files. You can also drop a
  file onto the window. **File › Open a saved run…** reopens a run folder.
  **File › Export TRIM.IN** writes the setup for SRIM itself.
- **View › Setup panel** (F9) hides the setup panel to give the results or the library more room.
- **View › Theme** follows the system's light or dark setting, or keeps one of them.
- The window size, the last setup and the recent files are remembered between sessions.
- The **Log** tab records every run, where its files went and any error messages.
