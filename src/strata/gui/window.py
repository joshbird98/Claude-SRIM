"""The STRATA main window."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QByteArray, QSettings, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar,
    QScrollArea, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from .. import __version__
from .. import diagnostics as D
from .. import library as L
from .. import updates
from . import icons
from .editor import JobEditor, JobError, default_job_dict, friendly_error
from .preview import PreviewWorker
from .results_view import ResultsView
from .setup_card import SetupCard
from .theme import DARK, LIGHT, palette, stylesheet, system_prefers_dark
from .update_ui import UpdateBar, UpdateDialog, UpdateWorker, show_notes
from .widgets import NavRail, scrolled_page
from .worker import BatchWorker, RunWorker

# The Batch, Stopping powers and Library pages (and the charting library) are built the first
# time they are opened, so the window appears quickly.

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
    """The STRATA icon: layers of a target with an ion track (the same file the shortcuts use)."""
    f = Path(__file__).resolve().parent / "strata.ico"
    if f.exists():
        icon = QIcon(str(f))
        if not icon.isNull():
            return icon
    return draw_icon()


def draw_icon() -> QIcon:
    """The icon drawn from scratch (used to make strata.ico and strata.png)."""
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
    from ..io import write_job_dict

    write_job_dict(path, data, sweep)


class MainWindow(QMainWindow):
    PAGES = ["Results", "Batch", "Stopping powers", "Library", "Log"]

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
        self._shown = "none"  # what the Results page shows: none, preview or run
        self._run_dict = None  # the setup of the run on show, to notice when it changes
        self._last_preview = None
        self._saved_sweep = None  # the last session's batch, until the Batch page is opened
        self._batch = self._library = self._stopping = None
        self._library_stale = True
        self.lib = L.Library()

        self.setWindowIcon(app_icon())
        self.setAcceptDrops(True)

        # ---- the setup: the bar on top; everything else in the 'More settings' panel
        self.editor = JobEditor()
        self.card = SetupCard(self.editor, self.settings, self.theme)
        self.drawer = QScrollArea(objectName="Drawer")
        self.drawer.setWidgetResizable(True)
        self.drawer.setWidget(self.editor)
        self.drawer.setMinimumWidth(470)
        self.drawer.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.drawer.setFrameShape(QScrollArea.Shape.NoFrame)
        self.drawer.hide()

        # ---- pages
        self.results = ResultsView(self.theme)
        self.log = QPlainTextEdit(objectName="Log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.page_bar = NavRail([
            ("Results", "The estimate as you set up, then the run's results (Ctrl+1)"),
            ("Batch", "Run the setup for a list of energies, ions or other values (Ctrl+2)"),
            ("Stopping", "Stopping powers of the ion in the target's layers, like SRIM's SR Module (Ctrl+3)"),
            ("Library", "Every run and batch, filed by project and experiment (Ctrl+4)"),
            ("Log", "What STRATA has done, where files went, and any errors (Ctrl+5)"),
        ])
        self.stack = QStackedWidget()
        for w in (self.results, QWidget(), QWidget(), QWidget(), self.log):
            self.stack.addWidget(w)
        content = QWidget()
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 4, 0, 0)
        cl.setSpacing(2)
        cl.addWidget(self.stack, 1)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.addWidget(content)
        self.split.addWidget(self.drawer)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([900, 480])
        self.split.setChildrenCollapsible(False)
        self.update_bar = UpdateBar()
        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.page_bar)  # the pages, down the left edge
        v = QVBoxLayout()
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        outer.addLayout(v, 1)
        top = QVBoxLayout()
        top.setContentsMargins(10, 8, 10, 4)
        top.setSpacing(6)
        top.addWidget(self.update_bar)
        top.addWidget(self.card)
        v.addLayout(top)
        v.addWidget(self.split, 1)
        self.setCentralWidget(central)
        self.preview = PreviewWorker(self)
        self.preview.ready.connect(self._preview_ready)
        self.preview.failed.connect(self._preview_failed)
        self.preview.state.connect(self._preview_state)
        self.preview.charts_ready.connect(self._charts_ready)

        # ---- workers
        self.worker = RunWorker(self)
        self.worker.status.connect(self._status)
        self.worker.progress.connect(self._progress)
        self.worker.computed.connect(self._run_computed)
        self.worker.nothing.connect(self._run_nothing)
        self.worker.saved.connect(self._run_saved)
        self.worker.save_failed.connect(self._save_failed)
        self.worker.failed.connect(self._run_failed)
        self.bworker = BatchWorker(self)
        self.bworker.status.connect(self._status)
        self.bworker.progress.connect(lambda *a: self.batch.progress(*a))
        self.bworker.progress.connect(self._progress)
        self.bworker.run_started.connect(self._batch_run_started)
        self.bworker.run_done.connect(self._batch_run_done)
        self.bworker.run_saved.connect(lambda i, n, run: self.batch.run_saved(i, n, run))
        self.bworker.stage.connect(self._batch_stage)
        self.bworker.finished.connect(self._batch_finished)
        self.bworker.failed.connect(self._batch_failed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._live_tick)
        self.updater = UpdateWorker(self)
        self.updater.checked.connect(self._update_checked)
        self.updater.installed.connect(self._update_installed)
        self.updater.deferred.connect(self._update_deferred)
        self.updater.failed.connect(self._update_failed)
        self.updater.message.connect(self.update_bar.show_message)
        self.updater.message.connect(self._log)
        self.update_bar.update_clicked.connect(self.install_update)
        self.update_bar.notes_clicked.connect(lambda: show_notes(self, self.update_bar.info))
        self.update_bar.restart_clicked.connect(self.restart)
        self._installing = False
        self._pending_install = None  # an update to finish when STRATA closes (Windows)
        self._restarting = False
        self._update_dialog = None
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(12 * 3600 * 1000)
        self.update_timer.timeout.connect(self.check_updates_quietly)
        if updates.auto_check_enabled():
            QTimer.singleShot(4000, self.check_updates_quietly)
            self.update_timer.start()
        QTimer.singleShot(1000, self._report_last_update)
        self.saved_report = None  # the performance report written when this window closed (recording only)
        self._heart = QTimer(self)  # tells the freeze watchdog that the window is answering
        self._heart.setInterval(50)
        self._heart.timeout.connect(self._heartbeat)
        self._heart_n = 0

        self._make_actions()
        self._make_menus()
        self._make_result_buttons()
        self._make_statusbar()

        self.editor.changed.connect(self._edited)
        self.card.run_clicked.connect(self.run)
        self.card.stop_clicked.connect(self.stop)
        self.card.settings_toggled.connect(self._toggle_drawer)
        self.card.place_clicked.connect(lambda: self._open_drawer_at(self.editor.save_box, self.editor.project))
        self.card.target_details.connect(lambda: self._open_drawer_at(self.editor.target_box))
        self.results.run_again.connect(self.run)
        self.results.show_estimate.connect(self._show_estimate)
        self.page_bar.currentChanged.connect(self._page_changed)

        self.apply_theme()
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        except Exception:
            pass
        self._restore(path)
        self._page_changed(0)
        QTimer.singleShot(30, self._after_show)

    # ------------------------------------------------------------------ pages, built when first opened
    @staticmethod
    def _scrolled(w):
        """A page that scrolls when the window is too small for it (laptop screens), and fills it otherwise."""
        return scrolled_page(w)

    def _install_page(self, i, w):
        old = self.stack.widget(i)
        cur = self.stack.currentIndex()
        self.stack.insertWidget(i, w)
        self.stack.removeWidget(old)
        old.deleteLater()
        self.stack.setCurrentIndex(cur)

    @property
    def batch(self):
        if self._batch is None:
            from .batch_tab import BatchTab

            b = self._batch = BatchTab(self.theme)
            b.run_clicked.connect(self.run_batch)
            b.stop_clicked.connect(self.stop)
            b.save_clicked.connect(self.save_batch_file)
            b.open_clicked.connect(self.open_dialog)
            if self._saved_sweep:
                b.set_sweep(self._saved_sweep)
            b.changed.connect(self._batch_edited)
            self._install_page(1, self._scrolled(b))
            self._update_placeholders()
        return self._batch

    @property
    def stopping(self):
        if self._stopping is None:
            from .stopping_tab import StoppingTab

            self._stopping = StoppingTab(self.theme)
            self._install_page(2, self._scrolled(self._stopping))
        return self._stopping

    @property
    def library(self):
        if self._library is None:
            from .library_tab import LibraryTab

            lt = self._library = LibraryTab(self.theme, lib=self.lib)
            lt.changed.connect(self._library_changed)
            lt.open_run.connect(self.open_run_folder)
            lt.use_setup.connect(self.use_setup)
            lt.load_batch.connect(self.load_batch_folder)
            self._install_page(3, lt)
            self._library_stale = True
        if self._library_stale:
            self._library_stale = False
            self._library.refresh()
        return self._library

    def _library_changed(self):
        with QSignalBlocker(self.editor):
            self.editor.set_library_choices(self.lib.choices())
        self.card.refresh_place()

    def _refresh_library(self, select=None):
        if self._library is not None and self.page_bar.currentIndex() == 3:
            self._library.refresh(select=select)
        else:
            self._library_stale = True

    def show_page(self, name):
        self.page_bar.setCurrentIndex(self.PAGES.index(name))

    def _page_changed(self, i):
        name = self.PAGES[i]
        if name == "Batch":
            self.batch
        elif name == "Stopping powers":
            self.stopping.set_job(self.editor.to_dict())
        elif name == "Library":
            self.library
        self.stack.setCurrentIndex(i)
        wide = name in ("Library", "Log")  # these pages get the whole window
        self.card.setVisible(not wide)
        self.drawer.setVisible(not wide and self.card.more.isChecked())

    def _after_show(self):
        """What can wait until the window is on screen: the library's projects and the engine."""
        D.mark("gui: first events handled")
        self._heart.start()
        D.beat()
        D.start_watchdog()
        try:
            scr = self.screen()
            D.note("screen", f"{scr.size().width()}x{scr.size().height()} at {scr.devicePixelRatio():g}x scaling, "
                             f"window {self.width()}x{self.height()}")
        except Exception:
            pass
        try:
            if self._library is None:
                self.lib.root = L.library_root()
                self.lib.scan(entries=False)
        except Exception:
            pass
        self._library_changed()
        root = str(self.lib.root)
        D.note("library_folder", root + (" (synced by OneDrive)" if "onedrive" in root.lower() else ""))
        self.preview.start_engine()
        self._setup_changed()

    # ------------------------------------------------------------------ the 'More settings' panel
    def _toggle_drawer(self, on):
        self.drawer.setVisible(on and self.card.isVisible())
        with QSignalBlocker(self.a_setup):
            self.a_setup.setChecked(on)

    def _open_drawer_at(self, widget, focus=None):
        if not self.card.isVisible():
            self.show_page("Results")
        self.card.more.setChecked(True)
        QTimer.singleShot(0, lambda: self.drawer.ensureWidgetVisible(widget, 0, 0))
        if focus is not None:
            focus.setFocus()

    # ------------------------------------------------------------------ the estimate
    def _setup_changed(self):
        """After any change to the setup: is the run on show still this setup? And a new estimate."""
        self.card.refresh()  # a loaded job sets the ion before the target, so redraw both boxes at the end
        self.card.refresh_place()
        d = self.editor.to_dict()
        if self._stopping is not None and self.page_bar.currentIndex() == 2:
            self._stopping.set_job(d)
        if self._shown == "run" and self._run_dict is not None:
            same = _setup_key(d) == _setup_key(self._run_dict)
            self.results.mark_stale(None if same else
                                    f"The setup has changed since this run ({self._run_dict_title}). The estimate "
                                    "above is for the new setup.")
        if not (self.worker.busy() or self.bworker.busy()):
            self.preview.request(d)

    def _preview_ready(self, res, seconds):
        if self._last_preview is None:
            D.mark("estimate: first shown", seconds=round(seconds, 3))
        self._last_preview = (res, seconds)
        self.card.answer.show_results(res, seconds)
        if not self.preview.charts:
            QTimer.singleShot(50, self.preview.load_charts)  # once this estimate is painted
        if self._shown != "run" and not self.worker.busy():
            self._shown = "preview"
            if self.preview.charts:
                self.results.show_preview(res, seconds, int(self.editor.ions.value()), self.editor.mode.currentText())
            # else: the chart library is still loading in the background; _charts_ready draws it

    def _charts_ready(self):
        if self._shown == "preview" and self._last_preview is not None and not self.worker.busy():
            self.results.show_preview(*self._last_preview, int(self.editor.ions.value()),
                                      self.editor.mode.currentText())

    def _preview_failed(self, msg):
        first = (msg or "check the setup").strip().splitlines()[0]
        self.card.answer.set_status("ESTIMATE · the setup needs attention", "–", first)
        if self._shown != "run":
            self.results.clear()
            self.results.heading.setText("The setup needs attention")
            self.results.subheading.setText(msg)

    def _preview_state(self, state):
        if state == "starting":
            self.card.answer.set_status("ESTIMATE · starting the engine…", "…", "loading the simulation engine")
        elif state == "running" and self.card.answer.res is not None:
            self.card.answer.set_status("ESTIMATE · updating…")

    def _show_estimate(self):
        self._shown = "preview"
        self._run_dict = None
        self.results.mark_stale(None)
        if self._last_preview is not None:
            self.results.show_preview(*self._last_preview, int(self.editor.ions.value()),
                                      self.editor.mode.currentText())
        for a in (self.a_save_results, self.a_report, self.a_folder, self.a_export):
            a.setEnabled(False)

    # ------------------------------------------------------------------ building
    def _make_actions(self):
        A = QAction
        self.a_new = A("&New", self, shortcut=QKeySequence.StandardKey.New, triggered=self.new_job)
        self.a_open = A("&Open…", self, shortcut=QKeySequence.StandardKey.Open, triggered=self.open_dialog)
        self.a_save = A("&Save", self, shortcut=QKeySequence.StandardKey.Save, triggered=self.save)
        self.a_save_as = A("Save &as…", self, shortcut=QKeySequence("Ctrl+Shift+S"), triggered=self.save_as)
        self.a_export_trim = A("Export TRIM.IN…", self, triggered=self.export_trim_in)
        self.a_save_results = A("Save to library", self, shortcut=QKeySequence("Ctrl+R"), triggered=self.save_results)
        self.a_save_results.setToolTip("File the results of the last run in the library (when they were not saved "
                                       "automatically)")
        self.a_export = A("&Export results to a folder…", self, triggered=self.export_results)
        self.a_export.setIconText("Export…")
        self.a_open_run = A("Open a saved &run…", self, triggered=self.open_run_dialog)
        self.a_report = A("Open re&port", self, triggered=self.open_report)
        self.a_report.setIconText("Report")
        self.a_report.setToolTip("Open the HTML report of this run")
        self.a_folder = A("Open results &folder", self, triggered=self.open_folder)
        self.a_folder.setIconText("Folder")
        self.a_folder.setToolTip("Open the run's folder in the library")
        self.a_quit = A("&Quit", self, shortcut=QKeySequence.StandardKey.Quit, triggered=self.close)
        self.a_run = A("Run", self, shortcut=QKeySequence("F5"), triggered=self.run)
        self.a_run.setToolTip("Run the simulation (F5)")
        self.a_stop = A("Stop", self, shortcut=QKeySequence("Shift+F5"), triggered=self.stop)
        self.a_stop.setToolTip("Stop and keep the ions finished so far (Shift+F5)")
        self.a_stop.setEnabled(False)
        self.a_batch = A("Run &batch", self, shortcut=QKeySequence("Ctrl+F5"), triggered=self.run_batch)
        self.a_help = A("Help", self, shortcut=QKeySequence.StandardKey.HelpContents,
                        triggered=lambda: self._help("index.md"))
        self.a_about = A("&About STRATA", self, triggered=self.about)
        for a in (self.a_save_results, self.a_report, self.a_folder, self.a_export):
            a.setEnabled(False)
        self.a_setup = A("More settings panel", self, checkable=True, checked=False, shortcut=QKeySequence("F9"),
                         toggled=lambda on: self.card.more.setChecked(on))
        self.a_setup.setToolTip("Layers and elements in detail, saving, files, threads, seed and physics options (F9)")
        self.page_actions = []
        for i, name in enumerate(self.PAGES):
            a = A(name, self, shortcut=QKeySequence(f"Ctrl+{i + 1}"))
            a.triggered.connect(lambda _=False, k=i: self.page_bar.setCurrentIndex(k))
            self.page_actions.append(a)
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
        f.addAction(self.a_open_run)
        f.addSeparator()
        for a in (self.a_save, self.a_save_as, self.a_export_trim):
            f.addAction(a)
        f.addSeparator()
        for a in (self.a_save_results, self.a_export, self.a_report, self.a_folder):
            f.addAction(a)
        f.addSeparator()
        f.addAction(self.a_quit)
        r = mb.addMenu("&Run")
        for a in (self.a_run, self.a_stop, self.a_batch):
            r.addAction(a)
        v = mb.addMenu("&View")
        for a in self.page_actions:
            v.addAction(a)
        v.addSeparator()
        v.addAction(self.a_setup)
        t = v.addMenu("Theme")
        for a in self.theme_actions.values():
            t.addAction(a)
        h = mb.addMenu("&Help")
        h.addAction(self.a_help)
        for label, page in (("Using the desktop app", "gui.md"), ("The library", "library.md"),
                            ("Molecular ions", "molecules.md"),
                            ("Job files", "job-files.md"), ("Batch runs and reports", "batch.md"),
                            ("Output files", "outputs.md"), ("Physics", "physics.md"),
                            ("Validation against SRIM", "validation.md")):
            h.addAction(label, lambda p=page: self._help(p))
        h.addSeparator()
        self.a_updates = QAction("Check for &updates…", self, triggered=self.check_updates)
        h.addAction(self.a_updates)
        h.addAction("Updating STRATA", lambda: self._help("updating.md"))
        h.addSeparator()
        if D.recording:
            h.addAction("Save the performance report now", self.save_performance_report)
        else:
            h.addAction("Record a performance report…", self.record_performance_report)
        if sys.platform == "win32" or sys.platform.startswith("linux"):
            h.addAction("Add STRATA to the Start menu" if sys.platform == "win32" else "Add STRATA to the applications menu",
                        self.add_shortcut)
        h.addAction(self.a_about)

    def _make_result_buttons(self):
        """Report, Folder, Export and Save to library: buttons at the right end of the Results page's tabs."""
        self.result_buttons = []
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 2, 6, 4)
        h.setSpacing(6)
        for a in (self.a_report, self.a_folder, self.a_export, self.a_save_results):
            b = QToolButton(objectName="Action")
            b.setDefaultAction(a)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            h.addWidget(b)
            self.result_buttons.append(b)
        self.results.tabs.setCornerWidget(box, Qt.Corner.TopRightCorner)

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
        if D.recording:
            rec = QToolButton(objectName="Recording")
            rec.setText("● Recording a performance report")
            rec.setToolTip("STRATA is noting how long everything takes. Close it (or click here) to save the report.")
            rec.setAutoRaise(True)
            rec.clicked.connect(self.save_performance_report)
            sb.addPermanentWidget(rec)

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
        for w in (self.results, self._library, self._batch, self._stopping, self.card):
            if w is not None:
                w.set_theme(self.theme)
        c = self.theme.text2
        for a, ic in ((self.a_report, icons.document), (self.a_folder, icons.folder), (self.a_export, icons.export),
                      (self.a_save_results, icons.save)):
            a.setIcon(ic(c))
        self.page_bar.set_icons([icons.two_state(d, c, self.theme.accent) for d in
                                 (icons.draw_results, icons.draw_batch, icons.draw_stopping, icons.draw_library,
                                  icons.draw_log)])

    # ------------------------------------------------------------------ settings
    def _restore(self, path):
        g = self.settings.value("geometry")
        if isinstance(g, QByteArray) and not g.isEmpty():
            self.restoreGeometry(g)
        else:
            self.resize(1360, 860)
        s = self.settings.value("splitter2")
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
                self._saved_sweep = d.get("sweep") or None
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
        if self._installing:
            QMessageBox.information(self, "STRATA", "STRATA is installing an update. Please wait a moment, then "
                                    "close it again.")
            e.ignore()
            return
        if self.worker.busy() or self.bworker.busy():
            ans = QMessageBox.question(self, "STRATA", "A simulation is running. Stop it and quit?")
            if ans != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
            self.worker.stop()
            self.bworker.stop()
        if self.worker.busy() or self.worker.saving() or self.bworker.busy():
            # the run stops at its next few ions; then its files, and a batch's finished runs, are written:
            # quitting before that would leave half-written files in the library
            self._status("Finishing writing the files…")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                t_end = time.monotonic() + 120
                while ((self.worker.busy() or self.worker.saving() or self.bworker.busy())
                       and time.monotonic() < t_end):
                    QApplication.processEvents()
                    time.sleep(0.02)
            finally:
                QApplication.restoreOverrideCursor()
        if D.recording and self.saved_report is None:
            self.save_performance_report(closing=True)
        if self._pending_install is not None:  # finish the update once this window has gone
            try:
                updates.finish_after_exit(self._pending_install,
                                          updates.restart_command() if self._restarting else None)
            except Exception as exc:
                self._log(f"Could not finish the update: {exc}")
            self._pending_install = None
        self._heart.stop()
        D.stop_watching()
        D.disarm_hang_dump()
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("splitter2", self.split.saveState())
        sweep = self._batch.sweep_dict() if self._batch is not None else self._saved_sweep
        self.settings.setValue("last_job", json.dumps({
            "job": self.editor.to_dict(), "sweep": sweep, "path": str(self.path) if self.path else None,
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
        self._update_placeholders()
        self._setup_changed()

    def _batch_edited(self):
        if self.file_has_sweep:
            self.dirty = True
            self._update_title()

    def _update_title(self):
        name = self.path.name if self.path else "untitled"
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''} – STRATA {__version__}")

    def _save_base(self) -> Path:
        """Where job files are saved by default: the current experiment's folder in the library."""
        p, x = self.editor.library_place()
        lib = self.lib
        exp = lib.experiment(p, x)
        if exp is not None:
            return exp.path
        return self.path.parent if self.path is not None else lib.root

    def _update_placeholders(self):
        if self._batch is None:
            return
        p, x = self.editor.library_place()
        self._batch.dest.setText(f"Saved in the library under {p} › {x} (change it with the folder button in the "
                                 "setup bar)")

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
        self.card.set_running(on)
        self.preview.pause(on)
        if on:
            self._live_key = None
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
        self._setup_changed()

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
            QMessageBox.warning(self, "Cannot open the file", f"{path.name}:\n{friendly_error(e)}")
            return
        problems = None
        try:  # checked as written, before the fields round values into their own ranges
            from ..model import Job

            Job.model_validate(copy.deepcopy(data))
        except Exception as e:
            problems = friendly_error(e)
        self.editor.set_dict(data)
        if problems:
            QMessageBox.warning(self, "Check the setup", f"{path.name} has settings STRATA cannot use as they are:\n\n"
                                f"{problems}\n\nThe fields show the nearest values they allow; check them before "
                                "running.")
        in_library = (path.parent / L.RUN_META).exists()
        self.path = path if not (path.name.lower().endswith(".in") or in_library) else None
        self.file_has_sweep = bool(sweep)
        if sweep:
            self.batch.set_sweep(sweep)
            self.show_page("Batch")
        self.dirty = False
        self._setup_changed()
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
            from ..trimin import write_trim_in_files

            written = write_trim_in_files(job, path)
            if len(written) > 1:  # a molecule: one SRIM input per atom type
                QMessageBox.information(
                    self, "One file per atom",
                    f"SRIM has no molecular ions, so {job.ion.species} was written as {len(written)} TRIM.IN files, "
                    "one per atom type at its share of the energy:\n\n" + "\n".join(p.name for p in written))
            self._status("Wrote " + ", ".join(str(p) for p in written))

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
        if not self._memory_ok([job]):
            return
        save_dir, meta = None, None
        if self.editor.autosave.isChecked():
            project, experiment = self.editor.library_place()
            try:
                save_dir = self.lib.new_run_dir(job, project, experiment, label=self.editor.run_label())
            except OSError as e:
                QMessageBox.warning(self, "Cannot save in the library", f"{e}\n\nThe run will not be saved.")
            meta = dict(project=project, experiment=experiment, label=self.editor.run_label(),
                        notes=self.editor.run_notes(), tags=self.editor.run_tags())
        self._run_place = meta
        self._run_saving = save_dir is not None
        self._run_dict = self.editor.to_dict()
        self._run_dict_title = job.title.replace(" -> ", " → ")
        self.last_job = job
        self.last_res = None
        self.last_saved = None
        for a in (self.a_save_results, self.a_report, self.a_folder):
            a.setEnabled(False)
        self._t_start = time.time()
        self.results.fluence = self.editor.fluence_value()
        self.worker.start(job, save_dir, self.editor.selected_formats(), self.editor.fluence_value(), meta)
        self._set_running(True)
        self._shown = "run"
        self.results.show_starting(job)
        self.show_page("Results")
        self._log(f"Run: {job.title}, {job.simulation.ions:,} ions, {job.simulation.mode} mode")

    def _memory_ok(self, jobs) -> bool:
        """Before starting: refuse a run the computer cannot hold, and ask before one that takes most of its
        memory (running out part-way can freeze the whole computer, or end in a crash with nothing saved)."""
        from ..core.runner import RunTooBig, _gb, check_memory

        biggest = None
        for job in jobs:
            try:
                est = check_memory(job)
            except RunTooBig as e:
                QMessageBox.warning(self, "Too big for this computer", str(e))
                return False
            if biggest is None or est["total"] > biggest[0]:
                biggest = (est["total"], job)
        total, avail = D.memory_info()
        need = biggest[0] if biggest else 0
        if total and (need > 0.5 * total or (avail and need > avail)):
            free = f", {_gb(avail)} free now" if avail else ""
            ans = QMessageBox.question(
                self, "A big run", f"This run needs about {_gb(need)} of memory (the computer has {_gb(total)}{free}). "
                "Other programs may slow down while it runs. Start it?")
            return ans == QMessageBox.StandardButton.Yes
        return True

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
        key = (live.done, live.fragment)
        if key == getattr(self, "_live_key", None):
            return  # nothing new (e.g. the last ions are done and the results are being collected)
        t0 = time.perf_counter()
        with D.span("results: live update", ions=live.done):
            snap = live.snapshot()
            if snap is None:
                return
            self._live_key = key
            from ..results import Results

            try:
                self.results.live_fragment = live.fragment
                self.results.show_live(Results(snap), live.done, live.total, time.time() - live.t0)
            except Exception:
                pass
        # never spend more than about a sixth of the time redrawing: big runs update less often
        took = time.perf_counter() - t0
        base = 400 if live.total <= 200_000 else 1000
        self.timer.setInterval(int(min(5000, max(base, 6000 * took))))

    def _run_nothing(self):
        self._set_running(False)
        self.results.clear()
        self.results.heading.setText("Stopped before any ion finished")
        self.results.subheading.setText("Nothing to show or save. Run again for results.")
        self._status("Stopped before any ion finished: nothing to show or save")

    def _run_computed(self, res):
        """The last ion is done: show the results now; the files are written in the background."""
        D.mark("run: results handed over")
        self._set_running(False)
        self.last_res = res
        self.last_saved = None
        fl = self.editor.fluence_value()
        saving = getattr(self, "_run_saving", False) and res.n_ions > 0
        with D.span("results: show final"):
            self.results.show_results(res, fl, "Saving in the library…" if saving else None)
        D.mark("run: results shown")
        QTimer.singleShot(250, self.worker.results_drawn)  # once it is painted, the files are written
        s = res.summary()
        rp = s["projected_range_A"]
        if res.n_ions == 0:
            msg = "Stopped before any ion finished: nothing to show or save"
        elif getattr(res, "is_molecular", False):
            parts = ", ".join(f"{f['species']} {f['projected_range_A'] / 10:,.4g} nm" for f in s["fragments"]
                              if f["projected_range_A"] == f["projected_range_A"])
            msg = f"Done: {res.n_molecules:,} molecules in {res.elapsed_s:,.1f} s. Projected ranges: {parts}"
        elif rp == rp:
            msg = (f"Done: {res.n_ions:,} ions in {res.elapsed_s:,.1f} s. Projected range {rp / 10:,.4g} nm, "
                   f"straggling {s['straggling_A'] / 10:,.4g} nm")
        else:
            msg = f"Done: {res.n_ions:,} ions"
        self._status(msg + (". Saving the files…" if saving else ""))
        for w in s.get("warnings", []):
            self._log(f"Warning: {w}")
        self.a_export.setEnabled(True)
        self.a_report.setEnabled(False)
        self.a_folder.setEnabled(False)
        self.a_save_results.setEnabled(not saving)

    def _run_saved(self, res, saved, kind):
        """A run's files are written (in the library, or exported)."""
        self._log(f"Saved in {saved}")
        if kind == "export":
            self._status(f"Exported to {saved}")
            return
        place = getattr(self, "_run_place", None) or {}
        if res is self.last_res:
            self.last_saved = Path(saved)
            where = (f"Saved in the library under {place.get('project', '')} › {place.get('experiment', '')}: "
                     f"{Path(saved).name}" if place else f"Saved in {saved}")
            self.results.set_saved(where)
            self.a_report.setEnabled(True)
            self.a_folder.setEnabled(True)
            self.a_save_results.setEnabled(False)
            if self.msg.text().endswith("Saving the files…"):
                self.msg.setText(self.msg.text()[:-len(". Saving the files…")] + ". Saved in the library.")
        self._refresh_library(select=Path(saved))

    def _save_failed(self, res, tb, kind):
        self._log(tb)
        last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1]
        if res is self.last_res and kind == "library":
            self.results.set_saved("Not saved: " + last)
            self.a_save_results.setEnabled(True)
        QMessageBox.warning(self, "Cannot export" if kind == "export" else "The run could not be saved",
                            f"{last}\n\nThe Log page has the details.")

    def _run_failed(self, tb):
        self._set_running(False)
        self._log(tb)
        last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1]
        self.msg.setText("The run failed; see the Log page")
        QMessageBox.critical(self, "The run failed", f"{last}\n\nThe Log page has the details.")

    def save_results(self):
        """File the last run in the library (when it was not saved automatically)."""
        if self.last_res is None or self.last_saved is not None:
            return
        project, experiment = self.editor.library_place()
        try:
            folder = self.lib.new_run_dir(self.last_res.job, project, experiment, label=self.editor.run_label())
        except OSError as e:
            QMessageBox.warning(self, "Cannot save", str(e))
            return
        self._run_place = dict(project=project, experiment=experiment, label=self.editor.run_label(),
                               notes=self.editor.run_notes(), tags=self.editor.run_tags())
        self.a_save_results.setEnabled(False)
        self.results.set_saved("Saving in the library…")
        self._status(f"Saving in the library: {project} › {experiment}…")
        self.worker.save(self.last_res, folder, self.editor.selected_formats() or ["json"],
                         self.editor.fluence_value(), self._run_place)

    def export_results(self):
        """Write the last run's files to a folder of your choice (outside the library), in the background."""
        if self.last_res is None:
            return
        d = QFileDialog.getExistingDirectory(self, "Export the results to (a new, empty folder is best)",
                                             str(Path.home()))
        if not d:
            return
        target = Path(d)
        if any(target.iterdir()):
            target = unique_dir(target / slug(self.last_res.job.title))
        self._status(f"Exporting to {target}…")
        self.worker.save(self.last_res, target, self.editor.selected_formats() or ["json"], self.editor.fluence_value(),
                         None, kind="export")

    # ------------------------------------------------------------------ saved runs
    def open_run_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Open a saved run (its folder)", str(self.lib.root))
        if d:
            self.open_run_folder(Path(d))

    def open_run_folder(self, path):
        path = Path(path)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = L.load_results(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Cannot open the run", str(e))
            return
        QApplication.restoreOverrideCursor()
        meta = L.read_json(path / L.RUN_META)
        self.last_res = res
        self.last_saved = path
        self._shown = "run"
        self._run_dict = None  # a saved run: not compared with the setup above
        place = f"{meta['project']} › {meta['experiment']}\n{path}" if meta.get("project") else str(path)
        self.results.show_results(res, meta.get("fluence_cm2"), place)
        if meta.get("title"):
            self.results.heading.setText(meta["title"])
        for a in (self.a_report, self.a_folder, self.a_export):
            a.setEnabled(True)
        self.a_save_results.setEnabled(False)
        self.show_page("Results")
        self._status(f"Opened the saved run {path.name}")

    def use_setup(self, job_file):
        """Load a saved run's setup into the editor (without tying the editor to that file)."""
        try:
            data = self._read_job_dict(Path(job_file))
        except Exception as e:
            QMessageBox.warning(self, "Cannot read the setup", str(e))
            return
        data.pop("sweep", None)
        self.editor.set_dict(data)
        self.path = None
        self.file_has_sweep = False
        self.dirty = True
        self._update_title()
        self._update_placeholders()
        self._setup_changed()
        self.show_page("Results")
        self._status(f"Loaded the setup of {Path(job_file).parent.name}; change it and press Run")

    def load_batch_folder(self, folder):
        folder = Path(folder)
        src = folder / "batch.toml"
        if not src.exists():
            cands = [p for p in folder.glob("*.toml") if p.name != "job.toml"]
            src = cands[0] if cands else None
        if src is None:
            QMessageBox.information(self, "No batch file", "This batch was saved without its batch file.")
            return
        try:
            data = self._read_job_dict(src)
        except Exception as e:
            QMessageBox.warning(self, "Cannot read the batch file", str(e))
            return
        sweep = data.pop("sweep", None)
        self.editor.set_dict(data)
        if sweep:
            self.batch.set_sweep(sweep)
        self.path = None
        self.file_has_sweep = bool(sweep)
        self.dirty = True
        self._update_title()
        self._update_placeholders()
        self._setup_changed()
        self.show_page("Batch")

    @staticmethod
    def _read_job_dict(path: Path) -> dict:
        name = path.name.lower()
        if name.endswith(".toml"):
            from ..io import toml_loads

            return toml_loads(path.read_text(encoding="utf-8"))
        if name.endswith(".json"):
            return json.loads(path.read_text(encoding="utf-8"))
        from ..io import load_job

        d = load_job(path).model_dump(mode="json", exclude_none=True)
        d.pop("title", None)
        return d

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
            QMessageBox.information(self, "Nothing to vary", "Add at least one parameter with values on the Batch page.")
            self.show_page("Batch")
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
        if not self._memory_ok([job for _, job in plan]):
            return
        from ..batch import _batch_title

        project, experiment = self.editor.library_place()
        title = self.editor.run_label() or _batch_title(plan, list(sweep["parameters"]), [])
        try:
            outdir = self.lib.new_run_dir(plan[0][1], project, experiment, kind="batch", batch_title=title)
        except OSError as e:
            QMessageBox.warning(self, "Cannot save in the library", str(e))
            return
        meta = dict(project=project, experiment=experiment, label=self.editor.run_label(),
                    notes=self.editor.run_notes(), tags=self.editor.run_tags())
        total_ions = sum(j.simulation.ions for _, j in plan)
        self._t_batch = time.time()
        self.batch.started(outdir)
        self.show_page("Batch")
        fmts = list(dict.fromkeys((self.editor.selected_formats() or ["json"]) + ["raw"]))
        self.bworker.start(source, outdir, fmts, self.editor.fluence_value(), meta)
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

    def _batch_stage(self, text):
        """After the last run: the files still being written, instead of a full bar that seems stuck."""
        self.batch.stage(text)
        self.msg.setText(text)
        self.rate.setText("")
        self.bar.setRange(0, 0)  # a busy bar: no ions left to count
        self._log("        " + text)

    def _batch_finished(self, batch):
        self.bar.setRange(0, 1000)
        self._set_running(False)
        self.batch.finished(batch, time.time() - self._t_batch)
        self._status(self.batch.state.text())
        self._refresh_library(select=batch.outdir if batch.runs else None)

    def _batch_failed(self, tb):
        self.bar.setRange(0, 1000)
        self._set_running(False)
        self.batch.failed()
        self._log(tb)
        last = [ln for ln in tb.strip().splitlines() if ln.strip()][-1]
        QMessageBox.critical(self, "The batch failed", f"{last}\n\nThe Log page has the details.")

    # ------------------------------------------------------------------ misc
    # ------------------------------------------------------------------ updates
    def check_updates_quietly(self):
        """The automatic check: shows the bar only if there is something to install."""
        if updates.auto_check_enabled() and not self._installing:
            self.updater.check()

    def check_updates(self):
        """Help → Check for updates: a fresh check, with the update settings."""
        if self._installing:
            return
        d = UpdateDialog(self, self.updater)
        self._update_dialog = d
        ok = d.exec()
        self._update_dialog = None
        if updates.auto_check_enabled():
            self.update_timer.start()
        else:
            self.update_timer.stop()
        if ok and d.info is not None and d.info.available:
            self.update_bar.show_available(d.info)
            self.install_update()

    def _update_checked(self, info):
        if info.error:
            self._log(f"Update check: {info.error}")
            return
        self._log(f"Update check ({info.where}): {info.headline()}")
        if info.available and (self._update_dialog is not None or not updates.snoozed(info.key)):
            self.update_bar.show_available(info)

    def install_update(self):
        info = self.update_bar.info or self.updater.info
        if info is None or self._installing:
            return
        self._installing = True
        self.update_bar.show_installing()
        self.updater.install(info)

    def _update_installed(self, version):
        self._installing = False
        self._log(f"Installed STRATA {version}; restart to use it.")
        self.update_bar.show_installed(version)

    def _update_deferred(self, pending):
        self._installing = False
        self._pending_install = pending
        self._log(f"STRATA {pending.version} will be installed when STRATA closes ({pending.reason}).")
        self.update_bar.show_ready(pending.version)

    def _update_failed(self, msg):
        self._installing = False
        self._log(f"The update did not finish: {msg}")
        self.update_bar.show_failed(msg)

    def _report_last_update(self):
        done = updates.take_deferred_result()
        if not done:
            return
        if done.get("ok"):
            self._status(f"STRATA was updated to {done.get('version')}.")
        else:
            self.update_bar.show_failed(f"the last update ({done.get('version')}) did not finish. The details are in "
                                        f"{done.get('log')}")

    def restart(self):
        """Close (saving the setup as usual) and start STRATA again, so the new version runs."""
        deferred = self._pending_install is not None
        self._restarting = True
        if not self.close():  # a running simulation asks first
            self._restarting = False
            return
        if not deferred:  # otherwise the helper starts STRATA once the update is installed
            try:
                updates.spawn_detached(updates.restart_command())
            except OSError as e:
                QMessageBox.warning(None, "STRATA", f"STRATA could not start again by itself ({e}). Start it from "
                                    "the Start menu.")
        QApplication.quit()

    # ------------------------------------------------------------------ performance
    def _heartbeat(self):
        D.beat()
        self._heart_n += 1
        if self._heart_n % 10 == 0:  # twice a second: report freezes in the Log
            for fz in D.take_new_freezes():
                if fz["s"] >= 0.5:
                    self._log(D.freeze_line(fz))
        if self._heart_n % 20 == 1:  # every second: if this thread then stops for 6 s, every stack is written down
            D.arm_hang_dump()
        if D.recording and self._heart_n % 1200 == 600:  # every minute: the report so far, in case STRATA crashes
            try:
                D.write_report()
            except Exception:
                pass

    def show_crash_notice(self, records):
        """An earlier session ended without closing properly: say where its record is."""
        path = records[-1]
        self._log(f"STRATA did not close properly last time; what it was doing is in {path}")
        box = QMessageBox(self)
        box.setWindowTitle("STRATA closed unexpectedly")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("STRATA did not close properly last time (it crashed, or was ended because it stopped "
                    f"responding).\n\nWhat it was doing, and where, was written to\n{path}\n\nIt is a text file: "
                    "attach it to a message to report the problem, together with the performance report from the "
                    "same folder if you were recording one.")
        folder = box.addButton("Open its folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def record_performance_report(self):
        """Restart with recording on, so the report covers start-up too."""
        ans = QMessageBox.question(
            self, "Record a performance report",
            "STRATA will restart and note how long each part takes and where the window freezes, from "
            "start-up on. Use it as usual for a few minutes (wait for an estimate, do a run or two), then close "
            "it: the report is saved as a text file and you are shown where.\n\nNothing is sent anywhere.\n\n"
            "Restart now?")
        if ans != QMessageBox.StandardButton.Yes:
            return
        os.environ["STRATA_PROFILE"] = "1"  # the new copy inherits it
        self._restarting = True
        if not self.close():
            self._restarting = False
            os.environ.pop("STRATA_PROFILE", None)
            return
        try:
            updates.spawn_detached(updates.restart_command())
        except OSError as e:
            QMessageBox.warning(None, "STRATA", f"STRATA could not start again by itself ({e}). Start it with "
                                "'strata gui --profile' instead.")
        QApplication.quit()

    def save_performance_report(self, closing=False):
        try:
            path = D.write_report()
        except Exception as e:
            QMessageBox.warning(self, "No performance report", f"The report could not be written: {e}")
            return
        if closing:
            self.saved_report = path
        self._log(f"Performance report saved: {path}")
        box = QMessageBox(self)
        box.setWindowTitle("Performance report saved")
        box.setText(f"The performance report is saved as\n{path}\n\nIt is a text file: attach it to a message "
                    "to share it." + ("" if closing else "\n\nA fuller one is saved when you close STRATA."))
        folder = box.addButton("Open its folder", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is folder:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def _help(self, page):
        from .help import show_help

        self._help_dlg = show_help(self, page)

    def add_shortcut(self):
        from .. import shortcut as sc

        try:
            made = sc.install()
        except Exception as e:
            QMessageBox.warning(self, "No shortcut made", str(e))
            return
        if sys.platform == "win32":
            QMessageBox.information(self, "STRATA is in the Start menu",
                                    "Press the Windows key and type STRATA to start it.\n\nTo keep it on the taskbar, "
                                    "right-click STRATA in the search results (or this window's taskbar button) and "
                                    "choose 'Pin to taskbar'.")
        else:
            QMessageBox.information(self, "STRATA is in the applications menu", f"Made {made[0]}")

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


def _setup_key(d: dict) -> str:
    """The parts of a setup that change the physics (not its title, notes or files)."""
    return json.dumps({k: d.get(k) for k in ("ion", "target", "simulation")}, sort_keys=True, default=str)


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
        D.log_exception(etype, value, tb)
        try:
            win._log(text)
            QMessageBox.critical(win, "Something went wrong", f"{etype.__name__}: {value}\n\nThe Log page has the details.")
        except Exception:
            sys.__excepthook__(etype, value, tb)

    sys.excepthook = hook
