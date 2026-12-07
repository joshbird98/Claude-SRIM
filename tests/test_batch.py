import json

import pytest
from click.testing import CliRunner

import strata
from strata.batch import Sweep, _set_path, expand, read_batch_file, run_id
from strata.cli import main

BASE = {
    "ion": {"species": "B", "energy_keV": 20},
    "target": [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}],
    "simulation": {"ions": 150, "threads": 2},
}


def test_expand_product_and_zip():
    runs = expand(BASE, Sweep(parameters={"ion.energy_keV": [10, 20, 40], "ion.species": ["B", "P"]}))
    assert len(runs) == 6
    assert {(p["ion.energy_keV"], p["ion.species"]) for p, _ in runs} == {(e, s) for e in (10, 20, 40) for s in "BP"}
    assert runs[0][1].ion.energy_keV == 10 and runs[0][1].ion.resolved()["symbol"] == "B"
    z = expand(BASE, Sweep(parameters={"ion.energy_keV": [10, 20], "ion.angle_deg": [0, 7]}, combine="zip"))
    assert [(p["ion.energy_keV"], p["ion.angle_deg"]) for p, _ in z] == [(10, 0), (20, 7)]
    with pytest.raises(ValueError):
        expand(BASE, Sweep(parameters={"ion.energy_keV": [10, 20], "ion.angle_deg": [0]}, combine="zip"))


def test_auto_thickness_follows_energy():
    lo = expand(BASE, Sweep(parameters={"ion.energy_keV": [10]}))[0][1]
    hi = expand(BASE, Sweep(parameters={"ion.energy_keV": [200]}))[0][1]
    assert hi.target[0].thickness_A > 5 * lo.target[0].thickness_A


def test_set_path_into_layers():
    d = {"target": [{"name": "a", "thickness": 1, "elements": [{"element": "Si", "Ed": 15}]}]}
    _set_path(d, "target.0.thickness", "50 nm")
    _set_path(d, "target[0].elements[0].Ed", 20)
    assert d["target"][0]["thickness"] == "50 nm" and d["target"][0]["elements"][0]["Ed"] == 20
    assert run_id(3, {"ion.energy_keV": 50.0, "ion.species": "B"}) == "003_50keV_B"


def test_read_batch_file_and_run_rejects_sweep(tmp_path):
    f = tmp_path / "s.toml"
    f.write_text('[ion]\nspecies = "B"\nenergy_keV = 10\n[[target]]\nname = "Si"\nthickness = "auto"\n'
                 'elements = [{element = "Si"}]\n[simulation]\nions = 100\n[sweep]\n"ion.energy_keV" = [5, 10]\n')
    base, sweep = read_batch_file(f)
    assert sweep.parameters == {"ion.energy_keV": [5, 10]} and "sweep" not in base
    from strata.io import load_job

    with pytest.raises(ValueError, match="strata batch"):
        load_job(f)


def test_run_batch_writes_summary_and_reports(tmp_path):
    f = tmp_path / "s.json"
    f.write_text(json.dumps({**BASE, "sweep": {"ion.energy_keV": [10, 40], "ion.species": ["B", "P"]}}))
    res = strata.run_batch([str(f)], tmp_path / "out")
    assert len(res.runs) == 4
    out = tmp_path / "out"
    for name in ("batch_summary.csv", "batch_summary.json", "batch_summary.xlsx", "batch_report.html"):
        assert (out / name).is_file()
    for r in res.runs:
        assert (out / r["folder"] / "report.html").is_file()
        assert (out / r["folder"] / "summary.json").is_file()
    rp = {(r["params"]["ion.species"], r["params"]["ion.energy_keV"]): r["metrics"]["rp_nm"] for r in res.runs}
    assert rp[("B", 40)] > rp[("B", 10)] and rp[("B", 40)] > rp[("P", 40)]
    html = (out / "batch_report.html").read_text(encoding="utf-8")
    assert '"kind":"batch"' in html and '"numeric_param":"ion.energy_keV"' in html


def test_cli_new_sweep_and_batch_json(tmp_path):
    r = CliRunner()
    f = tmp_path / "sweep.toml"
    res = r.invoke(main, ["new", "-i", "B", "-e", "10,30", "-t", "Si", "-n", "120", "-o", str(f)])
    assert res.exit_code == 0, res.output
    assert "[sweep]" in f.read_text() and 'thickness = "auto"' in f.read_text()
    res = r.invoke(main, ["batch", str(f), "-o", str(tmp_path / "b"), "--json", "-q", "-f", "json"])
    assert res.exit_code == 0, res.output
    s = json.loads(res.output)
    assert len(s["runs"]) == 2 and s["parameters"] == ["ion.energy_keV"]
    res = r.invoke(main, ["schema", "--batch"])
    assert res.exit_code == 0 and "sweep" in res.output


def test_run_report_is_written(tmp_path):
    from strata.output import write_outputs

    job = strata.Job.model_validate(BASE)
    files = write_outputs(strata.run(job), tmp_path, ["json", "report"], fluence_cm2=1e15)
    assert "report.html" in files
    html = (tmp_path / "report.html").read_text(encoding="utf-8")
    assert '"kind":"run"' in html and "Peak concentration" in html


def test_batch_from_a_dict_with_callbacks_and_stop(tmp_path):
    import threading

    from strata.batch import run_batch

    src = {"ion": {"species": "B", "energy_keV": 10},
           "target": [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}],
           "simulation": {"mode": "quick", "ions": 100},
           "sweep": {"parameters": {"ion.energy_keV": [5, 10, 20]}}}
    started, done = [], []
    res = run_batch(src, tmp_path / "b", formats=["json"], on_run_start=lambda i, n, job: started.append((i, n)),
                    on_run_done=lambda i, n, run: done.append(run["id"]))
    assert started == [(1, 3), (2, 3), (3, 3)]
    assert len(done) == 3 and (tmp_path / "b" / "batch_summary.csv").exists()

    stop = threading.Event()
    res = run_batch(src, tmp_path / "s", formats=["json"], stop_event=stop,
                    on_run_done=lambda i, n, run: stop.set())
    assert len(res.runs) == 1 and res.planned == 3


def test_batch_writes_each_run_while_the_next_simulates(tmp_path):
    import threading

    from strata.batch import run_batch

    src = {"ion": {"species": "B", "energy_keV": 10},
           "target": [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}],
           "simulation": {"mode": "quick", "ions": 200},
           "sweep": {"parameters": {"ion.energy_keV": [5, 10, 20, 40]}}}
    events, lock = [], threading.Lock()

    def note(kind):
        def f(i, n, run):
            with lock:
                events.append((kind, i, threading.current_thread().name, run.get("saved")))
        return f

    status = []
    res = run_batch(src, tmp_path / "b", formats=["json", "csv", "report"], on_run_done=note("done"),
                    on_run_saved=note("saved"), on_status=status.append)
    assert [i for k, i, *_ in events if k == "done"] == [1, 2, 3, 4]
    assert [i for k, i, *_ in events if k == "saved"] == [1, 2, 3, 4]
    for kind, i, thread, saved in events:  # simulated in the batch's thread, written in the writer's
        assert saved is (kind == "saved") and (thread == "strata-batch-save") is (kind == "saved")
    assert events.index(("saved", 4, "strata-batch-save", True)) > events.index(("done", 4, "MainThread", False))
    for r in res.runs:
        assert r["saved"] and (tmp_path / "b" / r["folder"] / "summary.json").is_file()
        assert (tmp_path / "b" / r["report"]).is_file()
    assert status[-1].startswith("Writing the batch summary")
    summary = json.loads((tmp_path / "b" / "batch_summary.json").read_text())
    assert all("saved" not in r and "profile" not in r for r in summary["runs"])


def test_batch_write_error_stops_the_batch(tmp_path, monkeypatch):
    import strata.output

    from strata.batch import run_batch

    real = strata.output.write_outputs
    calls = []

    def flaky(res, outdir, *a, **k):
        calls.append(outdir)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(res, outdir, *a, **k)

    monkeypatch.setattr(strata.output, "write_outputs", flaky)
    src = {"ion": {"species": "B", "energy_keV": 10},
           "target": [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}],
           "simulation": {"mode": "quick", "ions": 100},
           "sweep": {"parameters": {"ion.energy_keV": [5, 10, 20, 40, 80]}}}
    with pytest.raises(OSError, match="disk full"):
        run_batch(src, tmp_path / "b", formats=["json"])
    assert (calls[0] / "summary.json").is_file()  # the run before the failure is written
    assert len(calls) < 5  # and the batch did not go on to the end
