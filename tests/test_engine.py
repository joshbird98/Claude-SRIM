import glob
from pathlib import Path

import numpy as np
import pytest

import strata
from strata.trimin import read_trim_in, write_trim_in

ROOT = Path(__file__).resolve().parents[1]


def _job(mode="quick", ions=400, threads=2, seed=5, **kw):
    return strata.Job(
        ion=strata.Ion(species="B", energy_keV=50),
        target=[strata.Layer(name="Si", thickness="600 nm", density=2.3212, elements=[strata.Element(element="Si")])],
        simulation=strata.Simulation(mode=mode, ions=ions, threads=threads, seed=seed, **kw),
    )


@pytest.mark.parametrize("mode", ["ions-only", "quick", "full", "monolayer"])
def test_energy_is_conserved(mode):
    res = strata.run(_job(mode, ions=150 if mode in ("full", "monolayer") else 400))
    assert res.energy_partition()["total"] == pytest.approx(100.0, abs=1e-6)


def test_results_independent_of_thread_count():
    a = strata.run(_job(threads=1, ions=300))
    b = strata.run(_job(threads=2, ions=300))
    assert np.array_equal(a.data.ion_rec, b.data.ion_rec)
    assert np.allclose(a.data.tally, b.data.tally)


def test_seed_changes_results():
    a = strata.run(_job(seed=1, ions=200))
    b = strata.run(_job(seed=2, ions=200))
    assert not np.array_equal(a.data.ion_rec, b.data.ion_rec)


def test_boron_range_in_silicon_is_plausible():
    s = strata.run(_job(ions=3000)).summary()
    # SRIM gives roughly 160-175 nm projected range and ~50-55 nm straggling for 50 keV B in Si
    assert 1550 < s["projected_range_A"] < 1850
    assert 450 < s["straggling_A"] < 600
    assert s["fractions"]["transmitted"] == 0.0


def test_thin_target_transmits():
    job = _job(ions=300)
    job = job.model_copy(update={"target": [job.target[0].model_copy(update={"thickness": "20 nm"})]})
    assert strata.run(job).fractions["transmitted"] > 0.9


def test_quick_damage_matches_srim_reference_fe_in_fe():
    # SRIM-2013 quick-calculation vacancies for 5 MeV Fe -> Fe (Ed=40, El=5.8): 7882 per ion
    job = strata.Job(
        ion=strata.Ion(species="Fe", energy_keV=5000, mass=55.935),
        target=[strata.Layer(name="Fe", thickness="4 um", density=7.8658,
                             elements=[strata.Element(element="Fe", mass=55.84, Ed=40, El=5.8)])],
        simulation=strata.Simulation(mode="quick", ions=150, seed=11),
    )
    v = strata.run(job).damage()["vacancies_per_ion"]
    assert abs(v / 7881.98 - 1) < 0.04


def test_trim_in_cases_parse_and_round_trip(tmp_path):
    files = sorted(glob.glob(str(ROOT / "srim_reference" / "cases" / "*" / "TRIM.IN")))
    assert len(files) >= 40
    for f in files:
        job = read_trim_in(f)
        p = tmp_path / "TRIM.IN"
        write_trim_in(job, p)
        assert read_trim_in(p).model_dump() == job.model_dump()


def test_outputs_written(tmp_path):
    from strata.output import write_outputs

    res = strata.run(_job(ions=200))
    files = write_outputs(res, tmp_path, ["srim", "csv", "json", "xlsx"], fluence_cm2=1e15)
    for f in ["summary.json", "profiles.csv", "srim/RANGE.txt", "srim/VACANCY.txt", "results.xlsx", "job.toml"]:
        assert f in files and (tmp_path / f).is_file()
    # the saved job reproduces the run
    again = strata.run(tmp_path / "job.toml")
    assert np.array_equal(again.data.ion_rec, res.data.ion_rec)


def test_fast_csv_matches_the_csv_module(tmp_path):
    """ions.csv and sputtered.csv are written without csv.writer; the bytes must not change."""
    import csv
    import io

    from strata.output.tables import ION_STATUS, write_csv

    res = strata.run(_cascade_job())
    assert len(res.data.sputtered), "the check needs sputtered atoms"
    write_csv(res, tmp_path)

    def expected(header, rows):
        buf = io.StringIO(newline="")
        w = csv.writer(buf)
        w.writerow(header)
        for r in rows:
            w.writerow(r)
        return buf.getvalue()

    ions = expected(["ion", "status", "x_A", "y_A", "z_A", "energy_eV", "cos_x", "cos_y", "cos_z"],
                    ([i + 1, ION_STATUS.get(int(r[7]), "?")] + [f"{v:.6g}" for v in r[:7]]
                     for i, r in enumerate(res.data.ion_rec)))
    sput = expected(["ion", "element", "energy_eV", "y_A", "z_A", "cos_x", "cos_y", "cos_z"],
                    ([int(r[7]) + 1, res.atom_label(int(r[0]))] + [f"{v:.6g}" for v in r[1:7]]
                     for r in res.data.sputtered))
    assert (tmp_path / "ions.csv").read_bytes() == ions.encode()
    assert (tmp_path / "sputtered.csv").read_bytes() == sput.encode()


def _cascade_job(**kw):
    return strata.Job(
        ion=strata.Ion(species="Si", energy_keV=10),
        target=[strata.Layer(name="Si", thickness="200 nm", density=2.3212,
                             elements=[strata.Element(element="Si", Ed=15, El=2, Es=4.7)])],
        simulation=strata.Simulation(mode="full", ions=150, threads=2, seed=3, **kw),
    )


def test_cascade_models_trade_vacancies_for_replacements():
    srim = strata.run(_cascade_job()).damage()
    lin = strata.run(_cascade_job(cascade_model="lin2023")).damage()
    assert lin["replacements_per_ion"] > 3 * srim["replacements_per_ion"]
    assert lin["vacancies_per_ion"] < 0.8 * srim["vacancies_per_ion"]


def test_sputter_models():
    def job(model):
        return strata.Job(
            ion=strata.Ion(species="Ar", energy_keV=0.5),
            target=[strata.Layer(name="Cu", thickness="30 nm", density=8.92,
                                 elements=[strata.Element(element="Cu", Ed=25, El=3, Es=3.52)])],
            simulation=strata.Simulation(mode="monolayer", ions=1500, threads=2, seed=4, sputter_model=model),
        )
    displaced = strata.run(job("displaced"))
    srim = strata.run(job("srim"))
    bca = strata.run(job("bca"))
    assert srim.sputtering()["total_yield"] > 3 * displaced.sputtering()["total_yield"]
    assert bca.sputtering()["total_yield"] > 3 * displaced.sputtering()["total_yield"]
    for r in (displaced, srim, bca):
        assert r.energy_partition()["total"] == pytest.approx(100.0, abs=1e-6)


def test_srim_files_label_depth_bins_by_upper_edge(tmp_path):
    res = strata.run(_job(ions=100))
    from strata.output.srim_format import write_all
    from strata.srimio import read_srim_folder
    write_all(res, tmp_path)
    run = read_srim_folder(tmp_path)
    depth = run.tables["RANGE"][1][:, 0]
    assert depth[0] == pytest.approx(res.bin_width_A, rel=1e-6)


def test_read_srim_sputter_totals_per_element(tmp_path):
    from strata.srimio import read_srim_folder
    d = tmp_path / "SRIM Restore"
    d.mkdir()
    (d / "TDATA.sav").write_bytes(
        b"Lowest E,  Ed(min)  (eV)\r\n 1             15 \r\n"
        b"Total Sputtered Atoms and Energy (eV)     (Target Atoms 1 - 2  )\r\n"
        b"    4.294E+003 5.390E+004 1.909E+004 1.425E+005 \r\n")
    run = read_srim_folder(tmp_path)
    assert run.sputtered_atoms == pytest.approx(23384.0)
    assert run.sputtered_by_atom[1] == pytest.approx((19090.0, 142500.0))
    assert run.lowest_energy_eV == 1.0


def test_read_srim_tolerates_doubled_carriage_returns(tmp_path):
    from strata.srimio import read_srim_folder
    d = tmp_path / "SRIM Restore"
    d.mkdir()
    (d / "TDATA.sav").write_bytes(b"Lowest E,  Ed(min)  (eV)\r\r\n 1             15 \r\r\n")
    assert read_srim_folder(tmp_path).lowest_energy_eV == 1.0


def test_live_tally_snapshots_match_the_final_result():
    import threading

    import strata
    from strata.core.runner import LiveTally
    from strata.results import Results

    job = strata.Job(ion=strata.Ion(species="B", energy_keV=20),
                     target=[strata.Layer(name="Si", thickness="300 nm", elements=[strata.Element(element="Si")])],
                     simulation=strata.Simulation(mode="full", ions=600, threads=2))
    live = LiveTally()
    assert live.snapshot() is None
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("res", strata.run(job, live=live)))
    t.start()
    t.join()
    snap = live.snapshot()
    final = out["res"]
    assert snap.n_ions == final.n_ions == 600
    r = Results(snap)
    assert abs(r.range_stats["projected"]["mean"] - final.range_stats["projected"]["mean"]) < 1e-9
    assert abs(r.damage()["vacancies_per_ion"] - final.damage()["vacancies_per_ion"]) < 1e-9
