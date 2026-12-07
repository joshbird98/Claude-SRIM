---
name: strata-ion-implant
description: Calculate ion implantation with STRATA, the user's multi-core reimplementation of SRIM/TRIM physics. It gives projected range and straggling, implant depth profiles and peak concentration at a fluence, the energy for a target depth, the mask or layer thickness that stops a beam, vacancies/dpa, sputtering and stopping powers (dE/dx), for single ions and molecular ions (N2, 13CO2, BF2, CN), including how far apart the atoms of one molecule land. Use it whenever a question needs an ion range, implant depth, dopant profile, SRIM- or TRIM-style number, radiation-damage estimate or stopping power, even if SRIM or STRATA is not named, instead of estimating from memory or tables.
---

# STRATA: ion implantation calculations

STRATA is the user's own SRIM replacement. It uses SRIM-2013 physics (ZBL universal potential,
SRIM-2013 electronic stopping with Bragg's rule, TRIM's free-flight transport) and runs on all
cores. Its ranges, damage and stopping agree with SRIM-2013 to about 1% in most of 40
reference cases. Running it takes seconds, so run it instead of quoting remembered SRIM
values or rules of thumb: the user trusts these numbers because they come from the same
physics as SRIM.

The scripts below live in this skill's base directory (shown when the skill loads); `$SKILL`
means that directory. On Windows, run them with `python` instead of `python3`.

## 1. Set up (once per chat, about 20 s)

```bash
python3 $SKILL/scripts/setup_strata.py
```

This uses an existing STRATA if it is at least as new as the bundled wheel (the user may have
it installed on their own computer). Otherwise it installs `assets/strata_ions-*.whl` with pip
and compiles the engine once. numpy and numba come from PyPI. If pip cannot reach PyPI, say
so: STRATA cannot run without them. If the user attaches a newer `strata_ions-*.whl`,
`pip install` that file instead.

## 2. Answer with the helper

`scripts/implant.py` answers the usual questions in one command, and prints a plain summary
(add `--json` for machine-readable output).

```bash
H="python3 $SKILL/scripts/implant.py"
$H range Cr 30 sapphire --fluence 1e15        # depth, straggling, peak, percentiles, damage
$H range P 80 "SiO2:20nm/Si"                  # through a screen oxide
$H energy Cr 30nm sapphire                    # energy whose projected range is 30 nm
$H energy Si-28 100nm Si --peak               # ...or whose profile peak is at 100 nm
$H mask B 100 PMMA                            # resist thickness that stops 99/99.9/99.99 %
$H sweep B 10,20,50,100 Si --fluence 1e15     # table against energy
$H stopping He Au 500,2000                    # Se and Sn at these energies (keV)
$H range N2 10 diamond --fluence 1e10         # a molecule: per-atom ranges, sibling distances
$H energy C2N3 8nm diamond --species N        # molecule energy that puts its N at 8 nm
```

- **Ion**: a symbol, name or isotope (`B`, `boron`, `Si-28`, `28Si`), or a molecule
  (`N2`, `15N2`, `13CO2`, `BF2`, `CN`, `C2N3`). Without a mass number the most abundant
  isotope is used, as SRIM does. Formulas are case-sensitive; a number in front is a mass
  number and a number after is a count. `B11` and `Si28` are isotopes, not molecules.
- **Energy**: keV. For a molecule, give the whole molecule's energy (charge state × voltage);
  STRATA shares it between the atoms by mass, so 49 keV BF₂ puts B in at about 11 keV and
  each F at 19 keV. The charge state does not affect the range, so a negative-ion beam
  behaves like a positive one at the same energy.
- **Target**: layers from the surface, separated by `/`, each written
  `FORMULA_OR_MATERIAL[:THICKNESS][:DENSITY]`. Materials known by name include `sapphire`,
  `diamond`, `quartz`, `oxide`, `nitride`, `PMMA` and `kapton` (full list in
  `references/reference.md`). Compound formulas need a density unless they are common
  (SiO₂, Al₂O₃, Si₃N₄, SiC, GaN, GaAs...). If you leave out the last layer's thickness, it is
  made thick enough to stop the ions.
- **Options**: `--ions N` (default 20,000; 50,000 for `mask`), `--angle DEG`,
  `--mode quick|full|monolayer|ions-only`, `--fluence IONS_PER_CM2`, `--seed N`,
  `--save DIR` (writes `report.html`, `profiles.csv`, `summary.json`, `job.toml`).

**Choosing the mode.** `quick` (the default) gives ranges and a Kinchin-Pease damage
estimate, the same as SRIM's "quick calculation". Use `--mode full` for detailed vacancy and
replacement profiles or sputtering, as in SRIM's "full damage cascades"; it is slower, so
start with `--ions 2000` to 5000. Use `--mode monolayer` for sputtering yields and very
shallow implants.

**Ion counts.** 20,000 ions puts the projected range within about 0.3%, which is plenty for
depths. Tails and percentiles need more: the 99.99% depth needs at least 100,000 ions, and
the helper flags this.

**Molecules.** The molecule breaks up at the surface and its atoms travel independently from
the same impact point, each with its share of the energy. The helper prints each kind of
atom's range, damage per molecule, and the distance between atoms of the same molecule once
they stop (median, 10-90 % range, fraction within 5/10/20 nm). With `--fluence` (molecules per
cm²) it also says how many atoms have a neighbour of the same kind within 10 nm, and how many
would if the same dose arrived as single atoms: this is the number that matters for coupled
defects, such as pairs of NV centres from N₂ in diamond. Sibling distances come out close to
what two independent atoms from one point would give, so they are set by the straggling and
shrink with energy. Overlapping cascades add up linearly here, as in SRIM, so heavy molecules
(P₂, As₂ ...) can do more damage per atom in reality than reported. Molecules need STRATA 0.3
or newer, which the bundled wheel is.

## 3. Physics points that change the answer

- **Targets are amorphous: there is no channelling.** In crystalline Si, diamond or sapphire,
  real profiles (SIMS) often have deeper tails than any SRIM-type result. A 7° tilt reduces
  channelling but does not remove it. Say this whenever the user compares with SIMS or asks
  about crystalline targets.
- **Projected range vs peak.** Rp is the mean depth. The concentration peak differs from it
  when the profile is skewed (heavy ions in light targets, or light ions). Use `--peak` when
  the user means "where is the peak". A peak position from a Monte Carlo histogram is only good
  to about ±3%, while Rp is good to a fraction of a percent.
- **Concentration scales with fluence.** With `--fluence` the helper gives absolute atoms/cm³.
  Without it, it gives the peak per ion/cm², so the fluence for a wanted peak concentration
  is simply wanted ÷ (peak per ion/cm²). Very high fluences change the target (sputtering,
  swelling, saturation), which this static simulation does not include.
- **Damage.** Kinchin-Pease (quick) and full-cascade vacancy numbers differ, as they do in
  SRIM. SRIM's full-cascade counts are known to overestimate vacancies; dpa from either is a
  comparative number, not the surviving defect density.
- **Known differences from SRIM-2013:** sputtering yields come out 18 to 51% lower than SRIM's;
  10 keV H ranges are about 5% longer; vacancies for 1 MeV H are 6 to 8% lower. Mention these
  when they apply.

## 4. Reporting

Lead with the numbers the user asked for, in nm (or µm), for example "Rp = 17.7 nm,
ΔRp = 6.5 nm". Then say how they were obtained in one line: STRATA version, SRIM-2013
physics, amorphous target, mode, number of ions. Add the peak concentration at their
fluence, the transmitted fraction or a damage estimate when relevant, and the channelling
caveat for crystalline targets. To show a profile, use `--save DIR`: it writes
`profiles.csv` to plot (columns are listed in `references/reference.md`) and a self-contained
`report.html` that can be handed to the user as is.

## 5. Beyond the helper

For anything else (multilayer stacks with set thicknesses, per-element Ed/El/Es, sweeps of
other parameters, batch reports), use the STRATA command line (`python3 -m strata.cli ...`
works even when `strata` is not on PATH) or the Python API. `references/reference.md` covers
job files, the summary's JSON keys, the profile columns, the batch format and the material
densities. Read it when you need any of these.
