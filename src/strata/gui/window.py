"""The STRATA main window."""

from __future__ import annotations

import json
import re
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QLabel, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QScrollArea,
    QSplitter, QStyle, QTabWidget, QToolButton,
)

from .. import __version__
from .batch_tab import BatchTab
from .editor import JobEditor, JobError, default_job_dict, friendly_error
from .results_view import ResultsView
from .stopping_tab import StoppingTab
from .theme import DARK, LIGHT, palette, stylesheet, system_prefers_dark
from .worker import BatchWorker, RunWorker, warm_up

JOB_FILTER = "STRATA job files (*.toml *.json);;SRIM TRIM.IN files (*.IN *.in);;All files (*)"


def slug(text: str, n=60) -> str:
    s = text.replace("->", " ").replace("→", " ")
    s = re.sub(r"[^A-Za-z0-9.+-]+", "_", s).strip("_.")
    return s[:n] or "run"


def unique_dir(base: Path) -> Path:
    if not base.exists():
        return base
    k = 2
    while True:
        p = base.with_name(f"{base.name} ({k})")
        if not p.exists():
            return p
        k += 1


def app_icon() -> QIcon:
    """A small drawn icon: layers of a target with an ion track."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = size / 64.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0f4a96"))
        p.drawRoundedRect(0, 0, size, size, 12 * s, 12 * s)
        for i, col in enumerate(("#84b9f3", "#4f97ea", "#257de0")):
            p.setBrush(QColor(col))
            p.drawRect(int(6 * s), int((22 + 12 * i) * s), int(52 * s), int(9 * s))
        p.setBrush(QColor("#ffffff"))
        for k, (x, y, r) in enumerate([(12, 8, 4.5), (22, 18, 4), (30, 30, 3.5), (36, 42, 3), (44, 49, 2.5)]):
            p.drawEllipse(int((x - r) * s), int((y - r) * s), max(int(2 * r * s), 2), max(int(2 * r * s), 2))
        p.end()
        icon.addPixmap(pm)
    return icon


def write_job_file(path: Path, data: dict, sweep: dict = None):
    from ..io import _to_toml, _toml_value

    path = Path(path)
    data = {k: v for k, v in data.items() if k != "sweep"}
    if path.suffix.lower() == ".json":
        if sweep:
            data["sweep"] = sweep
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return
    text = _to_toml(data)
    if sweep and sweep.get("parameters"):
        text += "[sweep]\n"
        for k, v in sweep["parameters"].items():
            text += f"{json.dumps(k)} = {_toml_value(v)}\n"
        if sweep.get("combine", "product") != "product":
            text += f'combine = "{sweep["combine"]}"\n'
    path.write_text(text, encoding="utf-8")


class MainWindow(QMainWindow):
    def __init__(self, path=None):
        super().__init__()
        self.settings = QSettings("STRATA", "STRATA")
        self.theme_pref = self.settings.value("theme", "system")
        self.theme = self._pick_theme()
        self.path = None
        self.file_has_sweep = False
        self.dirty = False
        self.last_res = None
        self.last_saved = None
        self.last_job = None
        self._t_start = 0.0
        self._t_batch = 0.0

        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)

        # ---- panels
        self.editor = JobEditor()
        self.scroll = QScrollArea(objectName="SetupScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(self.editor)
        self.scroll.setMinimumWidth(400)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.results = ResultsView(self.theme)
        self.batch = BatchTab(self.theme)
        self.stopping = StoppingTab(self.theme)
        self.log = QPlainTextEdit(objectName="Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.results, "Results")
        self.tabs.addTab(self.batch, "Batch")
        self.tabs.addTab(self.stopping, "Stopping powers")
        self.tabs.addTab(self.log, "Log")
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(self.scroll)
        self.split.addWidget(self.tabs)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([450, 950])
        self.split.setChildrenCollapsible(False)
        self.setCentralWidget(self.split)

        # ---- workers
        self.worker = RunWorker(self)
        self.worker.status.connect(self._status)
        self.worker.progress.connect(self._progress)
        self.worker.finished.connect(self._run_finished)
        self.worker.failed.connect(self._run_failed)
        self.bworker = BatchWorker(self)
        self.bworker.status.connect(self._status)
        self.bworker.progress.connect(self.batch.progress)
        self.bworker.progress.connect(self._progress)
        self.bworker.run_started.connect(self._batch_run_started)
        self.bworker.run_done.connect(self._batch_run_done)
        self.bworker.finished.connect(self._batch_finished)
        self.bworker.failed.connect(self._batch_failed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._live_tick)

        self._make_actions()
        self._make_menus()
        self._make_toolbar()
        self._make_statusbar()

        self.editor.changed.connect(self._edited)
        self.batch.run_clicked.connect(self.run_batch)
        self.batch.stop_clicked.connect(self.stop)
        self.batch.save_clicked.connect(self.save_batch_file)
        self.batch.open_clicked.connect(self.open_dialog)
        self.batch.changed.connect(self._batch_edited)
        self.tabs.currentChanged.connect(self._tab_changed)

        self.apply_theme()
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        except Exception:
            pass
        self._restore(path)
        warm_up()

    # ------------------------------------------------------------------ building
    def _icon(self, name):
        return self.style().standardIcon(getattr(QStyle.StandardPixmap, name))

    def _make_actions(self):
        A = QAction
        self.a_new = A(self._icon("SP_FileIcon"), "&New", self, shortcut=QKeySequence.StandardKey.New,
                       triggered=self.new_job)
        self.a_open = A(self._icon("SP_DialogOpenButton"), "&Open…", self, shortcut=QKeySequence.StandardKey.Open,
                        triggered=self.open_dialog)
        self.a_save = A(self._icon("SP_DialogSaveButton"), "&Save", self, shortcut=QKeySequence.StandardKey.Save,
                        triggered=self.save)
        self.a_save_as = A("Save &as…", self, shortcut=QKeySequence("Ctrl+Shift+S"), triggered=self.save_as)
        self.a_export_trim = A("Export TRIM.IN…", self, triggered=self.export_trim_in)
        self.a_save_results = A(self._icon("SP_DriveFDIcon"), "Save &results…", self, shortcut=QKeySequence("Ctrl+R"),
                                triggered=self.save_results)
        self.a_report = A(self._icon("SP_FileDialogContentsView"), "Open re&port", self, triggered=self.open_report)
        self.a_folder = A(self._icon("SP_DirOpenIcon"), "Open results &folder", self, triggered=self.open_folder)
        self.a_quit = A("&Quit", self, shortcut=QKeySequence.StandardKey.Quit, triggered=self.close)
        self.a_run = A(self._icon("SP_MediaPlay"), "Run", self, shortcut=QKeySequence("F5"), triggered=self.run)
        self.a_run.setToolTip("Run the simulation (F5)")
        self.a_stop = A(self._icon("SP_MediaStop"), "Stop", self, shortcut=QKeySequence("Shift+F5"), triggered=self.stop)
        self.a_stop.setToolTip("Stop and keep the ions finished so far (Shift+F5)")
        self.a_stop.setEnabled(False)
        self.a_batch = A("Run &batch", self, shortcut=QKeySequence("Ctrl+F5"), triggered=self.run_batch)
        self.a_help = A(self._icon("SP_MessageBoxQuestion"), "Help", self, shortcut=QKeySequence.StandardKey.HelpContents,
                        triggered=lambda: self._help("index.md"))
        self.a_about = A("&About STRATA", self, triggered=self.about)
        for a in (self.a_save_results, self.a_report, self.a_folder):
            a.setEnabled(False)
        self.theme_group = QActionGroup(self)
        self.theme_actions = {}
        for key, label in (("system", "Follow the system setting"), ("light", "Light"), ("dark", "Dark")):
            a = A(label, self, checkable=True)
            a.setChecked(self.theme_pref == key)
            a.triggered.connect(lambda _=False, k=key: self.set_theme_pref(k))
            self.theme_group.addAction(a)
            self.theme_actions[key] = a

    def _make_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        for a in (self.a_new, self.a_open):
            f.addAction(a)
        self.recent_menu = f.addMenu("Open &recent")
        f.addSeparator()
        for a in (self.a_save, self.a_save_as, self.a_export_trim):
            f.addAction(a)
        f.addSeparator()
        for a in (self.a_save_results, self.a_report, self.a_folder):
            f.addAction(a)
        f.addSeparator()
        f.addAction(self.a_quit)
        r = mb.addMenu("&Run")
        for a in (self.a_run, self.a_stop, self.a_batch):
            r.addAction(a)
        v = mb.addMenu("&View")
        t = v.addMenu("Theme")
        for a in self.theme_actions.values():
            t.addAction(a)
        h = mb.addMenu("&Help")
        h.addAction(self.a_help)
        for label, page in (("Job files", "job-files.md"), ("Batch runs and reports", "batch.md"),
                            ("Output files", "outputs.md"), ("Physics", "physics.md"),
                            ("Validation against SRIM", "validation.md")):
            h.addAction(label, lambda p=page: self._help(p))
        h.addSeparator()
        h.addAction(self.a_about)

    def _make_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setObjectName("MainToolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        for a in (self.a_new, self.a_open, self.a_save):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.a_run)
        run_btn = tb.widgetForAction(self.a_run)
        if isinstance(run_btn, QToolButton):
            run_btn.setObjectName("RunButton")
        tb.addAction(self.a_stop)
        tb.addSeparator()
        for a in (self.a_report, self.a_folder, self.a_save_results):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.a_help)

    def _make_statusbar(self):
        sb = self.statusBar()
        self.msg = QLabel("Ready")
        self.rate = QLabel("")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setVisible(False)
        sb.addWidget(self.msg, 1)
        sb.addPermanentWidget(self.rate)
        sb.addPermanentWidget(self.bar)

    # ------------------------------------------------------------------ theme
    def _pick_theme(self):
        if self.theme_pref == "dark":
            return DARK
        if self.theme_pref == "light":
            return LIGHT
        return DARK if system_prefers_dark(QApplication.instance()) else LIGHT

    def set_theme_pref(self, key):
        self.theme_pref = key
        self.settings.setValue("theme", key)
        self.theme = self._pick_theme()
        self.apply_theme()

    def _system_theme_changed(self, *_):
        if self.theme_pref == "system":
            self.theme = self._pick_theme()
            self.apply_theme()

    def apply_theme(self):
        app = QApplication.instance()
        app.setPalette(palette(self.theme))
        app.setStyleSheet(stylesheet(self.theme))
        for w in (self.results, self.batch, self.stopping):
            w.set_theme(self.theme)

    # ------------------------------------------------------------------ settings
    def _restore(self, path):
        g = self.settings.value("geometry")
        if isinstance(g, QByteArray) and not g.isEmpty():
            self.restoreGeometry(g)
        else:
            self.resize(1400, 900)
        s = self.settings.value("splitter")
        if isinstance(s, QByteArray) and not s.isEmpty():
            self.split.restoreState(s)
        self._fill_recent()
        if path:
            self.open_path(path)
            return
        last = self.settings.value("last_job")
        if last:
            try:
                d = json.loads(last)
                self.editor.set_dict(d.get("job", default_job_dict()))
                if d.get("sweep"):
                    self.batch.set_sweep(d["sweep"])
                p = d.get("path")
                if p and Path(p).exists():
                    self.path = Path(p)
                    self.file_has_sweep = bool(d.get("file_has_sweep"))
                self.dirty = bool(d.get("dirty"))
            except Exception:
                self.editor.set_dict(default_job_dict())
        self._update_title()
        self._update_placeholders()

    def closeEvent(self, e):  # noqa: N802
        if self.worker.busy() or self.bworker.busy():
            ans = QMessageBox.question(self, "STRATA", "A simulation is running. Stop it and quit?")
            if ans != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.worker.stop()
            self.bworker.stop()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter", self.split.saveState())
        self.settings.setValue("last_job", json.dumps({
            "job": self.editor.to_dict(), "sweep": self.batch.sweep_dict(), "path": str(self.path) if self.path else None,
            "file_has_sweep": self.file_has_sweep, "dirty": self.dirty}))
        e.accept()

    def _fill_recent(self):
        self.recent_menu.clear()
        files = [f for f in (self.settings.value("recent") or []) if f]
        if isinstance(files, str):
            files = [files]
        for f in files[:10]:
            self.recent_menu.addAction(f, lambda p=f: self.open_path(p))
        self.recent_menu.setEnabled(bool(files))

    def _add_recent(self, path):
        files = self.settings.value("recent") or []
        if isinstance(files, str):
            files = [files]
        p = str(Path(path).resolve())
        files = [p] + [f for f in files if f != p]
        self.settings.setValue("recent", files[:10])
        self._fill_recent()

    # ------------------------------------------------------------------ state
    def _edited(self):
        self.dirty = True
        self._update_title()
        if self.tabs.currentWidget() is self.stopping:
            self.stopping.set_job(self.editor.to_dict())

    def _batch_edited(self):
        if self.file_has_sweep:
            self.dirty = True
            self._update_title()

    def _tab_changed(self, i):
        if self.tabs.widget(i) is self.stopping:
            self.stopping.set_job(self.editor.to_dict())

    def _update_title(self):
        name = self.path.name if self.path else "untitled"
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''} – STRATA {__version__}")

    def _docs_base(self) -> Path:
        d = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        return Path(d) / "STRATA"

    def _save_base(self) -> Path:
        t = self.editor.save_dir.text().strip()
        if t:
            return Path(t).expanduser()
        if self.path is not None:
            return self.path.parent
        return self._docs_base()

    def _update_placeholders(self):
        self.editor.save_dir.setPlaceholderText(str(self.path.parent if self.path else self._docs_base()))
        self.batch.folder.setPlaceholderText(str(self._save_base()))

    def _status(self, text):
        self.msg.setText(text)
        self._log(text)

    def _log(self, text):
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def _set_running(self, on):
        self.a_run.setEnabled(not on)
        self.a_batch.setEnabled(not on)
        self.a_stop.setEnabled(on)
        self.bar.setVisible(on)
        self.bar.setValue(0)
        self.rate.setText("")
        self.editor.setEnabled(not on)
        if on:
            self.timer.start(400)
        else:
            self.timer.stop()

    # ------------------------------------------------------------------ files
    def new_job(self):
        if self.worker.busy() or self.bworker.busy():
            return
        self.editor.set_dict(default_job_dict())
        self.path = None
        self.file_has_sweep = False
        self.dirty = False
        self._update_title()
        self._update_placeholders()

    def open_dialog(self):
        start = str(self.path.parent) if self.path else self.settings.value("last_dir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(self, "Open a job or batch file", start, JOB_FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path):
        path = Path(path)
        try:
            name = path.name.lower()
            sweep = None
            if name.endswith((".toml", ".json")):
                text = path.read_text(encoding="utf-8")
                if name.endswith(".toml"):
                    from ..io import toml_loads

                    data = toml_loads(text)
                else:
                    data = json.loads(text)
                sweep = data.pop("sweep", None)
            else:
                from ..io import load_job

                data = load_job(path).model_dump(mode="json", exclude_none=True)
                data.pop("title", None)
        except Exception as e:
            QMessageBox.warning(self, "Cannot open the file", f"{path.name}:\n{e}")
            return
        self.editor.set_dict(data)
        self.path = path if not path.name.lower().endswith(".in") else None
        self.file_has_sweep = bool(sweep)
        if sweep:
            self.batch.set_sweep(sweep)
            self.tabs.setCurrentWidget(self.batch)
        self.dirty = False
        self.settings.setValue("last_dir", str(path.parent))
        self._add_recent(path)
        self._update_title()
        self._update_placeholders()
        self._log(f"Opened {path}")
        try:
            self.editor.job()
        except JobError as e:
            self._status(f"Opened {path.name}, but the setup needs attention: {str(e).splitlines()[0]}")

    def save(self):
        if self.path is None:
            return self.save_as()
        self._write(self.path, with_sweep=self.file_has_sweep)

    def save_as(self):
        start = str(self.path) if self.path else str(self._save_base() / (slug(self._title()) + ".toml"))
        path, _ = QFileDialog.getSaveFileName(self, "Save the job", start, "TOML job file (*.toml);;JSON job file (*.json)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() not in (".toml", ".json"):
            p = p.with_suffix(".toml")
        self._write(p, with_sweep=self.file_has_sweep)

    def save_batch_file(self):
        if not self.batch.sweep_dict():
            QMessageBox.information(self, "Nothing to save", "Add at least one parameter with values first.")
            return
        start = str(self.path) if (self.path and self.file_has_sweep) else str(
            self._save_base() / (slug(self._title()) + "_batch.toml"))
        path, _ = QFileDialog.getSaveFileName(self, "Save the batch file", start, "TOML batch file (*.toml);;JSON (*.json)")
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() not in (".toml", ".json"):
            p = p.with_suffix(".toml")
        self.file_has_sweep = True
        self._write(p, with_sweep=True)

    def _write(self, path, with_sweep=False):
        data = self.editor.to_dict()
        try:
            write_job_file(path, data, self.batch.sweep_dict() if with_sweep else None)
        except OSError as e:
            QMessageBox.warning(self, "Cannot save", str(e))
            return
        self.path = Path(path)
        self.dirty = False
        self._add_recent(path)
        self._update_title()
        self._update_placeholders()
        self._status(f"Saved {path}")
        try:
            self.editor.job()
        except JobError as e:
            QMessageBox.warning(self, "Saved, but…", f"The file was saved, but STRATA cannot run it yet:\n\n{e}")

    def export_trim_in(self):
        try:
            job = self.editor.job()
        except JobError as e:
            QMessageBox.warning(self, "Check the setup", str(e))
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export a SRIM input file", str(self._save_base() / "TRIM.IN"),
                                              "TRIM.IN (*.IN *.in)")
        if path:
            from ..trimin import write_trim_in

            write_trim_in(job, path)
            self._status(f"Wrote {path}")

    def _title(self):
        try:
            return self.editor.job().title
        except JobError:
            return self.editor.title.text() or "strata"

    # ------------------------------------------------------------------ running
    def run(self):
        if self.worker.busy() or self.bworker.busy():
            return
        try:
            job = self.editor.job()
        except JobError as e:
            QMessageBox.warning(self, "Check the setup", str(e))
            return
        save_dir = unique_dir(self._save_base() / slug(job.title)) if self.editor.autosave.isChecked() else None
        self.last_job = job
        self.last_res = None
        self.last_saved = None
        for a in (self.a_save_results, self.a_report, self.a_folder):
            a.setEnabled(False)
        self._t_start = time.time()
        self.results.fluence = self.editor.fluence_value()
        self.worker.start(job, save_dir, self.editor.selected_formats(), self.editor.fluence_value())
        self._set_running(True)
        self.tabs.setCurrentWidget(self.results)
        self._log(f"Run: {job.title}, {job.simulation.ions:,} ions, {job.simulation.mode} mode")

    def stop(self):
        self.worker.stop()
        self.bworker.stop()
        self._status("Stopping…")

    def _progress(self, done, total, elapsed):
        self.bar.setValue(int(1000 * done / max(total, 1)))
        rate = done / elapsed if elapsed > 0 else 0
        left = (total - done) / rate if rate > 0 else 0
        self.rate.setText(f"{done:,} / {total:,} ions   {rate:,.0f} ions/s   {_dur(left)} left")
        if not self.bworker.busy():
            self.msg.setText("Running")

    def _live_tick(self):
        live = self.worker.live if self.worker.busy() else None
        if live is None:
            return
        snap = live.snapshot()
        if snap is None:
            return
        from ..results import Results

        try:
            self.results.show_live(Results(snap), live.done, live.total, time.time() - live.t0)
        except Exception:
            pass
        n = live.total
        self.timer.setInterval(400 if n <= 200_000 else 1000)

    def _run_finished(self, res, saved):
        self._set_running(False)
        self.last_res = res
        self.last_saved = Path(saved) if saved else None
        fl = self.editor.fluence_value()
        self.results.show_results(res, fl, saved)
        s = res.summary()
        rp = s["projected_range_A"]
        msg = (f"Done: {res.n_ions:,} ions in {res.elapsed_s:,.1f} s. Projected range {rp / 10:,.4g} nm, "
               f"straggling {s['straggling_A'] / 10:,.4g} nm") if rp == rp else f"Done: {res.n_ions:,} ions"
        self._status(msg)
        if saved:
            self._log(f"Saved in {saved}")
        for w in s.get("warnings", []):
            self._log(f"Warning: {w}")
        for a in (self.a_save_results, self.a_report):
            a.setEnabled(True)
        self.a_folder.setEnabled(bool(saved))

    def _run_failed(self, tb):
        self._set_running(False)
        self._log(tb)
        last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1]
        self.msg.setText("The run failed; see the Log tab")
        QMessageBox.critical(self, "The run failed", f"{last}\n\nThe Log tab has the details.")

    def save_results(self):
        if self.last_res is None:
            return
        start = str(self.last_saved or unique_dir(self._save_base() / slug(self.last_res.job.title)))
        d = QFileDialog.getExistingDirectory(self, "Save the results in (a new folder is best)", str(Path(start).parent))
        if not d:
            return
        target = Path(d)
        if any(target.iterdir()):
            target = unique_dir(target / slug(self.last_res.job.title))
        from ..output import write_outputs

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            write_outputs(self.last_res, target, self.editor.selected_formats() or ["json"], self.editor.fluence_value())
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot save", str(e))
            return
        QApplication.restoreOverrideCursor()
        self.last_saved = target
        self.a_folder.setEnabled(True)
        self._status(f"Saved in {target}")

    def open_report(self):
        if self.last_res is None:
            return
        if self.last_saved and (self.last_saved / "report.html").exists():
            path = self.last_saved / "report.html"
        else:
            import tempfile

            from ..report import write_run_report

            path = Path(tempfile.mkdtemp(prefix="strata_")) / "report.html"
            write_run_report(self.last_res, path, self.editor.fluence_value())
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def open_folder(self):
        if self.last_saved:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_saved)))

    # ------------------------------------------------------------------ batch
    def run_batch(self):
        if self.worker.busy() or self.bworker.busy():
            return
        sweep = self.batch.sweep_dict()
        if not sweep:
            QMessageBox.information(self, "Nothing to vary", "Add at least one parameter with values in the Batch tab.")
            self.tabs.setCurrentWidget(self.batch)
            return
        if self.batch.n_runs() < 0:
            QMessageBox.warning(self, "Check the batch", "To pair the lists in order they must be the same length.")
            return
        base = self.editor.to_dict()
        try:
            self.editor.job()
        except JobError as e:
            QMessageBox.warning(self, "Check the setup", str(e))
            return
        source = dict(base, sweep=sweep)
        from ..batch import plan_batch

        try:
            plan, _ = plan_batch(source)
        except Exception as e:
            QMessageBox.warning(self, "Check the batch", friendly_error(e))
            return
        folder = self.batch.folder.text().strip()
        root = Path(folder).expanduser() if folder else self._save_base()
        if self.path is not None and self.file_has_sweep:
            name = slug(self.path.stem + "_batch")
        else:
            from ..batch import _batch_title

            name = slug(_batch_title(plan, list(sweep["parameters"]), []))
        outdir = unique_dir(root / name)
        total_ions = sum(j.simulation.ions for _, j in plan)
        self._t_batch = time.time()
        self.batch.started(outdir)
        self.tabs.setCurrentWidget(self.batch)
        self.bworker.start(source, outdir, self.editor.selected_formats() or ["json"], self.editor.fluence_value())
        self._set_running(True)
        self._log(f"Batch: {len(plan)} runs, {total_ions:,} ions in all, saving in {outdir}")

    def _batch_run_started(self, i, n, job):
        self.batch.run_started(i, n, job)
        self.msg.setText(f"Batch run {i} of {n}: {job.title}")
        self._log(f"[{i}/{n}] {job.title}")

    def _batch_run_done(self, i, n, run):
        self.batch.run_done(i, n, run)
        rp = run["metrics"].get("rp_nm")
        self._log(f"        done in {run['time_s']:.1f} s" + (f"; projected range {rp:,.4g} nm" if rp else ""))

    def _batch_finished(self, batch):
        self._set_running(False)
        self.batch.finished(batch, time.time() - self._t_batch)
        self._status(self.batch.state.text())

    def _batch_failed(self, tb):
        self._set_running(False)
        self.batch.failed()
        self._log(tb)
        last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1]
        QMessageBox.critical(self, "The batch failed", f"{last}\n\nThe Log tab has the details.")

    # ------------------------------------------------------------------ misc
    def _help(self, page):
        from .help import show_help

        self._help_dlg = show_help(self, page)

    def about(self):
        QMessageBox.about(self, "About STRATA", (
            f"<h3>STRATA {__version__}</h3>"
            "<p>Stopping and TRAnsport of ions Through Amorphous targets: a multi-core Monte Carlo simulation "
            "that reproduces the physics of SRIM/TRIM (Ziegler, Biersack and Littmark), with SRIM-2013 electronic "
            "stopping and the ZBL universal potential.</p>"
            "<p>See <i>Help → Validation against SRIM</i> for how closely it matches SRIM-2013.</p>"
            '<p><a href="https://github.com/joshbird98/Claude-SRIM">github.com/joshbird98/Claude-SRIM</a></p>'))

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasUrls() and any(u.toLocalFile().lower().endswith((".toml", ".json", ".in"))
                                          for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):  # noqa: N802
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith((".toml", ".json", ".in")):
                self.open_path(p)
                break


def _dur(s):
    s = int(round(s or 0))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60}:{s % 60:02d}"
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def install_excepthook(win):
    import sys

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            win._log(text)
            QMessageBox.critical(win, "Something went wrong", f"{etype.__name__}: {value}\n\nThe Log tab has the details.")
        except Exception:
            sys.__excepthook__(etype, value, tb)

    sys.excepthook = hook
