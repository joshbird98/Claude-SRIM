# SRIM reference batch kit

This folder runs a fixed set of test cases through **your own SRIM-2013 installation**
so STRATA can be checked against real SRIM output. It uses SRIM's built-in batch mode
(`TRIM.IN` + `TRIMAUTO`, and `SR.IN` for SR Module), so there is no clicking through
SRIM's windows.

Your SRIM installation is never modified: the script copies it into `work/worker_N`
folders and runs everything there.

## What gets run

| Group | Cases | SRIM mode | What it checks |
|---|---|---|---|
| Ranges `R01`-`R24` | 24 | Ion distribution + quick K-P damage | Depth/lateral distributions, backscatter, transmission, compounds, multilayers, angles |
| Damage `D01`-`D09` | 9 | Full damage cascades | Vacancies, replacements, phonon/ionisation partition |
| Sputtering `S01`-`S07` | 7 | Monolayer collision steps | Sputter yields, angle dependence, compounds |
| Stopping | 224 | SR Module | Electronic stopping for 16 ions in 14 targets, 10 eV/u to 10 MeV/u |

The full list, with every parameter, is in `cases/manifest.json`.

## Step by step

1. **Get the files onto your laptop.** Either `git clone https://github.com/joshbird98/Claude-SRIM`
   or use GitHub's *Code → Download ZIP* and unzip it.
2. **Open a terminal in this folder** (`srim_reference`). In File Explorer, right-click the
   folder and choose *Open in Terminal*.
3. **Run a 2-minute smoke test** to check SRIM starts and exits on its own:

   ```
   python run_srim_batch.py --srim "C:\SRIM-2013" --only R04,H_in_Si --ion-scale 0.05
   ```

   Replace `C:\SRIM-2013` with your SRIM folder (the one containing `TRIM.exe`). If you leave
   out `--srim`, the script looks in the usual places. A minimised TRIM window will appear briefly.
   At the end you should see `OK R04` and `SR Module: 1/1 tables written`. Smoke-test results go to
   `results_smoketest/` and are ignored by the real run.
4. **Start the full run and leave it overnight:**

   ```
   python run_srim_batch.py --srim "C:\SRIM-2013"
   ```

   On your 4-core laptop it runs 3 SRIM copies in parallel, at below-normal priority so the
   machine stays usable. You can stop it at any time with Ctrl+C and run the same command again
   later: finished cases are skipped.
5. **Send back the zip.** When it finishes, the script writes
   `srim_reference_results_<date>.zip` in this folder. Attach it in our chat. Alternatively, upload
   it to the repo through GitHub's *Add file → Upload files*, which accepts files up to 25 MB.

The script also records how long SRIM took for each case. That gives a fair speed comparison
with STRATA on the same laptop.

## Options

| Option | Meaning |
|---|---|
| `--workers N` | Number of SRIM copies in parallel (default 3 on your laptop) |
| `--only R04,D,S01` | Run only these case IDs or prefixes (`D` = all damage cases) |
| `--ion-scale 0.2` | Run 20% of the ions (quicker, noisier) |
| `--skip-stopping` / `--skip-trim` | Run only one half of the batch |
| `--timeout-min 360` | Abandon a single case after this long |
| `--force` | Re-run cases that already finished |

## Troubleshooting

- **TRIM freezes or crashes straight away.** SRIM has trouble with some Windows date and number
  formats on Windows 10 and 11. Set *Settings → Time & language → Language & region → Regional format*
  to **English (United States)**, run the batch, then switch back.
- **"Component ... .OCX not correctly registered".** SRIM's own setup step was not run as
  administrator. Re-run the setup files in SRIM's `SRIM-Setup` folder with *Run as administrator*.
- **The run stops with "Three cases in a row failed".** Something systematic went wrong. Look at
  `results/run_log.txt` and send it to me.
- **A TRIM window stays open forever.** The script kills it after `--timeout-min` minutes and
  moves on. If this keeps happening, run that case by hand in SRIM to see the error message.

## Regenerating the inputs

`make_cases.py` writes every `TRIM.IN` and `SR.IN` file from a single table of cases. You only need
it if the test matrix changes.
