# Molecular ions

Type a molecule as the ion (`N2`, `13CO2`, `BF2`, `CN`, `C2N3`) and STRATA follows every atom of
it into the target. The results describe whole molecules: implanted atoms per species,
damage per molecule, how far apart the atoms of one molecule end up, and how often atoms
land close together at your fluence.

```text
strata new -i 13CO2 -e 30 -t Si -m full -n 5000 -o co2.toml
strata run co2.toml --fluence 1e15
```

```text
  13CO2 (44.993 u), 30 keV: 5,000 molecules
    13C x1 at 8.67 keV   Rp 31.31 nm   straggling 15.04 nm   lateral 15.44 nm   backscattered 3.32%
      O x2 at 10.66 keV   Rp 29.82 nm   straggling 14.48 nm   lateral 14.12 nm   backscattered 2.48%
  Vacancies per molecule 609.50
  Sputtering yield       1.250 atoms/molecule
  Siblings    13C–O: median 32.3 nm, within 5 / 10 / 20 nm: 0% / 3% / 18%
  Siblings      O–O: median 30.6 nm, within 5 / 10 / 20 nm: 0% / 3% / 20%
  Peak   13C             2.736e+20 cm^-3 at 27.14 nm
  Peak     O             5.362e+20 cm^-3 at 27.14 nm
  Peak dpa               3.51
```

## How a molecule is simulated

A molecule breaks up in the first atomic layers it meets, and from then on its atoms travel
as separate ions. STRATA does the same thing SRIM's manual recommends doing by hand, but
keeps track of which atoms came from the same molecule:

1. **Energy is shared by mass.** All the atoms of a molecule move at the same speed, so
   each one carries its mass's share of the molecule's energy: E<sub>atom</sub> = E × m<sub>atom</sub> / M.
   For 13CO2 at 30 keV that is 8.67 keV for the 13C and 10.66 keV for each O. The energy
   you enter is the molecule's total kinetic energy, which is the charge state times the
   accelerating voltage (a singly charged CN⁻ through 30 kV has 30 keV in total).
2. **Every atom starts from the same point**, the molecule's impact point, at the beam
   angle, and is then simulated like any other ion: same stopping, scattering, cascades and
   sputtering.
3. **Each species is a run of its own**, with as many ions as there are atoms of it
   (5,000 molecules of 13CO2 run 5,000 13C ions and 10,000 O ions). Atom *j* of molecule
   *m* is ion *m × count + j* of its species, which is how siblings are matched up.
4. **Results are added up per molecule.** Vacancies, sputtering and the energy partition
   count every atom of the molecule. Range figures belong to each species; where one number
   is needed (tables, batch charts), it is the first species of the formula (13C for 13CO2,
   B for BF2).

What this leaves out, as every binary-collision code does: the atoms' electronic stopping
is treated as independent (no "vicinage" interference between the wakes of atoms that are
still close together, which matters mostly at high speed), and overlapping cascades add up
linearly. Heavy molecules such as P2 or As2 in silicon are known to make more damage per
atom than the same atoms arriving one at a time, because their cascades overlap in a dense
region; neither STRATA nor SRIM can show that. For light molecules at a few keV per atom the
cascades are sparse and this is a small effect.

## Writing the formula

Formulas are case-sensitive, as in chemistry. A number in front of an element is a mass
number (an isotope); a number after it is a count.

| You type | Means |
|---|---|
| `N2`, `O2`, `H2` | two atoms of the element, at its most abundant isotope's mass |
| `15N2` | two 15N atoms |
| `13CO2` | one 13C and two O |
| `CN`, `CN2`, `C2N3` | 1 C + 1 N; 1 C + 2 N; 2 C + 3 N |
| `BF2`, `28SiF3` | boron difluoride; 28Si with three F |
| `CNC` | the same as `C2N` (repeated species are merged) |
| `52Cr16O`, `28Si16O`, `13C14N` | one atom of each isotope: a number of two or more digits between two elements is the second one's mass number when it has a stable isotope of that mass |
| `C2H4`, `B10H14` | counts: a one-digit number, or one that is no stable isotope of the next element |
| `B11`, `Si28` | **isotopes**, not molecules: 11B and 28Si (a single element followed by a valid mass number) |
| `Si-28`, `28Si`, `boron` | single atoms, as before |

Write mass numbers in front of the symbols (`28Si16O`, not `Si28O16`): a number after a symbol
counts atoms, so `Si28O` is 28 silicon atoms and an oxygen. The Batch page lists how it read
each molecule of an ion list, and the ion box shows it for the setup.

`H2` and `H3` are always read as molecules. For a single deuterium or tritium atom, type
`D`, `T`, `2H` or `H-2`. The desktop app shows how it read the formula in the ion box of the
setup bar, for example *¹³C at 8.67 + 2 O at 10.7 keV* for ¹³CO₂ at 30 keV.

Molecules can have up to 100 atoms, and each atom's share of the energy must be at least
10 eV (SRIM's lower limit): 100 eV of C₆₀ gives each carbon 1.7 eV, which STRATA refuses.
Write each element with a capital letter (`CO2`, not `co2`) and leave out the charge (`N2`,
not `N2+`).

## The results

Everything a single-ion run gives is still there, labelled per molecule:

- **Per species**: projected range, straggling, lateral spread, backscattered and
  transmitted fractions, and a depth profile for each species (`ions_13C`, `ions_O`), plus
  the combined profile of all implanted atoms.
- **Per molecule**: vacancies, displacements, sputtering yield and where the energy went,
  summed over the molecule's atoms. The profile units become (atoms/cm³)/(molecules/cm²).
- **Siblings**: the distance between atoms of the same molecule once both have stopped,
  for every pair of species (`13C–O`, `O–O`): mean, median, 10th and 90th percentiles,
  depth and lateral differences, and the fraction of pairs within 2, 5, 10 and 20 nm.
- **Neighbours at your fluence**: with a fluence set, molecules are dropped at random
  points on the surface and, for each atom of a species that appears more than once in the
  molecule, STRATA finds the nearest other atom of the same species. It reports how many
  have a neighbour within 5, 10 and 20 nm, how many of those neighbours are siblings, and
  what the same dose would give if the atoms arrived one at a time.

### Example: coupled nitrogen in diamond

```text
  N2 (28.006 u), 10 keV: 5,000 molecules
      N x2 at 5 keV   Rp 7.91 nm   straggling 3.19 nm   lateral 2.80 nm   backscattered 0.10%
  Vacancies per molecule 100.29
  Sputtering yield       0.503 atoms/molecule
  Siblings      N–N: median 6.39 nm, within 5 / 10 / 20 nm: 30% / 87% / 100%
  Peak     N             2.482e+16 cm^-3 at 8.04 nm
  Peak dpa               6.44e-06
  At 1e+10 molecules/cm2, 87.5% of N atoms have another within 10 nm (4.9% if they arrived as single atoms)
```

Two things to read from this:

- The N atoms land 6.4 nm apart (median), about what two N atoms started from the same
  point at 5 keV would give by chance. Once the molecule breaks up, its atoms straggle
  independently, so the sibling distance is set by the straggling of each atom (3.2 nm
  deep, 2.8 nm lateral here). Lower energies bring siblings closer together.
- At low fluence the molecule makes the difference: 87.5% of N atoms have another N within
  10 nm, against 4.9% for the same number of N atoms implanted singly. As the fluence rises
  the random neighbours catch up, and at about 10¹² molecules/cm² nearly every atom has a
  neighbour within 10 nm either way.

## Where to find it

- **Desktop app**: type the molecule into the ion box of the setup bar (or into the search
  box of its periodic table). The ion box shows how the energy is shared, and the estimate
  beside it gives the range of each kind of atom and how far apart the atoms of one molecule
  end up. *Mass* in the More settings panel is greyed out because each atom keeps its own
  mass. Results add a *Distances between atoms of one molecule* view, per-species profiles,
  and positions coloured by species. See [Desktop app](gui.md).
- **Command line**: `strata run`, `strata new -i N2,CN2,C2N3 ...` and `strata batch` all
  take molecules. `strata stopping` takes single atoms only; asked for a molecule, it says
  which atoms and energies to look up. See [Command line](cli.md).
- **Batch runs**: sweeps over `ion.species` can mix atoms and molecules. Batches with
  molecules add a *Median sibling distance* metric to the charts and tables.
- **Python**: `strata.run(job)` returns a `MolecularResults` for a molecule.

```python
import strata

job = strata.Job(ion=strata.Ion(species="N2", energy_keV=10),
                 target=[strata.Layer(name="Diamond", thickness="auto", density=3.515,
                                      elements=[strata.Element(element="C")])],
                 simulation=strata.Simulation(mode="full", ions=5000))
res = strata.run(job)
res.fragment_stats()          # per species: energy, range, straggling, fractions
res.sibling_stats()["N–N"]    # median_nm, fraction_within_nm, ...
res.neighbours(1e10)          # within_nm, nearest_is_sibling, within_nm_as_single_atoms
res.profile("ions_N")         # depth profile of one species
res.parts[0]                  # the full single-species results for N
```

The pair keys use an en dash (`"N–N"`, `"13C–O"`), as printed.

## Output files

A molecular run writes the usual files, with these differences:

| File | What changes |
|---|---|
| `summary.json` | adds `molecule` (formula, mass, each species' count and energy), `fragments` (per-species statistics), `sibling_pairs`, `peak_concentration_by_species` and, with a fluence, `neighbours`. The single-ion keys (`projected_range_A` and so on) describe the first species, named in `primary_species`. |
| `profiles.csv` | per-molecule profiles plus one column per species; with a fluence, a concentration column per species |
| `pairs.csv` | one row per molecule: each atom's final position, whether it stopped in the target, and (for molecules of up to 10 atoms) every sibling distance |
| `fragments/<species>/` | the complete single-ion outputs for each species (SRIM-format files included), at that species' fluence (molecule fluence × count) |
| `results.npz` | (with the `raw` format, and always in the library) everything needed to reopen the run |

SRIM has no molecular ions. To compare with it, export the job to TRIM.IN (`strata convert
co2.toml -o TRIM.IN`, or *File → Export TRIM.IN…* in the app): a molecule becomes one file per
atom type (`TRIM_13C.IN`, `TRIM_O.IN`), each at its share of the energy and with as many
ions as there are atoms of that type. Each `fragments/<species>/` folder holds the matching
STRATA results to compare with.
