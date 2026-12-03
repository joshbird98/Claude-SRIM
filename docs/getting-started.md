# Getting started

## Install

A one-click Windows installer is planned (see the [plan](plan.md)). Until then, install from
the repository with Python 3.10 or newer:

```bash
git clone https://github.com/joshbird98/Claude-SRIM
cd Claude-SRIM
pip install -e ".[all]"
```

To install on a computer without access to the repository, see
[Installing on another computer](installing.md).

For the desktop app as well, use `pip install -e ".[all,gui]"` and start it with `strata-gui`
(see [Desktop app](gui.md)). The rest of this page uses the command line.

Check it works:

```bash
strata info
```

The first simulation of a session takes a few extra seconds while the physics kernel is
compiled. The compiled code is cached, so later runs start straight away.

## Your first simulation

1. **Create a job file.** `strata new` writes a complete, editable job description:

    ```bash
    strata new -i Si-28 -e 30 -t Si -n 20000 -o si30.toml
    ```

    `-t` takes a chemical formula, optionally with thickness and density
    (`-t "SiO2:50nm:2.32" -t Si` gives an oxide layer on silicon). Without a thickness,
    STRATA picks a target three times as thick as the ion's path length, so it stops every ion.

2. **Run it.**

    ```bash
    strata run si30.toml
    ```

    Progress is shown as the ions run. The summary lists the projected range, straggling,
    lateral spread, backscattered and transmitted fractions, and damage.

3. **Look at the results** in `si30_results/`. Open `results.xlsx` for charts, or load
   `profiles.csv` into your own scripts.

## Choosing a calculation mode

| Mode | SRIM equivalent | Use it for |
|---|---|---|
| `quick` | Ion Distribution and Quick Calculation of Damage | Ranges, implant profiles, dpa comparable with neutron data (NRT) |
| `full` | Detailed Calculation with full Damage Cascades | Detailed vacancy and replacement distributions |
| `monolayer` | Monolayer Collision Steps / Surface Sputtering | Sputtering yields, very shallow implants |
| `ions-only` | (none) | Fastest range-only runs |

## Concentrations and dpa

Give the fluence and STRATA converts per-ion profiles into absolute numbers:

```bash
strata run si30.toml --fluence 5e16
```

adds `ion_concentration [atoms/cm3]` and `dpa` columns to `profiles.csv`, and the peak values to
the summary.

## Using it from Python

```python
import strata

job = strata.Job(
    ion=strata.Ion(species="N", energy_keV=10),
    target=[strata.Layer(name="diamond", thickness="100 nm", density=3.515,
                         elements=[strata.Element(element="C")])],
    simulation=strata.Simulation(mode="quick", ions=50000),
)
res = strata.run(job)
print(res.summary()["projected_range_A"] / 10, "nm")
depth_nm = res.depth_A / 10
profile = res.profile("ions").values        # (atoms/cm3)/(atoms/cm2)
```
