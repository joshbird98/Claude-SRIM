"""Where STRATA draws its lines: physics limits, memory, big targets and molecules, bad files."""

import json
import time

import numpy as np
import pytest

import strata
from strata.model import describe_errors, with_changes

SI = [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}]


def _job(ion=None, sim=None, target=None, output=None):
    d = {"ion": ion or {"species": "B", "energy_keV": 20}, "target": SI if target is None else target}
    if sim:
        d["simulation"] = sim
    if output:
        d["output"] = output
    return strata.Job.model_validate(d)


def _message(**kw):
    with pytest.raises(Exception) as e:
        _job(**kw)
    return describe_errors(e.value)


# ----------------------------------------------------------------------------- the physics' range
def test_energy_limits_per_atom():
    assert "below 10 eV" in _message(ion={"species": "B", "energy_keV": 0.005})
    _job(ion={"species": "B", "energy_keV": 0.01})  # 10 eV: SRIM's own lowest
    assert "each C atom gets 1.67 eV" in _message(ion={"species": "C60", "energy_keV": 0.1})
    assert "1 GeV per nucleon" in _message(ion={"species": "H", "energy_keV": 2e6})
    _job(ion={"species": "U", "energy_keV": 1e6})  # 1 GeV of uranium is only 4 MeV per nucleon


def test_ion_names():
    assert _job(ion={"species": "proton", "energy_keV": 100}).ion.species == "H"
    assert _job(ion={"species": "Alpha", "energy_keV": 2000}).ion.species == "He"
    assert _job(ion={"species": " N 2 ", "energy_keV": 10}).ion.is_molecule
    assert "proton or phosphorus" in _message(ion={"species": "p", "energy_keV": 100})
    assert "leave out the charge ('Si-' → 'Si')" in _message(ion={"species": "Si-", "energy_keV": 10})
    assert "leave out the charge" in _message(ion={"species": "N2+", "energy_keV": 10})
    assert _job(ion={"species": "B-11", "energy_keV": 10}).ion.resolved()["mass"] == pytest.approx(11.0093, abs=1e-3)
    assert "did you mean CO2 or Co2?" in _message(ion={"species": "co2", "energy_keV": 10})
    assert "no ion given" in _message(ion={"species": "", "energy_keV": 10})
    assert "up to 100" in _message(ion={"species": "C101", "energy_keV": 100})


def test_settings_that_would_break_the_engine():
    assert "seed" in _message(sim={"seed": 2**63})  # would overflow the engine's 64-bit seed
    assert "recoil final energy" in _message(sim={"mode": "full", "recoil_final_energy_eV": -5})  # divided by zero
    assert "replacement energy" in _message(sim={"replacement_energy_eV": 5000})  # every ion stopped at once
    assert "depth bins" in _message(sim={"depth_bins": 20000})
    assert "must be below its energy" in _message(sim={"ion_final_energy_eV": 1e6})
    assert "above 1e+20" in _message(output={"fluence_cm2": 1e21})
    many = [{"name": f"L{i}", "thickness": "1 nm", "elements": [{"element": "Si"}]} for i in range(1001)]
    assert "up to 1000" in _message(target=many)
    assert "no layers" in _message(target=[])


def test_overrides_are_checked():
    job = _job()
    with pytest.raises(Exception, match="greater than 0"):
        with_changes(job, simulation={"ions": -5})
    assert with_changes(job, simulation={"ions": 77}).simulation.ions == 77


# ----------------------------------------------------------------------------- memory
def test_runs_too_big_for_the_computer_are_refused(monkeypatch):
    from strata import diagnostics as D
    from strata.core import runner

    monkeypatch.setattr(D, "memory_info", lambda: (4 * 2**30, 2 * 2**30))
    with pytest.raises(runner.RunTooBig, match="Use fewer ions"):
        strata.run(_job(sim={"ions": 100_000_000}))
    with pytest.raises(runner.RunTooBig, match="cascade stack size"):
        strata.run(_job(sim={"mode": "full", "ions": 10, "max_recoils": 100_000_000}))
    est = runner.memory_estimate(_job(sim={"mode": "quick", "ions": 1000}))
    assert est["stacks"] == 0 and est["sputter"] == 0  # quick runs follow no recoils
    cores = runner.default_threads()
    assert runner.effective_threads(10_000, 10**9) == 4 * cores  # never more than four per core
    assert runner.effective_threads(0, 10**9) == cores and runner.effective_threads(0, 1) == 1


def test_live_preview_samples_big_runs(monkeypatch):
    import threading

    from strata.core import runner
    from strata.results import Results

    monkeypatch.setattr(runner, "LIVE_MAX_IONS", 1000)
    live = runner.LiveTally()
    job = _job(sim={"mode": "ions-only", "ions": 40000, "threads": 2})
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("res", strata.run(job, live=live)))
    t.start()
    t.join()
    snap = live.snapshot()
    assert snap.n_ions == 40000 and len(snap.ion_rec) <= 1100
    r = Results(snap)
    assert r.fractions["backscattered"] == pytest.approx(out["res"].fractions["backscattered"], abs=0.03)


# ----------------------------------------------------------------------------- big targets and molecules
def test_a_thousand_layers_prepare_quickly():
    from strata.core.prepare import prepare

    layers = [{"name": f"L{i}", "thickness": "1 nm", "elements": [{"element": "Si" if i % 3 else "Ge"}]}
              for i in range(1000)]
    t = time.perf_counter()
    prep = prepare(_job(target=layers, sim={"ions": 20}))
    assert time.perf_counter() - t < 10  # was a minute and 2.5 GB
    assert prep.arrays["se_tab"].shape[0] == 3  # one row per kind of moving atom: B, Si, Ge
    res = strata.run(_job(target=layers, sim={"ions": 30, "threads": 2}))
    assert res.n_ions == 30 and len(res.profiles()) == 8 + 4 * 1000


def test_layer_lookup_matches_a_scan():
    from strata.core.kernel import _layer_of

    x1 = np.cumsum(np.random.default_rng(2).uniform(1, 30, 200))
    for x in np.random.default_rng(3).uniform(-5, x1[-1] + 50, 2000):
        want = next((L for L in range(len(x1)) if x < x1[L]), len(x1) - 1)
        assert _layer_of(x, x1, len(x1)) == want
    for x in (0.0, x1[0], x1[57], x1[-1]):  # on a boundary: the next layer
        want = next((L for L in range(len(x1)) if x < x1[L]), len(x1) - 1)
        assert _layer_of(x, x1, len(x1)) == want


def test_profiles_are_worked_out_once_and_shared_read_only():
    res = strata.run(_job(sim={"ions": 100, "threads": 2}))
    a, b = res.profile("ions"), res.profile("ions")
    assert a is b
    with pytest.raises(ValueError):
        a.values[0] = 1.0  # shared, so nobody may change it in place


def test_big_molecules_use_a_sample_of_pairs(monkeypatch):
    from strata import molecule as M

    res = strata.run(_job(ion={"species": "C20", "energy_keV": 40}, sim={"mode": "ions-only", "ions": 200}))
    full = res.sibling_distances()["C–C"]["r"].size
    assert full > 190 * 20 * 19 // 2 * 0.8
    assert res.sibling_distances() is res.sibling_distances()  # worked out once
    monkeypatch.setattr(M, "MAX_SIBLING_PAIRS", 1900)  # 10 molecules' worth of pairs
    assert res._sibling_distances()["C–C"]["r"].size <= 1900


def test_fluence_warnings():
    from strata.output.tables import fluence_warnings, summary_dict

    res = strata.run(_job(ion={"species": "Ar", "energy_keV": 5}, sim={"mode": "full", "ions": 200, "threads": 2}))
    assert fluence_warnings(res, 1e13) == []
    w = fluence_warnings(res, 1e17)
    assert any("of the target's atoms at the peak" in x for x in w) and any("sputtering would remove" in x for x in w)
    assert any("of the target's atoms" in x for x in summary_dict(res, 1e17)["warnings"])


# ----------------------------------------------------------------------------- library files
def test_library_survives_bad_metadata(tmp_path):
    from strata import library as L

    lib = L.Library(tmp_path)
    x = lib.ensure_experiment("Broken", "Meta")
    for name, text in (("a", "{oops"), ("b", '{"title": 5, "created": null, "tags": "x", "energy_keV": "fast"}'),
                       ("c", "[1, 2]")):
        (x / name).mkdir()
        (x / name / L.RUN_META).write_text(text)
    entries = lib.scan().entries()  # sorting by a missing date used to raise
    assert [e.title for e in entries if e.path.name == "b"] == ["5"]
    assert all(isinstance(e.search_text(), str) for e in entries)


def test_library_paths_stay_under_windows_limit(tmp_path):
    from strata import library as L

    job = _job()
    for depth in (40, 72, 110):  # Documents; a OneDrive folder; deeper still
        root = tmp_path.anchor + "x" * (depth - len(tmp_path.anchor))  # an absolute path this long
        for kind in ("run", "batch"):
            n_p, n_x, n_r = L.name_limits(root, kind)
            run = L.run_folder_name(job, label="L" * 200, kind=kind, batch_title="T" * 200, n=n_r)
            longest = (len(root) + 1 + len(L.safe_name("P" * 150, n_p)) + 1 + len(L.safe_name("E" * 150, n_x)) + 1
                       + len(run) + 3 + L.INNER_PATH[kind])
            assert longest <= L.MAX_PATH, (depth, kind, longest)
    assert L.name_limits(tmp_path.anchor + "x" * 37, "run") == (40, 40, 64)  # a usual library loses nothing


# ----------------------------------------------------------------------------- the command line
def test_cli_checks_overrides_and_ion_names(tmp_path):
    from click.testing import CliRunner

    from strata.cli import main

    f = tmp_path / "j.json"
    f.write_text(json.dumps({"ion": {"species": "B", "energy_keV": 20}, "target": SI}))
    r = CliRunner().invoke(main, ["run", str(f), "--ions", "-5", "-q", "-o", str(tmp_path / "o")])
    assert r.exit_code != 0 and "greater than 0" in r.output
    r = CliRunner().invoke(main, ["stopping", "p", "Si"])
    assert r.exit_code != 0 and "proton or phosphorus" in r.output
    r = CliRunner().invoke(main, ["stopping", "proton", "Si", "--points", "3"])
    assert r.exit_code == 0 and r.output.startswith("H ")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"ion": {"species": "B", "energy_keV": "fast"}, "target": SI}))
    r = CliRunner().invoke(main, ["run", str(bad)])
    assert r.exit_code != 0 and "ion › energy keV" in r.output and "pydantic.dev" not in r.output
