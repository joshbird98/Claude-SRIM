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
