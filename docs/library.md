# The library: projects, experiments and runs

Simulation results pile up quickly, and a week later it is hard to remember which folder held
the run that matched the SIMS profile, or what was different about `test2_final_v3`. STRATA
files every run for you, in a fixed place with a consistent name, together with a record of
what it was and why you ran it.

## How it is organised

Runs belong to an **experiment**, and experiments to a **project**: for example the project
*Ruby implants* with the experiments *Cr fluence series* and *Cr energy check*. Everything is
kept in ordinary folders, so you can also browse, back up or sync it like any other files:

```text
Documents/STRATA/                                   the library folder
    Ruby implants/
        Cr fluence series/
            2026-12-03_1142_Cr30keV_Al2O3_quick/    one run
                strata_run.json                     what it was: title, notes, tags, setup, key results
                results.npz                         the raw data, so it can be reopened with every plot
                report.html  summary.json  profiles.csv  job.toml  srim/ ...
            2026-12-04_0915_Cr60keV_Al2O3_quick_R2-deeper/
            2026-12-04_1030_batch_Cr-energy-sweep/  a batch, with its own runs inside
    28Si enrichment/
        Self-implantation/
    Deleted/                                        deleted items, until you empty it
```

Each run's folder is named after the date and time, the ion and energy, the target and the
calculation mode, plus your title if you gave one. Names never clash: a second run in the
same minute gets `_2` on the end. Nothing is ever overwritten.

The library folder is `Documents/STRATA` unless you choose another one (**Change folder…** in
on the Library page, or `strata library path --set FOLDER`). The `STRATA_LIBRARY` environment
variable overrides both, which is handy for scripts.

Folder names are kept short (the full names live in each folder's `.json` file), so that
every file of a run stays under Windows' 260-character path limit even when the library is
deep inside a OneDrive folder.

## In the desktop app

**Before a run**, the setup bar shows where the run will be filed, as *Project › Experiment*.
Click it to open *Saving in the library* in the More settings panel: pick a project and an
experiment, or type a new name to start one. Give the run a title if you like, and a note on
what it is for, such as "match the SIMS profile of wafer W3". With *Save every run in the
library* ticked (the default), every run is filed automatically when it finishes, even if you
stop it early. A stopped run is marked as such.

**The Library page** (Ctrl+4) lists every run, newest first, with its date, ion, energy,
target, mode, projected range, vacancies and notes. Right-click the column headings to show or
hide columns. The page uses the whole window; the setup bar comes back when you go to Results.

![The Library page](images/gui-library.png)

- **Find runs.** Click a project or experiment on the left, or *Last 7 days*, and type in the
  search box. Every word must match somewhere in the title, notes, tags, ion, energy, target,
  project, experiment or date, so `Cr 60 sims` finds the 60 keV Cr runs you noted as SIMS
  comparisons.
- **See what a run was.** Select it. You can edit the title, notes and tags in place; they
  are saved as you type. Underneath are the setup, the key results and where the files are,
  next to its ion distribution.
- **Reopen it.** *Open results* (or double-click) shows the run on the Results page with every
  plot, exactly as when it finished. *Use this setup* loads its ion, target and settings
  into the setup bar, ready to change and run again. For a batch, *Load into Batch* does the
  same with the batch's parameters.
- **Compare runs.** Select two or more (Ctrl-click or Shift-click). The chart overlays their
  ion distributions, vacancies, ionisation or phonons. The table lists **every setting that
  differs**, so you can see what changed between two runs, followed by their key results.

  ![Comparing two runs](images/gui-library-compare.png)

- **Tidy up.** Drag runs onto an experiment on the left, or use *Move to…*. Right-click a
  project or experiment to rename it or open its folder. Project and experiment notes
  (aims, samples, beam time) appear when you click them. *Delete* moves things to the
  library's *Deleted* folder, from where they can be restored until you empty it.
- **Bring in older results.** *Import results…* copies a results folder made by
  `strata run` or `strata batch` (or an earlier version of the app) into an experiment.

## From the command line

`strata run` and `strata batch` file their results in the library when given a project, or
when the job file's `[output]` table names one:

```bash
strata run cr30.toml -p "Ruby implants" -e "Cr fluence series" --notes "sample R1" --tag planned
strata batch sweep.toml -p "Dopants" -e "Energy series"
```

```toml
[output]
project = "Ruby implants"
experiment = "Cr fluence series"
```

The `strata library` commands find and annotate runs, which is useful for scripts and AI
agents (add `--json` for machine-readable output):

| Command | What it does |
|---|---|
| `strata library list [-p PROJECT] [-e EXPERIMENT] [-s WORDS]` | Runs, newest first, with their folders |
| `strata library projects` | Projects and experiments, with run counts |
| `strata library show RUN` | The full record of a run (give its folder, folder name, id or the start of one) |
| `strata library note RUN "text" [--append] [--tag T] [--title T]` | Set notes, tags or the title |
| `strata library new PROJECT [EXPERIMENT] [--notes T]` | Create a project or experiment |
| `strata library import FOLDER -p PROJECT [-e EXPERIMENT] [--move]` | Add an existing results folder |
| `strata library path [--set FOLDER]` | Show or change the library folder |

From Python, `strata.library.Library().scan()` lists the projects, experiments and runs, and
`strata.library.load_results(folder)` reopens a saved run as a full `Results` object.
