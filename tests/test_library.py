"""The library: filing runs by project and experiment, reopening, moving, importing."""

import json

import pytest

import strata
from strata import library as L


def _job(e=20, ions=150, mode="quick"):
    return strata.Job(ion=strata.Ion(species="B", energy_keV=e),
                      target=[strata.Layer(name="Si", thickness="300 nm", elements=[strata.Element(element="Si")])],
                      simulation=strata.Simulation(mode=mode, ions=ions))


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("STRATA_LIBRARY", str(tmp_path / "lib"))
    return L.Library().scan()


def test_save_scan_reopen(lib):
    job = _job()
    res = strata.run(job)
    folder = lib.new_run_dir(job, "Ruby implants", "Cr: fluence series", label="S12 match")
    assert folder.parent.name == "Cr- fluence series"  # ':' is not allowed in Windows folder names
    assert folder.name.endswith("_B20keV_Si_quick_S12-match")  # kept whole: this library folder is not deep
    meta = L.save_run(res, folder, ["json"], 1e15, "Ruby implants", "Cr: fluence series", "S12 match", "note", ["x"])
    assert meta["results"]["rp_nm"] > 0 and meta["status"] == "complete"
    lib.scan()
    (e,) = lib.entries()
    assert (e.project, e.experiment, e.title) == ("Ruby implants", "Cr: fluence series", "S12 match")
    assert e.matches("b 20 kev s12") and not e.matches("phosphorus")
    back = L.load_results(folder)
    assert back.n_ions == res.n_ions
    assert abs(back.range_stats["projected"]["mean"] - res.range_stats["projected"]["mean"]) < 1e-3
    assert lib.find(folder.name[:20]).path == e.path


def test_move_delete_restore_rename(lib):
    job = _job()
    res = strata.run(job)
    f = lib.new_run_dir(job, "P", "A")
    L.save_run(res, f, ["json"], project="P", experiment="A")
    lib.scan()
    e = lib.entries()[0]
    lib.move(e, "P", "B")
    assert [x.name for x in lib.project("P").experiments] == ["A", "B"]
    assert lib.experiment("P", "B").entries[0].meta["experiment"] == "B"
    lib.delete(lib.experiment("P", "B").entries[0].path)
    assert len(lib.deleted) == 1 and not lib.entries()
    lib.restore(lib.deleted[0])
    assert len(lib.entries()) == 1 and not lib.deleted
    lib.rename_folder("project", lib.project("P").path, "Project P")
    assert lib.entries()[0].project == "Project P"
    assert lib.entries()[0].meta["project"] == "Project P"


def test_differences():
    d = L.job_differences([_job(20), _job(50), _job(50, ions=300)])
    assert ("Energy (keV)", [20.0, 50.0, 50.0]) in d
    assert ("Ions", [150, 150, 300]) in d
    assert all(lab != "Title" for lab, _ in d)


def test_import_and_cli(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from strata.cli import main

    monkeypatch.setenv("STRATA_LIBRARY", str(tmp_path / "lib"))
    job_file = tmp_path / "b.toml"
    from strata.io import save_job

    save_job(_job(ions=100), job_file)
    r = CliRunner().invoke(main, ["run", str(job_file), "-q", "-p", "Dopants", "-e", "Boron", "--notes", "hello",
                                  "--json"])
    assert r.exit_code == 0, r.output
    out = json.loads(r.output)
    assert out["library"]["project"] == "Dopants"
    r = CliRunner().invoke(main, ["run", str(job_file), "-q", "-o", str(tmp_path / "plain")])
    assert r.exit_code == 0
    r = CliRunner().invoke(main, ["library", "import", str(tmp_path / "plain"), "-p", "Dopants", "-e", "Old"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(main, ["library", "list", "--json"])
    runs = json.loads(r.output)["runs"]
    assert {x["experiment"] for x in runs} == {"Boron", "Old"}
    assert any(x["notes"] == "hello" for x in runs)
    r = CliRunner().invoke(main, ["library", "note", runs[0]["id"], "more", "--append", "--tag", "t1"])
    assert r.exit_code == 0, r.output
    assert "t1" in json.loads(r.output)["tags"]
