"""Smoke tests for the desktop app (skipped when PySide6/pyqtgraph are not installed)."""

import os
import time

import pytest

pytest.importorskip("PySide6.QtWidgets")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    # keep the test settings out of the user's registry / config folder
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path_factory.mktemp("settings")))
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    return a


def _wait(app, cond, timeout=300):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.01)
    assert cond(), "timed out"


@pytest.fixture
def quiet_dialogs(monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    seen = []
    for name in ("warning", "critical", "information"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, _n=name, **k: seen.append((_n, a[1:]))))
    return seen


def test_composition_helpers():
    from strata.gui.editor import formula_of, parse_composition

    assert parse_composition("Al2O3") == [("Al", 2.0), ("O", 3.0)]
    assert parse_composition("28Si") == [("Si-28", 1.0)]
    assert parse_composition("C5H8O2") == [("C", 5.0), ("H", 8.0), ("O", 2.0)]
    with pytest.raises(Exception):
        parse_composition("Xx2")
    els = [{"element": e, "fraction": f} for e, f in parse_composition("SiO2")]
    assert formula_of(els) == "SiO2"
    assert formula_of([{"element": "Si-28", "fraction": 1.0}]) == "28Si"


def test_editor_round_trip(app):
    from strata.gui.editor import JobEditor

    d = {"title": "test", "ion": {"species": "Si-28", "energy_keV": 30.0, "angle_deg": 7.0},
         "target": [{"name": "Oxide", "thickness": "20 nm", "density": 2.2,
                     "elements": [{"element": "Si", "fraction": 1.0}, {"element": "O", "fraction": 2.0, "Ed": 20.0}]},
                    {"name": "Si", "thickness": "auto", "elements": [{"element": "Si", "fraction": 1.0}]}],
         "simulation": {"mode": "full", "ions": 1234, "seed": 7, "straggling": "bohr", "cascade_model": "lin2023"},
         "output": {"formats": ["json", "csv"], "fluence_cm2": 1e15}}
    ed = JobEditor()
    ed.set_dict(d)
    out = ed.to_dict()
    assert out["ion"] == d["ion"]
    assert out["target"] == d["target"]
    assert out["simulation"] == d["simulation"]
    assert out["output"]["fluence_cm2"] == 1e15
    assert sorted(out["output"]["formats"]) == ["csv", "json"]
    job = ed.job()
    assert job.target[1].thickness_A > 0  # 'auto' resolved


def test_run_from_the_window(app, tmp_path, quiet_dialogs):
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    w.editor.ions.setValue(300)
    w.editor.save_dir.setText(str(tmp_path))
    w.editor.fluence.setText("1e14")
    w.run()
    _wait(app, lambda: not w.worker.busy())
    app.processEvents()
    assert w.last_res is not None and w.last_res.n_ions == 300
    assert w.last_saved is not None and (w.last_saved / "report.html").exists()
    assert w.results.tiles._tiles[0].value.text().endswith("nm")
    for i in range(w.results.view.count()):  # every profile view draws
        w.results.view.setCurrentIndex(i)
        app.processEvents()
        assert w.results.chart.series
    w.results.tabs.setCurrentIndex(2)
    app.processEvents()
    assert not quiet_dialogs
    w.editor.species.setText("Qq")
    w.run()
    assert quiet_dialogs and quiet_dialogs[-1][0] == "warning"
    w.close()


def test_batch_from_the_window(app, tmp_path, quiet_dialogs):
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    w.editor.ions.setValue(200)
    w.batch.set_sweep({"parameters": {"ion.energy_keV": [10, 40], "ion.species": ["B", "P"]}})
    assert w.batch.n_runs() == 4
    w.batch.folder.setText(str(tmp_path))
    w.run_batch()
    _wait(app, lambda: not w.bworker.busy())
    app.processEvents()
    assert len(w.batch.runs) == 4
    assert (w.batch.outdir / "batch_report.html").exists()
    for i in range(w.batch.metric.count()):
        w.batch.metric.setCurrentIndex(i)
        app.processEvents()
    assert not quiet_dialogs
    w.close()


def test_stopping_tab(app):
    from strata.gui.editor import default_job_dict
    from strata.gui.stopping_tab import StoppingTab

    t = StoppingTab()
    t.show()
    t.set_job(default_job_dict())
    for i in range(t.unit.count()):
        t.unit.setCurrentIndex(i)
        app.processEvents()
        assert len(t.chart.series) == 3
    t.close()
