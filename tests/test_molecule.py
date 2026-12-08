"""Molecular ions: parsing, energy sharing, fragment runs, siblings, outputs."""

import json

import numpy as np
import pytest

import strata
from strata import molecule as M

DIAMOND = [strata.Layer(name="Diamond", thickness="auto", density=3.515, elements=[strata.Element(element="C")])]


@pytest.mark.parametrize("text,atoms", [
    ("B", None), ("boron", None), ("Si-28", None), ("28Si", None), ("Si28", None), ("B11", None), ("Co", None),
    ("No", None), ("D", None), ("N2", [("N", 2)]), ("15N2", [("15N", 2)]), ("13CO2", [("13C", 1), ("O", 2)]),
    ("CO", [("C", 1), ("O", 1)]), ("BF2", [("B", 1), ("F", 2)]), ("H2", [("H", 2)]), ("C2N3", [("C", 2), ("N", 3)]),
    ("CNC", [("C", 2), ("N", 1)]), ("28Si2", [("28Si", 2)]),
])
def test_parse(text, atoms):
    m = M.parse_molecule(text)
    assert (None if m is None else [(f.species, f.count) for f in m]) == atoms


def test_energy_shared_by_mass():
    fr = M.fragments("13CO2", 30.0)
    assert [f.species for f in fr] == ["13C", "O"]
    assert sum(f.energy_keV * f.count for f in fr) == pytest.approx(30.0)
    assert fr[0].energy_keV / fr[1].energy_keV == pytest.approx(fr[0].mass / fr[1].mass)
    with pytest.raises(ValueError):
        strata.Ion(species="N2", energy_keV=10, mass=28.0)
    with pytest.raises(ValueError):
        strata.Ion(species="Xq2", energy_keV=10)


def test_molecule_matches_its_atoms():
    job = strata.Job(ion=strata.Ion(species="N2", energy_keV=10), target=DIAMOND,
                     simulation=strata.Simulation(mode="quick", ions=3000))
    res = strata.run(job)
    assert isinstance(res, M.MolecularResults) and res.n_molecules == 3000 and res.complete
    atom = strata.run(strata.Job(ion=strata.Ion(species="N", energy_keV=5), target=job.target,
                                 simulation=strata.Simulation(mode="quick", ions=6000, seed=5)))
    rp_mol = res.parts[0].range_stats["projected"]
    rp_atom = atom.range_stats["projected"]
    assert abs(rp_mol["mean"] - rp_atom["mean"]) < 4 * np.hypot(rp_mol["sem"], rp_atom["sem"])
    # damage per molecule is that of its two atoms
    assert res.damage()["vacancies_per_ion"] == pytest.approx(2 * atom.damage()["vacancies_per_ion"], rel=0.05)
    # implanted atoms per molecule add up to two (minus backscattering)
    atoms = res.profile("ions").values.sum() * res.bin_width_A * 1e-8
    assert atoms == pytest.approx(2 * res.fractions["stopped"], rel=1e-6)
    # the energy partition covers the molecule's energy
    assert res.energy_partition()["total"] == pytest.approx(100, abs=0.5)


def test_siblings_and_neighbours():
    res = strata.run(strata.Job(ion=strata.Ion(species="N2", energy_keV=10), target=DIAMOND,
                                simulation=strata.Simulation(mode="ions-only", ions=4000)))
    st = res.sibling_stats()["N–N"]
    assert st["pairs"] > 3900 and 3 < st["median_nm"] < 12
    # independent paths from one point: sibling distances look like random pairs of N atoms
    x = res.parts[0].final_xyz[res.parts[0].stopped_mask]
    rng = np.random.default_rng(1)
    i = rng.permutation(len(x))
    h = len(x) // 2
    d = np.linalg.norm(x[i[:h]] - x[i[h:2 * h]], axis=1) / 10
    assert np.median(d) == pytest.approx(st["median_nm"], rel=0.1)
    low = res.neighbours(1e9)
    assert low["within_nm"]["10"] > 0.7 and low["within_nm_as_single_atoms"]["10"] < 0.05
    high = res.neighbours(1e13)
    assert high["within_nm_as_single_atoms"]["10"] > 0.95


@pytest.mark.parametrize("fluence,rmax", [(1e11, 200.0), (1e15, 200.0), (1e17, 200.0), (1e16, 5.0)])
def test_nearest_neighbours_exact(fluence, rmax):
    """The grid search agrees with comparing every pair, from sparse implants to a box narrower than rmax
    (where the old rmax-sized grid compared every atom with every other one, nine times over)."""
    from strata.neighbours import nearest

    rng = np.random.default_rng(int(np.log10(fluence)))
    n = 1500  # molecules of two atoms
    side = np.sqrt(n / (fluence * 1e-16))
    x = rng.normal(300, 100, (n, 2)).ravel()
    sh = np.repeat(rng.uniform(0, side, (n, 1, 2)), 2, axis=1)
    y = np.mod(rng.normal(0, 60, (n, 2)) + sh[..., 0], side).ravel()
    z = np.mod(rng.normal(0, 60, (n, 2)) + sh[..., 1], side).ravel()
    g = np.repeat(np.arange(n), 2).astype(np.int64)
    d, sib = nearest(x, y, z, side, rmax, g)

    dy = y[None, :] - y[:, None]
    dy -= side * np.round(dy / side)
    dz = z[None, :] - z[:, None]
    dz -= side * np.round(dz / side)
    d2 = (x[None, :] - x[:, None]) ** 2 + dy ** 2 + dz ** 2
    np.fill_diagonal(d2, np.inf)
    j = np.argmin(d2, axis=1)
    want = np.sqrt(d2[np.arange(2 * n), j])
    near = want <= rmax
    assert near.any()
    assert np.array_equal(d[near], want[near])
    assert np.array_equal(sib[near], g[j][near] == g[near])
    assert np.all(d[~near] > rmax)


def test_neighbours_worked_out_once(monkeypatch):
    res = strata.run(strata.Job(ion=strata.Ion(species="13CO2", energy_keV=10), target=DIAMOND,
                                simulation=strata.Simulation(mode="ions-only", ions=3000)))
    calls = []
    real = M._nearest
    monkeypatch.setattr(M, "_nearest", lambda *a: calls.append(1) or real(*a))
    res.precompute(1e16)  # what the run worker does before handing the results to the window
    assert len(calls) == 2  # molecules together, and the same dose as single atoms
    a = res.neighbours(1e16, species="O")
    a["within_nm"]["10"] = -1.0  # a caller changing its copy does not change the stored answer
    assert res.neighbours(1e16, species="O")["within_nm"]["10"] >= 0 and len(calls) == 2
    res.neighbours(1e15, species="O")
    assert len(calls) == 4


def test_outputs_reopen_and_cli(tmp_path):
    from click.testing import CliRunner

    from strata.cli import main
    from strata.library import load_results
    from strata.output import write_outputs

    job = strata.Job(ion=strata.Ion(species="13CO2", energy_keV=30),
                     target=[strata.Layer(name="Si", thickness="auto", elements=[strata.Element(element="Si")])],
                     simulation=strata.Simulation(ions=800))
    res = strata.run(job)
    files = write_outputs(res, tmp_path / "out", ["json", "csv", "report", "raw", "srim"], 1e15)
    for f in ("summary.json", "profiles.csv", "pairs.csv", "report.html", "results.npz", "job.toml",
              "fragments/13C/srim/RANGE.txt", "fragments/O/report.html"):
        assert f in files, f
    s = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert s["molecule"]["formula"] == "13CO2" and set(s["peak_concentration_by_species"]) == {"13C", "O"}
    assert set(s["sibling_pairs"]) == {"13C–O", "O–O"}
    back = load_results(tmp_path / "out")
    assert isinstance(back, M.MolecularResults) and back.n_molecules == 800
    assert back.sibling_stats()["O–O"]["median_nm"] == pytest.approx(res.sibling_stats()["O–O"]["median_nm"])
    # the command line takes a molecule like any ion
    (tmp_path / "j.toml").write_text('[ion]\nspecies = "BF2"\nenergy_keV = 49\n[simulation]\nions = 300\n'
                                     '[[target]]\nname = "Si"\nthickness = "auto"\nelements = [{element = "Si"}]\n')
    r = CliRunner().invoke(main, ["run", str(tmp_path / "j.toml"), "-q", "--json", "-f", "json",
                                  "-o", str(tmp_path / "bf2")])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert [f["species"] for f in out["fragments"]] == ["B", "F"]
    # the normal console summary too
    r = CliRunner().invoke(main, ["run", str(tmp_path / "j.toml"), "-f", "json", "-o", str(tmp_path / "bf2b")])
    assert r.exit_code == 0, r.output
    assert "BF2" in r.output and "Siblings" in r.output and "F x2" in r.output
    r = CliRunner().invoke(main, ["new", "-i", "13CO2", "-e", "30", "-t", "Si"])
    assert r.exit_code == 0 and 'species = "13CO2"' in r.output and "nm" in r.output, r.output
    r = CliRunner().invoke(main, ["convert", str(tmp_path / "j.toml"), "-o", str(tmp_path / "TRIM.IN")])
    assert r.exit_code == 0, r.output
    b, f = (tmp_path / "TRIM_B.IN").read_text().splitlines()[2].split(), (tmp_path / "TRIM_F.IN").read_text().splitlines()[2].split()
    assert b[0] == "5" and f[0] == "9" and int(b[4]) == 300 and int(f[4]) == 600
    assert float(b[2]) + 2 * float(f[2]) == pytest.approx(49, rel=1e-4)
    r = CliRunner().invoke(main, ["stopping", "N2", "Si", "--emin", "10"])
    assert r.exit_code == 2 and "N 5 keV" in r.output, r.output
    # no isotope given: the most abundant one's mass, as SRIM does (B means 11B)
    mb, mf = out["fragments"][0]["mass"], out["fragments"][1]["mass"]
    assert mb == pytest.approx(11.009, abs=0.01)
    assert out["fragments"][0]["energy_keV"] == pytest.approx(49 * mb / (mb + 2 * mf))


def test_batch_with_molecules(tmp_path):
    from strata.batch import run_batch

    src = {"ion": {"species": "N2", "energy_keV": 10},
           "target": [{"name": "Diamond", "thickness": "auto", "density": 3.515, "elements": [{"element": "C"}]}],
           "simulation": {"mode": "ions-only", "ions": 300},
           "sweep": {"parameters": {"ion.species": ["N2", "CN2"], "ion.energy_keV": [6, 12]}}}
    b = run_batch(src, tmp_path / "b", formats=["json"])
    assert len(b.runs) == 4 and all(r["metrics"]["sibling_nm"] for r in b.runs)
    assert (tmp_path / "b" / "batch_report.html").exists()


def test_new_sweep_keeps_auto_thickness():
    from click.testing import CliRunner

    from strata.cli import main

    for target in ("C:auto:3.515", "C::3.515"):
        r = CliRunner().invoke(main, ["new", "-i", "N2,C2N3", "-e", "5,10", "-t", target])
        assert r.exit_code == 0 and 'thickness = "auto"' in r.output, r.output


def test_deuterium_and_tritium():
    from strata import elements as E

    assert E.parse_species("D")[1] == pytest.approx(2.0141, abs=1e-4)
    assert E.parse_species("T")[1] == pytest.approx(3.0160, abs=1e-4) and E.parse_species("3H")[1] > 3
    assert [(f.species, f.count) for f in M.parse_molecule("D2")] == [("2H", 2)]
    assert [(f.species, f.count) for f in M.parse_molecule("CD4")] == [("C", 1), ("2H", 4)]
    assert M.parse_molecule("D") is None and M.parse_molecule("Si-28") is None
    job = strata.Job(ion=strata.Ion(species="D", energy_keV=10),
                     target=[strata.Layer(name="TiD2", thickness="auto", density=3.9,
                                          elements=[strata.Element(element="Ti"), strata.Element(element="D", fraction=2)])])
    assert job.title == "D 10 keV -> TiD2" and job.ion.resolved()["mass"] == pytest.approx(2.0141, abs=1e-4)
    assert job.target[0].elements[1].resolved()["mass"] == pytest.approx(2.0141, abs=1e-4)
    assert strata.Job(ion=strata.Ion(species="Si-28", energy_keV=1), target=job.target).title.startswith("28Si 1 keV")


@pytest.mark.parametrize("formula,reading", [
    ("52Cr16O", "52Cr + 16O"),  # was read as 16 atoms of 52Cr and one O
    ("28Si16O", "28Si + 16O"),
    ("13C14N", "13C + 14N"),
    ("12C13C", "12C + 13C"),
    ("Cr16O", "Cr + 16O"),
    ("C2H4", "2 C + 4 H"),  # one digit: a count (2H is deuterium, but C2H4 is ethylene)
    ("B10H14", "10 B + 14 H"),  # H has no isotope of mass 10: a count
    ("C10H8", "10 C + 8 H"),
    ("11BF2", "11B + 2 F"),
    ("15N2", "2 15N"),
    ("CD4", "C + 4 2H"),
])
def test_numbers_between_elements(formula, reading):
    parts = M.parse_molecule(formula)
    assert " + ".join((f"{f.count} " if f.count > 1 else "") + f.species for f in parts) == reading


def test_cro_shares_its_energy_like_a_diatomic():
    from strata.output.tables import summary_dict

    al2o3 = [{"name": "Al2O3", "thickness": "auto", "density": 3.98,
              "elements": [{"element": "Al", "fraction": 2}, {"element": "O", "fraction": 3}]}]
    res = strata.run(strata.Job.model_validate({"ion": {"species": "52Cr16O", "energy_keV": 30}, "target": al2o3,
                                                "simulation": {"mode": "quick", "ions": 1000, "threads": 2}}))
    assert [(fr.species, fr.count) for fr in res.fragments] == [("52Cr", 1), ("16O", 1)]
    f = {x["species"]: x for x in summary_dict(res)["fragments"]}
    assert f["52Cr"]["energy_keV"] == pytest.approx(30 * 51.94 / 67.94, rel=1e-3)
    assert 120 < f["52Cr"]["projected_range_A"] < 170  # about 14 nm, as 52Cr at 23 keV (not 2.8 nm)
