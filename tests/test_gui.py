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

    os.environ["STRATA_LIBRARY"] = str(tmp_path_factory.mktemp("library"))
    os.environ["STRATA_NO_UPDATE_CHECK"] = "1"  # tests never ask GitHub
    cfg = str(tmp_path_factory.mktemp("config"))
    os.environ["APPDATA"] = cfg  # STRATA's own settings file, kept out of the real one
    os.environ["XDG_CONFIG_HOME"] = cfg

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
         "output": {"formats": ["json", "csv"], "fluence_cm2": 1e15, "project": "Ruby", "experiment": "Series A"},
         "notes": "two lines\nof notes", "tags": ["a", "b"]}
    ed = JobEditor()
    ed.set_dict(d)
    out = ed.to_dict()
    assert out["notes"] == d["notes"] and out["tags"] == d["tags"]
    assert (out["output"]["project"], out["output"]["experiment"]) == ("Ruby", "Series A")
    assert out["ion"] == d["ion"]
    assert out["target"] == d["target"]
    assert out["simulation"] == d["simulation"]
    assert out["output"]["fluence_cm2"] == 1e15
    assert sorted(out["output"]["formats"]) == ["csv", "json"]
    job = ed.job()
    assert job.target[1].thickness_A > 0  # 'auto' resolved


def test_run_from_the_window(app, tmp_path, quiet_dialogs):
    from strata import library as L
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    w.editor.ions.setValue(300)
    w.editor.project.setCurrentText("Test project")
    w.editor.experiment.setCurrentText("First tests")
    w.editor.notes.setPlainText("a note")
    w.editor.fluence.setText("1e14")
    w.run()
    _wait(app, lambda: not w.worker.busy())
    app.processEvents()
    assert w.last_res is not None and w.last_res.n_ions == 300
    saved = w.last_saved
    assert saved is not None and (saved / "report.html").exists() and (saved / L.RAW).exists()
    assert saved.parent.name == "First tests" and saved.parent.parent.name == "Test project"
    assert L.read_json(saved / L.RUN_META)["notes"] == "a note"
    assert any(e.path == saved for e in w.library.lib.entries())
    # reopen it from the library
    w.results.clear()
    w.open_run_folder(saved)
    assert w.last_res.n_ions == 300 and w.results.chart.series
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


def test_molecule_from_the_window(app, quiet_dialogs):
    from strata.gui.window import MainWindow
    from strata.molecule import MolecularResults

    w = MainWindow()
    w.new_job()
    d = w.editor.to_dict()
    d["ion"] = {"species": "13CO2", "energy_keV": 30}
    d["simulation"] = {"mode": "full", "ions": 200, "seed": 3}
    d["output"].update(project="Molecules", experiment="CO2", fluence_cm2=1e12)
    w.editor.set_dict(d)
    app.processEvents()
    assert "8.6" in w.editor.species_info.text() and not w.editor.mass.isEnabled()
    w.run()
    _wait(app, lambda: not w.worker.busy())
    app.processEvents()
    assert isinstance(w.last_res, MolecularResults) and w.last_res.n_molecules == 200
    for i in range(w.results.view.count()):
        w.results.view.setCurrentIndex(i)
        app.processEvents()
        assert w.results.chart.series, w.results.view.itemData(i)
    w.results.tabs.setCurrentIndex(2)
    app.processEvents()
    w.open_run_folder(w.last_saved)
    assert isinstance(w.last_res, MolecularResults) and w.last_res.n_molecules == 200
    assert not quiet_dialogs
    w.close()


def test_batch_from_the_window(app, tmp_path, quiet_dialogs):
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    w.editor.ions.setValue(200)
    w.editor.project.setCurrentText("Test project")
    w.editor.experiment.setCurrentText("Batches")
    w.batch.set_sweep({"parameters": {"ion.energy_keV": [10, 40], "ion.species": ["B", "P"]}})
    assert w.batch.n_runs() == 4
    w.run_batch()
    _wait(app, lambda: not w.bworker.busy())
    app.processEvents()
    assert len(w.batch.runs) == 4
    assert (w.batch.outdir / "batch_report.html").exists()
    assert (w.batch.outdir / "batch.toml").exists() and (w.batch.outdir / "strata_run.json").exists()
    assert any(e.kind == "batch" for e in w.library.lib.entries())
    for i in range(w.batch.metric.count()):
        w.batch.metric.setCurrentIndex(i)
        app.processEvents()
    assert not quiet_dialogs
    w.close()


def test_library_compare(app, quiet_dialogs):
    from strata import library as L
    from strata.gui.library_tab import LibraryTab
    from strata.gui.window import MainWindow

    w = MainWindow()
    for e_keV in (20, 60):
        w.new_job()
        w.editor.ions.setValue(200)
        w.editor.energy.setValue(e_keV)
        w.editor.project.setCurrentText("Compare")
        w.editor.experiment.setCurrentText("Energies")
        w.run()
        _wait(app, lambda: not w.worker.busy())
        app.processEvents()
    tab: LibraryTab = w.library
    tab._scope = ("experiment", "Compare", "Energies")
    tab.refresh()
    assert tab.table.rowCount() == 2
    tab.table.selectAll()
    app.processEvents()
    assert tab.details.currentIndex() == 2
    labels = [tab.c_diff.item(r, 0).text() for r in range(tab.c_diff.rowCount())]
    assert "Energy (keV)" in labels and "Projected range (nm)" in labels
    assert len(tab.c_chart.series) == 2
    # notes typed in the details are saved to the run record
    tab.table.selectRow(0)
    app.processEvents()
    tab.d_notes.setPlainText("checked against SIMS")
    tab._save_notes()
    assert L.read_json(tab._current.path / L.RUN_META)["notes"] == "checked against SIMS"
    tab.search.setText("SIMS")
    assert tab.table.rowCount() == 1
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


def test_update_bar_and_restart(app, monkeypatch, quiet_dialogs):
    from PySide6.QtWidgets import QApplication

    from strata import updates
    from strata.gui.update_ui import UpdateDialog
    from strata.gui.window import MainWindow

    class Fake:
        kind = "fake"
        applied = 0

        def describe(self):
            return "a fake source"

        def check(self, interactive=False):
            return updates.UpdateInfo("fake", "a fake source", current="0.3.0", latest="0.4.0", available=True,
                                      notes="## 0.4.0\n- better", key="0.4.0")

        def apply(self, info, log=None):
            log("installing the wheel")
            Fake.applied += 1
            return "0.4.0"

    monkeypatch.setattr(updates, "detect_source", lambda: Fake())
    w = MainWindow()
    assert w.update_bar.isHidden()
    w.updater.check()
    _wait(app, lambda: not w.update_bar.isHidden())
    assert "0.4.0 is available" in w.update_bar.text.text() and not w.update_bar.update_btn.isHidden()
    w.install_update()
    _wait(app, lambda: not w._installing)
    assert Fake.applied == 1 and not w.update_bar.restart_btn.isHidden()
    assert "0.4.0 is installed" in w.update_bar.text.text()
    d = UpdateDialog(w, w.updater)  # Help > Check for updates
    _wait(app, lambda: d.info is not None)
    assert not d.update_btn.isHidden() and "0.4.0" in d.status.text()
    d.auto.setChecked(False)
    d.reject()
    assert updates.settings()["auto_check"] is False
    spawned = []
    monkeypatch.setattr(updates, "spawn_detached", lambda cmd: spawned.append(cmd))
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    w.restart()
    assert spawned and spawned[0][-2:] == ["-m", "strata.gui"]
    assert not quiet_dialogs


def test_update_deferred_until_close(app, monkeypatch, quiet_dialogs):
    """Windows: a running strata-gui.exe cannot be replaced, so the update finishes once the app closes."""
    from PySide6.QtWidgets import QApplication

    from strata import updates
    from strata.gui.window import MainWindow

    class Busy:
        kind = "fake"

        def describe(self):
            return "a fake source"

        def check(self, interactive=False):
            return updates.UpdateInfo("fake", "a fake source", current="0.3.0", latest="0.4.0", available=True,
                                      key="0.4.1")

        def apply(self, info, log=None):
            raise updates.RestartNeeded(["--upgrade", "w.whl"], "strata-gui.exe is running", version="0.4.0")

    monkeypatch.setattr(updates, "detect_source", lambda: Busy())
    monkeypatch.setattr(updates, "preload_modules", lambda: None)
    handed, spawned = [], []
    monkeypatch.setattr(updates, "finish_after_exit", lambda r, restart=None, **k: handed.append((r, restart)))
    monkeypatch.setattr(updates, "spawn_detached", lambda cmd: spawned.append(cmd))
    monkeypatch.setattr(QApplication, "quit", staticmethod(lambda: None))
    w = MainWindow()
    w.updater.check()
    _wait(app, lambda: not w.update_bar.isHidden())
    w.install_update()
    _wait(app, lambda: not w._installing)
    assert w._pending_install is not None and "ready" in w.update_bar.text.text()
    assert not w.update_bar.restart_btn.isHidden()
    w.restart()
    assert len(handed) == 1 and handed[0][0].version == "0.4.0" and handed[0][1][-2:] == ["-m", "strata.gui"]
    assert not spawned  # the helper starts STRATA again once the update is in
    assert not quiet_dialogs
