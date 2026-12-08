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
    assert parse_composition("TiD2") == [("Ti", 1.0), ("H-2", 2.0)]  # D and T are hydrogen isotopes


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
    _wait(app, lambda: not w.worker.busy() and not w.worker.saving())
    _wait(app, lambda: w.last_saved is not None)  # the files are written after the results are shown
    assert w.last_res is not None and w.last_res.n_ions == 300
    saved = w.last_saved
    assert "Saved in the library" in w.results.subheading.text() and w.a_report.isEnabled()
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
    _wait(app, lambda: not w.worker.busy() and not w.worker.saving())
    app.processEvents()
    assert isinstance(w.last_res, MolecularResults) and w.last_res.n_molecules == 200
    for i in range(w.results.view.count()):
        w.results.view.setCurrentIndex(i)
        app.processEvents()
        assert w.results.chart.series, w.results.view.itemData(i)
    w.results.tabs.setCurrentIndex(2)
    app.processEvents()
    _wait(app, lambda: w.last_saved is not None)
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
    stages = []
    w.bworker.stage.connect(stages.append)
    w.run_batch()
    _wait(app, lambda: not w.bworker.busy())
    app.processEvents()
    assert len(w.batch.runs) == 4 and all(r["saved"] for r in w.batch.runs)
    assert stages and stages[-1].startswith("Writing the batch summary")  # not a full bar standing still
    assert w.bar.maximum() == 1000 and w.batch.bar.maximum() == 1000  # the busy bars are reset
    assert (w.batch.outdir / "batch_report.html").exists()
    assert (w.batch.outdir / "batch.toml").exists() and (w.batch.outdir / "strata_run.json").exists()
    assert any(e.kind == "batch" for e in w.library.lib.entries())
    for i in range(w.batch.metric_box.count()):
        w.batch.metric_box.setCurrentIndex(i)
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
        _wait(app, lambda: not w.worker.busy() and not w.worker.saving())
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


def test_periodic_table_and_texts(app):
    from strata.gui.periodic import POS, PeriodicTable, pretty_formula, species_ok
    from strata.gui.setup_card import ion_texts

    assert sorted(POS) == list(range(1, 93)) and len(set(POS.values())) == 92
    t = PeriodicTable(cell=30)
    for z in (1, 2, 5, 14, 26, 57, 71, 72, 89, 92):
        assert t.z_at(t.rect_of(z).center()) == z
    assert pretty_formula("SiO2") == "SiO₂" and pretty_formula("28Si") == "²⁸Si" and pretty_formula("Si-28") == "²⁸Si"
    assert pretty_formula("13CO2") == "¹³CO₂" and pretty_formula("C22H10N2O5") == "C₂₂H₁₀N₂O₅"
    assert all(species_ok(x) for x in ("B", "boron", "10B", "Si-28", "N2", "13CO2", "D", "BF2"))
    assert not any(species_ok(x) for x in ("", "Xx", "Qq2", "B-99"))
    assert ion_texts("B", 50, 0)[:2] == ("B", "Boron · 11.01 u")
    assert ion_texts("10B", 50, 0)[0] == "¹⁰B" and ion_texts("D", 10, 0)[1].startswith("Deuterium")
    big, small, err = ion_texts("N2", 10, 0)
    assert big == "N₂" and small == "2 N at 5 keV" and not err
    assert ion_texts("Xx", 10, 0)[2]


def test_ion_picker(app):
    from strata.gui.periodic import IonPicker

    p = IonPicker()
    got = []
    p.chosen.connect(got.append)
    p.open(None or _anchor(), "B", ["13CO2", "P"])
    p.search.setText("13CO2")
    p._filter("13CO2")
    assert "molecule" in p.info.text()
    p._accept_text()
    p.open(_anchor(), "B", [])
    p.search.setText("si")  # an element by its symbol, case and all
    p._filter("si")
    p._accept_text()
    p.open(_anchor(), "B", [], typed="g")  # typing on the ion box carries on here
    assert p.search.text() == "g"
    p.table.clicked.emit(33)  # a click on arsenic
    assert got == ["13CO2", "Si", "As"]


def _anchor():
    from PySide6.QtWidgets import QPushButton

    b = QPushButton("anchor")
    b.resize(100, 30)
    return b


def test_target_picker(app):
    from strata.gui.editor import LayerEditor
    from strata.gui.periodic import TargetPicker

    L = LayerEditor()
    L.set_layers([{"name": "Si", "thickness": "auto", "elements": [{"element": "Si"}]}])
    p = TargetPicker(L)
    p.open(_anchor())
    # a material from the list brings its density
    item = next(p.mat_list.item(i) for i in range(p.mat_list.count())
                if (p.mat_list.item(i).data(256) or ("",))[0] == "Gallium nitride")
    p._material_clicked(item)
    assert L.to_list()[0]["elements"] == [{"element": "Ga", "fraction": 1.0}, {"element": "N", "fraction": 1.0}]
    assert L.layers[0]["density"] == 6.15
    # the table as a keypad: Si, O, O gives SiO2, which is a known material
    p.formula.setText("")
    for z in (14, 8, 8):
        p.table.clicked.emit(z)
    assert p.formula.text() == "SiO2" and L.layers[0]["density"] == 2.2
    # a cap layer on top, then another compound in it: its density no longer applies
    p._add_layer()
    assert len(L.layers) == 2 and L.current() == 0 and L.layers[0]["thickness"] == "10 nm"
    p.formula.setText("Al2O3")
    p._formula_edited("Al2O3")
    assert L.layers[0]["density"] == 3.98
    p.formula.setText("TiN")
    p._formula_edited("TiN")
    assert L.layers[0]["density"] is None and "density" in p.msg.text()
    p.thickness.setText("abc")
    p._thickness_edited("abc")
    assert p.thickness.property("bad") and L.layers[0]["thickness"] == "10 nm"
    p.thickness.setText("auto")  # only the substrate can be 'auto'
    p._thickness_edited("auto")
    assert L.layers[0]["thickness"] == "10 nm"
    assert L.summary() == ("TiN / SiO2", "10 nm on SiO2")
    p._remove_layer()
    assert len(L.layers) == 1


def test_estimate_and_changed_setup(app, quiet_dialogs):
    from strata.gui.window import MainWindow

    w = MainWindow()
    assert w._batch is None and w._library is None and w._stopping is None  # built when first opened
    w.new_job()
    _wait(app, lambda: w._last_preview is not None and not w.preview.busy() and w.preview.charts)
    app.processEvents()
    assert "Rp" in w.card.answer.big.text() and w.results.heading.text().startswith("Estimate")
    first = w._last_preview
    w.editor.energy.setValue(20)
    _wait(app, lambda: w._last_preview is not first and not w.preview.busy() and w.preview._pending is None)
    assert w._last_preview[0].job.ion.energy_keV == 20
    w.editor.ions.setValue(300)
    w.run()
    _wait(app, lambda: not w.worker.busy() and not w.worker.saving())
    app.processEvents()
    assert w._shown == "run" and w.results.stale.isHidden()
    w.editor.energy.setValue(25)
    app.processEvents()
    assert not w.results.stale.isHidden()
    w.editor.energy.setValue(20)  # back to what was run
    assert w.results.stale.isHidden()
    w.editor.energy.setValue(30)
    w._show_estimate()
    assert w._shown == "preview" and w.results.stale.isHidden()
    w.page_bar.setCurrentIndex(3)
    assert w._library is not None and w.card.isHidden()
    w.page_bar.setCurrentIndex(1)
    assert w._batch is not None and not w.card.isHidden()
    assert not quiet_dialogs
    w.close()


def test_normal_species():
    from strata.gui.periodic import normal_species

    assert [normal_species(x) for x in ("si", "boron", "10b", "Si-28", "N2", "D", "13CO2")] == \
        ["Si", "B", "10B", "28Si", "N2", "D", "13CO2"]


def test_new_tiles_keep_pop_ups_open(app):
    """A stat tile made visible before it had a parent was a window for a moment, which closed an open pop-up:
    the periodic table vanished when the first estimate came in."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QVBoxLayout, QWidget

    from strata.gui.widgets import TileGrid

    host = QWidget()
    grid = TileGrid(6)
    QVBoxLayout(host).addWidget(grid)
    host.show()
    pop = QFrame(host, Qt.WindowType.Popup)
    pop.resize(100, 100)
    pop.show()
    app.processEvents()
    assert pop.isVisible()
    grid.set_tiles([{"label": f"t{i}", "value": str(i)} for i in range(7)])
    app.processEvents()
    assert pop.isVisible() and not any(t.isWindow() for t in grid._tiles)
    assert grid._grid.getItemPosition(grid._grid.indexOf(grid._tiles[6]))[:2] == (1, 2)  # 4 + 3, not 6 + 1
    pop.close()
    host.close()


def test_loaded_job_updates_the_setup_bar(app, tmp_path, quiet_dialogs):
    """Opening a job sets the ion before the target: the target box must still show the new target."""
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    job = tmp_path / "cap.toml"
    job.write_text('[ion]\nspecies = "P"\nenergy_keV = 30\n\n[[target]]\nname = "SiO2"\nthickness = "20 nm"\n'
                   'density = 2.2\nelements = [{element = "Si", fraction = 1}, {element = "O", fraction = 2}]\n\n'
                   '[[target]]\nname = "Si"\nthickness = "auto"\nelements = [{element = "Si"}]\n', encoding="utf-8")
    w.open_path(job)
    assert w.card.target.big.text().replace("₂", "2") == "SiO2 / Si"
    assert w.card.chip.text == "P" and w.card.ion.big.text() == "Phosphorus"  # the symbol on its cell, the name
    assert len(w.card.stack.layers) == 2 and w.card.stack.layers[1][1] is None  # a film on a substrate
    w.show_page("Stopping powers")
    w.new_job()  # back to B into Si, with the stopping page on show
    assert w.stopping.layer.count() == 1 and "Si" in w.stopping.layer.itemText(0)
    assert not quiet_dialogs
    w.close()


def test_click_that_closes_a_picker_does_not_reopen_it(app):
    """On Windows the click that closes a pop-up also reaches the box under the mouse: clicking the ion box with
    its periodic table open must close the table, not close and reopen it."""
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.show()
    w.card.ion.click()
    p = w.card._ion_picker
    assert p is not None and p.isVisible()
    p.hide()  # as Qt does when you click outside it...
    w.card.ion.click()  # ...and then the click arrives at the ion box
    assert not p.isVisible()
    p.hidden_at -= 1.0  # a second later, a click opens it again
    w.card.ion.click()
    assert p.isVisible()
    p.hide()
    w.card.target.click()
    assert w.card._target_picker.isVisible()  # another box opens at once
    w.card._target_picker.hide()
    w.close()


def test_rail_and_ion_box(app):
    from strata.gui.setup_card import ion_parts
    from strata.gui.window import MainWindow

    assert ion_parts("10B", 20, 0) == {"chip": "¹⁰B", "z": 5, "number": "5", "error": False, "name": "Boron-10",
                                       "detail": "10.01 u"}
    mol = ion_parts("N2", 10, 0)
    assert mol["chip"] == "N₂" and mol["z"] == 7 and mol["name"] == "Molecule" and mol["detail"] == "2 N at 5 keV"
    bad = ion_parts("Qq", 10, 0)
    assert bad["error"] and bad["z"] == 0

    w = MainWindow()
    w.page_bar.buttons[3].click()  # Library: the whole window
    assert w.page_bar.currentIndex() == 3 and w.stack.currentIndex() == 3 and w.card.isHidden()
    w.page_bar.buttons[0].click()
    assert w.stack.currentIndex() == 0 and not w.card.isHidden()
    w.show_page("Stopping powers")
    assert w.page_bar.buttons[2].isChecked() and w._stopping is not None
    assert w.results.tabs.cornerWidget() is not None  # Report, Folder, Export, Save beside the result tabs
    w.close()


def test_window_refuses_runs_too_big_and_asks_about_big_ones(app, quiet_dialogs, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from strata import diagnostics as D
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    monkeypatch.setattr(D, "memory_info", lambda: (4 * 2**30, 1 * 2**30))
    w.editor.ions.setValue(200_000_000)
    w.run()
    assert not w.worker.busy() and quiet_dialogs and quiet_dialogs[-1][1][0] == "Too big for this computer"
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a[2]) or
                                                             QMessageBox.StandardButton.No))
    w.editor.ions.setValue(12_000_000)  # about 1.6 GB: more than is free, less than there is
    w.run()
    assert not w.worker.busy() and asked and "Start it?" in asked[0]
    w.close()


def test_window_opening_a_file_with_bad_values_says_so(app, tmp_path, quiet_dialogs):
    from strata.gui.window import MainWindow

    f = tmp_path / "bad.toml"
    f.write_text('[ion]\nspecies = "B"\nenergy_keV = -3\n[[target]]\nname = "Si"\nthickness = "auto"\n'
                 'elements = [{element = "Si"}]\n')
    w = MainWindow()
    w.open_path(f)
    assert quiet_dialogs and "cannot use" in quiet_dialogs[-1][1][1] and "energy keV" in quiet_dialogs[-1][1][1]
    w.close()


def test_window_molecule_stopped_before_any_atom_finished(app, quiet_dialogs):
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.new_job()
    w.editor.species.setText("Au2")
    w.editor.energy.setValue(4000)
    w.editor.ions.setValue(500_000)
    w.editor.mode.setCurrentIndex(w.editor.mode.findData("full"))
    w.run()
    w.worker.stop_event.set()
    _wait(app, lambda: not w.worker.busy())
    for _ in range(20):
        app.processEvents()
    assert not quiet_dialogs  # a stop, not "the run failed"
    assert "nothing to show" in w.msg.text().lower() or "Stopped before" in w.results.heading.text()
    w.close()


def test_quitting_during_a_batch_waits_for_the_files(app, quiet_dialogs, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from strata.gui.window import MainWindow

    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))
    w = MainWindow()
    w.new_job()
    w.editor.ions.setValue(3000)
    w.editor.project.setCurrentText("Quit test")
    w.batch.set_sweep({"parameters": {"ion.energy_keV": [10, 20, 30, 40, 50, 60, 70, 80]}})
    w.run_batch()
    _wait(app, lambda: len(w.batch.runs) >= 2)
    w.close()
    assert not w.bworker.busy()  # the finished runs were written and the batch summary too
    out = w.batch.outdir
    for r in w.batch.runs:
        assert (out / r["folder"] / "job.toml").exists()
    assert (out / "batch_summary.json").exists()


def test_batch_page_says_how_it_reads_each_molecule(app):
    from strata.gui.window import MainWindow

    w = MainWindow()
    w.batch.set_sweep({"parameters": {"ion.species": ["52Cr", "52Cr16O", "16O"], "ion.energy_keV": [10, 20]}})
    assert w.batch.reading.isVisibleTo(w.batch) and "52Cr16O = 52Cr + 16O" in w.batch.reading.text()
    w.batch.set_sweep({"parameters": {"ion.energy_keV": [10, 20]}})
    assert not w.batch.reading.isVisibleTo(w.batch)
    w.close()
