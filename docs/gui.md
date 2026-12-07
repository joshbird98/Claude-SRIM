# Desktop app

STRATA has a desktop app for setting up runs, watching them and looking at the results. It
uses the same engine as the command line and writes the same files, so you can mix the two:
open a job file you wrote by hand, or save one from the app and run it later with
`strata run` or `strata batch`.

![The STRATA window: B at 50 keV into Si, with the estimate beside it](images/gui-estimate.png)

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

The window opens in about half a second. The simulation engine and the chart library load in the
background while you set up the run, which takes a second or two; until then the estimate box
says *starting the engine*. The first start after installing or updating also compiles the
engine, which takes about a minute, and after that the compiled engine is cached.

## Finding your way around

The pages are down the left edge: **Results**, **Batch**, **Stopping** (stopping powers),
**Library** and **Log** (Ctrl+1 to Ctrl+5). The setup bar along the top belongs to the first
three; the Library and Log pages use the whole window. Anything with a border or a ▾ is
clickable: the ion and target boxes open pop-ups, and buttons such as *More settings* open
panels.

## The setup bar

The bar at the top of the window reads as a sentence: *ion* at *energy* into *target*. Beside
it, the **estimate** gives the range of that setup as you type, and **Run** does the full
calculation.

**Ion.** The ion box shows the ion as a periodic-table cell, coloured by its element family,
with its name and mass beside it. Click it to open the periodic table, then click an element,
or type a symbol, a name or an isotope (`B`, `boron`, `10B`, `Si-28`) and press Enter. You can
also start typing as soon as the ion box has the focus. Hover over an element for its mass,
density and natural isotopes, and right-click it to choose one of the isotopes. `D` and `T`
stand for deuterium and tritium. Your recent ions sit along the bottom, and Esc closes the
table.

A molecule works too: type `N2`, `15N2`, `13CO2`, `BF2` or `C2N3`. The ion box then shows what
each atom gets (*2 N at 5 keV* for N₂ at 10 keV). See [Molecular ions](molecules.md) for how
molecules are simulated.

![Choosing the ion from the periodic table](images/gui-ion-picker.png)

**Energy** is in keV. Type a number, or use the arrow keys or the mouse wheel. For a molecule
it is the energy of the whole molecule.

**Target.** The target box shows a small cross-section of the layers, surface at the top, in
the colours of their elements (*bulk* means the last layer is thick enough to stop the ions).
Click it to edit the layers. They are listed from the surface down along the top of the pop-up;
click one to edit it.

- Pick a common material from the list on the left (semiconductors, oxides and nitrides,
  metals, polymers), or type a formula: `Si`, `SiO2`, `Al2O3`, or `28Si` for an isotope.
  Clicking elements in the periodic table types the formula for you: Si, then O twice, gives
  SiO₂.
- *Density* is in g/cm³. A material from the list brings its typical density, and a single
  element has SRIM's value until you type another. Check it for your own samples: deposited
  films are often less dense than bulk crystals.
- *Thickness* takes units (`20 nm`, `1.5 um`, `5000 A`). The last layer can be `auto`, which
  makes it thick enough to stop the ion (three times its path length), worked out again for
  every run of a batch.
- **+ Layer on top** adds a 10 nm SiO₂ layer above the selected one, ready to change into the
  cap or film you have, and **Remove layer** takes the selected layer away.

![Editing the target: a 20 nm SiO2 cap on Si](images/gui-target-picker.png)

**The estimate.** Each time you change the setup, STRATA runs 2,000 ions in the background,
which takes a fraction of a second, and shows the projected range and straggling, the peak
depth, the lateral range, the share of ions backscattered and the vacancies per ion, with a
small picture of the ion distribution (left is the surface). The
Results page shows the same estimate with the ion distribution until you press Run. An
estimate is never saved, and it has a few per cent of statistical scatter, so use Run for
numbers you will keep. For a molecule it gives the range of each kind of atom and how far
apart the atoms of one molecule end up.

Under the ion, energy and target are the other settings most runs need:

- *Tilt*, the angle of incidence from the surface normal.
- *Calculation*, the same modes as SRIM (hover over each for a description, or see
  [Getting started](getting-started.md#choosing-a-calculation-mode)). **Quick** gives the ion
  distribution and a Kinchin-Pease damage estimate in seconds, **Full cascades** follows every
  recoil, **Monolayer** is for sputtering, and **Ions only** skips the damage.
- *Ions*, how many to simulate.
- *Fluence* (optional). With a fluence, the results include concentrations (atoms/cm³) and dpa.

On the right, **Project › Experiment** shows where the run will be filed in the
[library](library.md). Click it to change it or to add a title, notes or tags.

## More settings

**More settings** (F9) opens a panel on the right with everything else.

- **Target layers.** The layer table, and the elements of the selected layer. Grey values are
  defaults; type a value to set an element's mass or its displacement (Ed), lattice binding
  (El) or surface binding (Es) energy, and clear the cell to go back to the default. *Gas* and
  *Compound corr.* are SRIM's options of the same names.
- **Saving in the library.** The project and experiment (pick one, or type a new name), an
  optional title, notes on what the run is for, tags, and the files to write. With *Save every
  run in the library* ticked, each run is filed in its own folder, named after the date and the
  run, so nothing is ever overwritten. If you untick it, **Save to library** files the last run
  later, and **Export…** writes its files anywhere you like.
- **Ion.** The mass. Leave it at *default* for the most abundant isotope (or the isotope you
  named).
- **Calculation.** *Threads* (all the cores unless you say otherwise), the random *Seed* (the
  same seed and settings always give the same result) and the *Advanced physics settings*
  described in [Job files](job-files.md). Hover over any of them for an explanation.

![The More settings panel beside the results](images/gui-more-settings.png)

**File › Save** writes the whole setup as an ordinary [job file](job-files.md) (TOML or JSON),
and the app reopens where you left off.

## Running

Press **Run** (F5). It turns into **Stop** (Shift+F5), which ends the run early and keeps the
ions finished so far. The Results page updates as the ions finish: range statistics, damage
and the ion distribution build up live, and the status bar shows the speed and the time left.
The results appear the moment the last ion is done. The run's files are then written in the
background (the page says *Saving in the library…*, then where they went), and you can look at
the results, change the setup or start the next run meanwhile.

When the run finishes:

- **Summary** shows the key numbers, any warnings, the full statistics and where the ion's
  energy went (ionisation, phonons, displacements, backscattering and so on).
- **Depth profiles** plots the ion distribution, vacancies, replacements, recoils at rest,
  dpa and energy loss against depth, with the layer boundaries marked. Tick *Log scale* for
  tails, or *Statistical error* to shade one standard error of the Monte Carlo estimate.
- **Ion positions** shows where each ion stopped, from the side or along the beam.
- **Report** opens the run's [HTML report](batch.md#the-single-run-report) in your browser,
  **Folder** opens the folder with all its files, and **Export…** copies them elsewhere. These
  buttons sit at the right of the Results page's tabs; Report and Folder work once the files are
  saved.

![The Results page after a full-cascade run of P into SiO2 on Si](images/gui-summary.png)

Before a run starts, STRATA checks that it fits in the computer's memory: one that cannot is
refused with what to change (usually fewer ions), and one that would take most of the memory
asks first. Settings outside what the physics covers (below 10 eV per atom, for instance) are
explained under the setup bar and in the estimate, as you type. With a fluence set, the Summary
also warns when the implanted atoms would become a large part of the target, or sputtering
would remove much of the implanted layer, where a static calculation no longer describes the
implant. Quitting during a run stops it and waits for its files to be written.

If you change the setup after a run, a bar above the results says that they no longer match
it, with **Show the estimate** for the new setup and **Run again**. Change it back and the bar
goes away.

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

The **Library** page lists every run and batch, filed by project and experiment, with their
notes and key results. Search it, reopen any run with all its plots, load an old setup to run
it again, move and rename things, and select several runs to compare them: their profiles are
overlaid and a table shows exactly which settings differ. The Library and Log pages use the
whole window, so the setup bar steps aside while they are open. See [The library](library.md).

![The Library page](images/gui-library.png)

## Batch runs

The **Batch** page runs the setup in the bar once for every combination of the values you
list, for example several energies and ions. Pick a parameter (or type a path into the job, as
described in [Batch runs](batch.md)), type the values separated by commas and press
**Run batch**. Choose *pair the lists in order* instead of *every combination* to step two
parameters together.

As each run finishes, it is added to the table, and the chart compares any result (projected
range, straggling, vacancies, sputtering yield, peak concentration...) across the batch, or
overlays the ion distributions. Each run's files are written while the next one simulates;
after the last run the bar says what is still being written (the last run's files, then the
summary and report) until it is all done. Double-click a run to open its report. The batch is filed in
the library under the project and experiment shown in the setup bar, with the same
`batch_summary.csv`, `batch_summary.xlsx` (with charts) and `batch_report.html` as
`strata batch`, and a copy of the batch file. **Save batch file…** writes the job and its
sweep as a file you can run again from the app or with `strata batch`.

![A batch of 18 runs: three dopants at six energies](images/gui-batch.png)

## Stopping powers

The **Stopping powers** page plots the electronic, nuclear and total stopping of the ion in the
setup bar in any layer of the target, like SRIM's SR Module, in eV/(10¹⁵ atoms/cm²), keV/µm,
MeV·cm²/mg or eV/Å. It uses the same stopping tables as the simulations, so it shows exactly
what the runs use.

![Stopping powers in the dark theme](images/gui-stopping-dark.png)

## Updates

When a newer STRATA is available, a bar at the top of the window says so. Click
**Update now** and keep working while it gets ready, then **Restart now**: STRATA closes,
installs the new version and opens again, back where you left off. (Windows cannot replace a
program while it runs, which is why the restart does the installing. With *Later*, it
installs when you next close STRATA.) **What's new** lists the changes; **Not now** hides the
bar until tomorrow. *Help → Check for updates* checks straight away and holds the update
settings. See [Updating STRATA](updating.md).

## If it is slow: a performance report

If STRATA starts slowly, or the window stops responding for a while, record a performance
report and send it with a description of what you were doing:

1. Choose **Help › Record a performance report…** (STRATA restarts so that start-up is
   recorded too), or run `strata gui --profile` from a terminal.
2. Use STRATA as usual for a few minutes: wait for an estimate, do a run or two, and whatever
   was slow before. A red *Recording a performance report* note in the status bar shows that
   it is on.
3. Close STRATA. The report is saved as a text file (in your local application data folder, in
   *STRATA\Performance reports* on Windows), and STRATA shows you where. While recording, it is
   also saved every minute, so a report is there even if STRATA crashes.

The report lists how long each part of start-up took, every freeze with what the program was
doing at the time, the slowest steps (simulating, saving each kind of file, drawing the
results), where each thread spent its time, which imports were slow, and facts about the
computer (processor, memory, screen, versions, and the folders STRATA and its library are in).
It contains no results and no file contents, and it stays on your computer unless you send it.
Even without recording, any freeze of half a second or more is noted on the Log page.

If STRATA crashes, or stops responding and is closed, it says so the next time it starts and
points to a *crash record* in the same folder: a short log of what it was doing, with the place
in the code where every part of it was at the end. Send that file too. A freeze of six seconds
or more is written into the same log as it happens.

## Keyboard

| Keys | Does |
|---|---|
| F5, Shift+F5 | Run, Stop |
| Ctrl+F5 | Run the batch |
| F9 | Open or close the More settings panel |
| Ctrl+1 to Ctrl+5 | Results, Batch, Stopping powers, Library, Log |
| Ctrl+N, Ctrl+O, Ctrl+S | New setup, open a file, save the setup |
| Ctrl+R | Save the last run to the library |
| Enter or ↓ on the ion or target box | Open its pop-up (typing opens it too) |
| Esc | Close a pop-up |

## Files and settings

- **File › Open** reads STRATA job files (`.toml`, `.json`), batch files (a job with a
  `[sweep]` table, which opens on the Batch page) and SRIM `TRIM.IN` files. You can also drop a
  file onto the window. **File › Open a saved run…** reopens a run folder.
  **File › Export TRIM.IN** writes the setup for SRIM itself.
- **View › Theme** follows the system's light or dark setting, or keeps one of them.
- The window size, the last setup, the recent files and your recent ions are remembered between
  sessions.
- The **Log** page records every run, where its files went and any error messages.
