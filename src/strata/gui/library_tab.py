"""Library tab: every run and batch, filed by project and experiment, with notes, search and comparison."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
from PySide6.QtCore import QMimeData, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QStackedWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .. import library as L
from .plots import Chart, sci
from .theme import LIGHT, Theme
from .widgets import CopyTable


def _arrow(title: str) -> str:
    """'B 50 keV -> Si' as 'B 50 keV → Si' (titles are stored with '->' for plain-text consoles)."""
    return str(title).replace(" -> ", " → ")


PATH_ROLE = Qt.ItemDataRole.UserRole
KIND_ROLE = Qt.ItemDataRole.UserRole + 1
MIME = "application/x-strata-runs"

COLS = ["Title", "Date", "Ion", "Energy", "Target", "Mode", "Ions", "Rp (nm)", "ΔRp (nm)", "Vacancies", "Tags",
        "Notes", "Project › experiment"]


def _open(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def _num(v):
    return float("-inf") if v is None else float(v)


class SortItem(QTableWidgetItem):
    def __init__(self, text, key=None):
        super().__init__(text)
        self.key = key if key is not None else text.lower()

    def __lt__(self, other):
        b = getattr(other, "key", other.text())
        try:
            return self.key < b
        except TypeError:
            return str(self.key) < str(b)


class RunsTable(CopyTable):
    def __init__(self):
        super().__init__(0, len(COLS))
        self.setHorizontalHeaderLabels(COLS)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(22)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        h = self.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setSectionResizeMode(COLS.index("Notes"), QHeaderView.ResizeMode.Stretch)  # notes take the spare width
        h.setSectionsMovable(True)
        h.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        h.customContextMenuRequested.connect(self._header_menu)
        self.hidden_cols = {6, 8, 10}  # ions, straggling and tags: in the details and the search anyway

    def _header_menu(self, pos):
        m = QMenu(self)
        for c, name in enumerate(COLS):
            if c == 0:
                continue
            a = m.addAction(name)
            a.setCheckable(True)
            a.setChecked(c not in self.hidden_cols)
            a.toggled.connect(lambda on, col=c: self._toggle_col(col, on))
        m.exec(self.horizontalHeader().mapToGlobal(pos))

    def _toggle_col(self, col, on):
        if on:
            self.hidden_cols.discard(col)
        else:
            self.hidden_cols.add(col)
        self.setColumnHidden(col, not on)

    def mimeTypes(self):  # noqa: N802
        return [MIME]

    def mimeData(self, items):  # noqa: N802
        md = QMimeData()
        rows = sorted({i.row() for i in items})
        paths = [self.item(r, 0).data(PATH_ROLE) for r in rows if self.item(r, 0) is not None]
        md.setData(MIME, "\n".join(paths).encode("utf-8"))
        return md


class LibTree(QTreeWidget):
    dropped = Signal(list, str, str)

    def __init__(self):
        super().__init__()
        self.setHeaderHidden(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DropOnly)
        self.setDropIndicatorShown(True)

    def _target(self, e):
        it = self.itemAt(e.position().toPoint())
        return it if it is not None and it.data(0, KIND_ROLE) == "experiment" else None

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):  # noqa: N802
        if e.mimeData().hasFormat(MIME) and self._target(e) is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dropEvent(self, e):  # noqa: N802
        it = self._target(e)
        if it is None:
            e.ignore()
            return
        paths = [p for p in bytes(e.mimeData().data(MIME)).decode("utf-8").split("\n") if p]
        project, experiment = it.data(0, PATH_ROLE + 10)
        e.acceptProposedAction()
        self.dropped.emit(paths, project, experiment)


class ExperimentDialog(QDialog):
    """Choose (or type) a project and an experiment."""

    def __init__(self, choices: dict, title: str, project="", experiment="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.choices = choices
        self.project = QComboBox()
        self.project.setEditable(True)
        self.project.addItems(sorted(choices) or [L.DEFAULT_PROJECT])
        self.project.setCurrentText(project or (sorted(choices)[0] if choices else L.DEFAULT_PROJECT))
        self.experiment = QComboBox()
        self.experiment.setEditable(True)
        self.project.currentTextChanged.connect(self._fill)
        self._fill()
        if experiment:
            self.experiment.setCurrentText(experiment)
        f = QFormLayout(self)
        f.addRow(QLabel("Pick one, or type a new name to create it."))
        f.addRow("Project", self.project)
        f.addRow("Experiment", self.experiment)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _fill(self, *_):
        cur = self.experiment.currentText()
        self.experiment.clear()
        self.experiment.addItems(self.choices.get(self.project.currentText(), []) or [L.DEFAULT_EXPERIMENT])
        if cur:
            self.experiment.setCurrentText(cur)

    def values(self):
        return self.project.currentText().strip(), self.experiment.currentText().strip()


def read_profiles(folder: Path):
    """Depth profiles of a saved run from profiles.csv (fast), as {name: array}."""
    f = Path(folder) / "profiles.csv"
    if not f.exists():
        return None
    with open(f, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    if len(rows) < 2:
        return None
    head = [h.split(" [")[0] for h in rows[0]]
    data = np.array([[float(x) for x in r] for r in rows[1:]])
    return {h: data[:, i] for i, h in enumerate(head)}


def profile_of(prof: dict, kind: str, mode: str):
    if prof is None:
        return None
    if kind == "ions":
        return prof.get("ions")
    if kind == "vac":
        if mode == "quick":
            a, b = prof.get("vacancies_by_ions"), prof.get("vacancies_by_recoils")
            return None if a is None else a + (b if b is not None else 0)
        cols = [v for k, v in prof.items() if k.startswith("vacancies_") and not k.startswith("vacancies_by_")
                and not k.endswith("_err")]
        return sum(cols) if cols else None
    if kind == "ioniz":
        a, b = prof.get("ionization_by_ions"), prof.get("ionization_by_recoils")
        return None if a is None else a + (b if b is not None else 0)
    if kind == "phon":
        a, b = prof.get("phonons_by_ions"), prof.get("phonons_by_recoils")
        return None if a is None else a + (b if b is not None else 0)
    return None


KINDS = [("ions", "Ion distribution", "(atoms/cm³) / (atoms/cm²)", 1.0),
         ("vac", "Vacancies", "Vacancies / (nm · ion)", 10.0),
         ("ioniz", "Ionisation", "eV / (nm · ion)", 10.0),
         ("phon", "Phonons", "eV / (nm · ion)", 10.0)]


class LibraryTab(QWidget):
    open_run = Signal(object)  # Path of a run folder (or a batch's run folder)
    use_setup = Signal(object)  # Path of a job.toml
    load_batch = Signal(object)  # Path of a batch folder
    changed = Signal()

    def __init__(self, theme: Theme = LIGHT, parent=None, lib=None):
        super().__init__(parent)
        self.theme = theme
        self.lib = lib if lib is not None else L.Library()  # the window shares its own
        self._scope = ("all", "", "")
        self._shown = []
        self._profiles = {}
        self._current = None
        self._busy = False

        # ---- header
        self.root_label = QLabel("", objectName="Muted")
        self.root_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        b_change = QPushButton("Change folder…")
        b_change.clicked.connect(self.change_root)
        b_open = QPushButton("Open folder")
        b_open.clicked.connect(lambda: _open(self.lib.root))
        b_import = QPushButton("Import results…")
        b_import.setToolTip("Add a results folder made earlier (by 'strata run', 'strata batch' or an older version)")
        b_import.clicked.connect(self.import_results)
        b_refresh = QPushButton("Refresh")
        b_refresh.clicked.connect(lambda: self.refresh())

        # ---- tree
        self.tree = LibTree()
        self.tree.itemSelectionChanged.connect(self._scope_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.dropped.connect(self._dropped)
        b_proj = QPushButton("New project")
        b_proj.clicked.connect(self.new_project)
        b_exp = QPushButton("New experiment")
        b_exp.clicked.connect(self.new_experiment)

        # ---- table
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search: ion, energy, target, notes, tags, date…  (all the words must match)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda *_: self._fill_table())
        self.count = QLabel("", objectName="Muted")
        self.table = RunsTable()
        self.table.itemSelectionChanged.connect(self._selection_changed)
        self.table.cellDoubleClicked.connect(lambda r, c: self.open_selected())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._table_menu)
        self.table.horizontalHeader().setSortIndicator(1, Qt.SortOrder.DescendingOrder)  # newest first

        # ---- details: one run
        self.d_title = QLineEdit()
        self.d_title.editingFinished.connect(self._save_title)
        self.d_notes = QPlainTextEdit()
        self.d_notes.setPlaceholderText("Notes: what this run was for, what you found, which sample it matches…")
        self.d_notes.setMaximumHeight(90)
        self._notes_timer = QTimer(self, singleShot=True, interval=700)
        self._notes_timer.timeout.connect(self._save_notes)
        self.d_notes.textChanged.connect(lambda: None if self._busy else self._notes_timer.start())
        self.d_tags = QLineEdit()
        self.d_tags.setPlaceholderText("tags, separated by commas")
        self.d_tags.editingFinished.connect(self._save_tags)
        self.d_info = QLabel("")
        self.d_info.setWordWrap(True)
        self.d_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.d_info.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.b_open = QPushButton("Open results")
        self.b_open.clicked.connect(self.open_selected)
        self.b_setup = QPushButton("Use this setup")
        self.b_setup.setToolTip("Load this run's ion, target and settings into the setup bar")
        self.b_setup.clicked.connect(self._use_setup)
        self.b_report = QPushButton("Report")
        self.b_report.clicked.connect(self._open_report)
        self.b_folder = QPushButton("Folder")
        self.b_folder.clicked.connect(lambda: self._current and _open(self._current.path))
        self.b_move = QPushButton("Move to…")
        self.b_move.clicked.connect(self.move_selected)
        self.b_delete = QPushButton("Delete")
        self.b_delete.clicked.connect(self.delete_selected)
        self.b_restore = QPushButton("Restore")
        self.b_restore.clicked.connect(self.restore_selected)
        self.mini = Chart(theme, height=180)
        self.batch_runs = CopyTable(0, 3)
        self.batch_runs.setHorizontalHeaderLabels(["Run", "Settings", "Rp (nm)"])
        self.batch_runs.verticalHeader().setVisible(False)
        self.batch_runs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.batch_runs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.batch_runs.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.batch_runs.verticalHeader().setDefaultSectionSize(22)
        self.batch_runs.cellDoubleClicked.connect(self._open_batch_run)
        self.batch_runs.setToolTip("Double-click a run to open its results")
        self.right_stack = QStackedWidget()
        self.right_stack.addWidget(self.mini)
        self.right_stack.addWidget(self.batch_runs)

        run_page = QWidget()
        rl = QHBoxLayout(run_page)
        rl.setContentsMargins(0, 0, 0, 0)
        left = QVBoxLayout()
        f = QFormLayout()
        f.addRow("Title", self.d_title)
        f.addRow("Notes", self.d_notes)
        f.addRow("Tags", self.d_tags)
        left.addLayout(f)
        left.addWidget(self.d_info, 1)
        btns = QHBoxLayout()
        for b in (self.b_open, self.b_setup, self.b_report, self.b_folder, self.b_move, self.b_delete, self.b_restore):
            btns.addWidget(b)
        btns.addStretch(1)
        left.addLayout(btns)
        rl.addLayout(left, 3)
        rl.addWidget(self.right_stack, 2)

        # ---- details: several runs
        self.c_kind = QComboBox()
        for k, label, _, _ in KINDS:
            self.c_kind.addItem(label, k)
        self.c_kind.currentIndexChanged.connect(lambda *_: self._compare())
        self.c_chart = Chart(theme, height=200)
        self.c_diff = CopyTable(0, 0)
        self.c_diff.verticalHeader().setVisible(False)
        self.c_diff.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.c_diff.verticalHeader().setDefaultSectionSize(22)
        self.c_note = QLabel("", objectName="Muted")
        self.c_note.setWordWrap(True)
        cmp_page = QWidget()
        cl = QHBoxLayout(cmp_page)
        cl.setContentsMargins(0, 0, 0, 0)
        cv = QVBoxLayout()
        ch = QHBoxLayout()
        ch.addWidget(QLabel("Compare"))
        ch.addWidget(self.c_kind, 1)
        cv.addLayout(ch)
        cv.addWidget(self.c_chart, 1)
        dv = QVBoxLayout()
        dv.addWidget(QLabel("What differs between them", objectName="ChartTitle"))
        dv.addWidget(self.c_diff, 1)
        dv.addWidget(self.c_note)
        cl.addLayout(cv, 3)
        cl.addLayout(dv, 2)

        # ---- details: project / experiment
        self.f_name = QLabel("", objectName="Heading")
        self.f_info = QLabel("", objectName="Muted")
        self.f_info.setWordWrap(True)
        self.f_notes = QPlainTextEdit()
        self.f_notes.setPlaceholderText("Notes for this project or experiment: aims, samples, beam time, links…")
        self._fnotes_timer = QTimer(self, singleShot=True, interval=700)
        self._fnotes_timer.timeout.connect(self._save_folder_notes)
        self.f_notes.textChanged.connect(lambda: None if self._busy else self._fnotes_timer.start())
        folder_page = QWidget()
        fl = QVBoxLayout(folder_page)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.addWidget(self.f_name)
        fl.addWidget(self.f_info)
        fl.addWidget(self.f_notes, 1)

        self.hint = QLabel("Select a run to see and edit its details. Select two or more runs to compare them; "
                           "drag runs onto an experiment on the left to move them.", objectName="Muted")
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.details = QStackedWidget()
        for w in (self.hint, run_page, cmp_page, folder_page):
            self.details.addWidget(w)

        # ---- layout
        head = QHBoxLayout()
        head.addWidget(QLabel("Library folder:"))
        head.addWidget(self.root_label, 1)
        for b in (b_change, b_open, b_import, b_refresh):
            head.addWidget(b)
        tw = QWidget()
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(self.tree, 1)
        tb = QHBoxLayout()
        tb.addWidget(b_proj)
        tb.addWidget(b_exp)
        tl.addLayout(tb)
        rw = QWidget()
        rl2 = QVBoxLayout(rw)
        rl2.setContentsMargins(0, 0, 0, 0)
        sr = QHBoxLayout()
        sr.addWidget(self.search, 1)
        sr.addWidget(self.count)
        rl2.addLayout(sr)
        vs = QSplitter(Qt.Orientation.Vertical)
        vs.addWidget(self.table)
        vs.addWidget(self.details)
        vs.setStretchFactor(0, 3)
        vs.setStretchFactor(1, 2)
        rl2.addWidget(vs, 1)
        hs = QSplitter(Qt.Orientation.Horizontal)
        hs.addWidget(tw)
        hs.addWidget(rw)
        hs.setStretchFactor(1, 1)
        hs.setSizes([230, 900])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.addLayout(head)
        lay.addWidget(hs, 1)
        self.set_theme(theme)

    # ------------------------------------------------------------------ public
    def set_theme(self, theme):
        self.theme = theme
        for c in (self.mini, self.c_chart):
            c.set_theme(theme)

    def refresh(self, select=None):
        self.lib.root = L.library_root()
        self.lib.scan()
        self._profiles.clear()
        self.root_label.setText(str(self.lib.root))
        self._fill_tree()
        self._fill_table(select=select)
        self.changed.emit()

    def choices(self) -> dict:
        return self.lib.choices()

    # ------------------------------------------------------------------ tree
    def _fill_tree(self):
        self._busy = True
        self.tree.clear()
        bold = QFont(self.font())
        bold.setBold(True)
        all_entries = self.lib.entries()
        import datetime as dt

        week = (dt.datetime.now() - dt.timedelta(days=7)).isoformat()
        it_all = QTreeWidgetItem([f"All runs ({len(all_entries)})"])
        it_all.setData(0, KIND_ROLE, "all")
        it_recent = QTreeWidgetItem([f"Last 7 days ({sum(1 for e in all_entries if e.created >= week)})"])
        it_recent.setData(0, KIND_ROLE, "recent")
        self.tree.addTopLevelItem(it_all)
        self.tree.addTopLevelItem(it_recent)
        select = None
        for p in self.lib.projects:
            n = sum(len(x.entries) for x in p.experiments)
            pi = QTreeWidgetItem([f"{p.name} ({n})"])
            pi.setFont(0, bold)
            pi.setData(0, KIND_ROLE, "project")
            pi.setData(0, PATH_ROLE, str(p.path))
            pi.setData(0, PATH_ROLE + 10, (p.name, ""))
            self.tree.addTopLevelItem(pi)
            for x in p.experiments:
                xi = QTreeWidgetItem([f"{x.name} ({len(x.entries)})"])
                xi.setData(0, KIND_ROLE, "experiment")
                xi.setData(0, PATH_ROLE, str(x.path))
                xi.setData(0, PATH_ROLE + 10, (p.name, x.name))
                pi.addChild(xi)
                if self._scope == ("experiment", p.name, x.name):
                    select = xi
            pi.setExpanded(True)
            if self._scope == ("project", p.name, ""):
                select = pi
        if self.lib.deleted:
            di = QTreeWidgetItem([f"Deleted ({len(self.lib.deleted)})"])
            di.setData(0, KIND_ROLE, "deleted")
            di.setForeground(0, QBrush(QColor(self.theme.text2)))
            self.tree.addTopLevelItem(di)
            if self._scope[0] == "deleted":
                select = di
        if select is None:
            select = it_recent if self._scope[0] == "recent" else it_all
        self.tree.setCurrentItem(select)
        self._busy = False

    def _scope_changed(self):
        if self._busy:
            return
        it = self.tree.currentItem()
        if it is None:
            return
        kind = it.data(0, KIND_ROLE)
        names = it.data(0, PATH_ROLE + 10) or ("", "")
        self._scope = (kind, names[0], names[1])
        self._fill_table()
        if kind in ("project", "experiment"):
            self._show_folder(kind, it)

    def _scope_entries(self):
        kind, p, x = self._scope
        if kind == "deleted":
            return list(self.lib.deleted)
        es = self.lib.entries()
        if kind == "recent":
            import datetime as dt

            week = (dt.datetime.now() - dt.timedelta(days=7)).isoformat()
            return [e for e in es if e.created >= week]
        if kind == "project":
            return [e for e in es if e.project == p]
        if kind == "experiment":
            return [e for e in es if e.project == p and e.experiment == x]
        return es

    # ------------------------------------------------------------------ table
    def _fill_table(self, select=None):
        q = self.search.text().strip()
        es = [e for e in self._scope_entries() if not q or e.matches(q)]
        self._shown = es
        sel_paths = {str(select)} if select else {str(e.path) for e in self.selected()}
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        self.table.setRowCount(len(es))
        grey = QBrush(QColor(self.theme.text2))
        for r, e in enumerate(es):
            m = e.meta
            res = m.get("results") or {}
            if e.kind == "batch":
                en = m.get("energies_keV") or []
                energy = (f"{en[0]:g}–{en[-1]:g} keV" if len(en) > 1 else (f"{en[0]:g} keV" if en else ""))
                vals = [("Batch: " + _arrow(e.title), None), (m.get("created", "")[:16].replace("T", " "), m.get("created", "")),
                        (m.get("ion", ""), None), (energy, _num(en[0] if en else None)), (m.get("target", ""), None),
                        (m.get("mode", ""), None), (f"{m.get('n_runs', 0)} runs", _num(m.get("ions"))),
                        ("", float("-inf")), ("", float("-inf")), ("", float("-inf"))]
            else:
                vals = [(_arrow(e.title) + ("  (stopped)" if m.get("status") == "stopped" else ""), None),
                        (m.get("created", "")[:16].replace("T", " "), m.get("created", "")),
                        (m.get("ion", ""), None),
                        (f"{m.get('energy_keV', 0):g} keV" if m.get("energy_keV") is not None else "",
                         _num(m.get("energy_keV"))),
                        (m.get("target", ""), None), (m.get("mode", ""), None),
                        (f"{m.get('ions_done', m.get('ions', 0)) or 0:,}", _num(m.get("ions_done", m.get("ions")))),
                        (sci(res.get("rp_nm"), 4) if res.get("rp_nm") is not None else "", _num(res.get("rp_nm"))),
                        (sci(res.get("drp_nm"), 4) if res.get("drp_nm") is not None else "", _num(res.get("drp_nm"))),
                        (sci(res.get("vac"), 4) if res.get("vac") is not None else "", _num(res.get("vac")))]
            notes = (m.get("notes") or "").strip().splitlines()
            vals += [(", ".join(m.get("tags", [])), None), ((notes[0][:80] + ("…" if len(notes) > 1 or len(notes[0]) > 80
                                                                              else "")) if notes else "", None),
                     (f"{e.project} › {e.experiment}", None)]
            for c, (text, key) in enumerate(vals):
                it = SortItem(text, key)
                if c in (3, 6, 7, 8, 9):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c == 0:
                    it.setData(PATH_ROLE, str(e.path))
                    it.setToolTip((m.get("notes") or "") or str(e.path))
                if m.get("status") == "stopped" or self._scope[0] == "deleted":
                    it.setForeground(grey)
                self.table.setItem(r, c, it)
        self.table.setSortingEnabled(True)
        for c in range(len(COLS)):
            self.table.setColumnHidden(c, c in self.table.hidden_cols or (c == 12 and self._scope[0] == "experiment"))
        self.table.blockSignals(False)
        if not es:
            self.count.setText("no runs" if not q else "nothing matches")
        else:
            self.count.setText(f"{len(es)} run{'s' if len(es) != 1 else ''}")
        widths = [220, 104, 44, 68, 140, 50, 64, 64, 64, 76, 90, 120, 170]
        for c, w in enumerate(widths):
            if self.table.columnWidth(c) < 40 or not getattr(self, "_sized", False):
                self.table.setColumnWidth(c, w)
        self._sized = True
        if sel_paths:
            for r in range(self.table.rowCount()):
                if self.table.item(r, 0).data(PATH_ROLE) in sel_paths:
                    self.table.selectRow(r)
        self._selection_changed()

    def selected(self) -> list:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        by_path = {str(e.path): e for e in self._shown}
        out = []
        for r in rows:
            it = self.table.item(r, 0)
            if it is not None and it.data(PATH_ROLE) in by_path:
                out.append(by_path[it.data(PATH_ROLE)])
        return out

    def _selection_changed(self):
        sel = self.selected()
        if len(sel) == 1:
            self._show_entry(sel[0])
        elif len(sel) > 1:
            self._current = None
            self._compare()
        elif self._scope[0] in ("project", "experiment"):
            it = self.tree.currentItem()
            if it is not None:
                self._show_folder(self._scope[0], it)
        else:
            self._current = None
            self.details.setCurrentIndex(0)

    # ------------------------------------------------------------------ details
    def _show_entry(self, e):
        self._current = e
        m = e.meta
        self._busy = True
        self.d_title.setText(e.title)
        self.d_notes.setPlainText(m.get("notes", ""))
        self.d_tags.setText(", ".join(m.get("tags", [])))
        self._busy = False
        deleted = self._scope[0] == "deleted"
        res = m.get("results") or {}
        rows = [f"<b>{m.get('created', '')[:16].replace('T', ' ')}</b> · {e.project} › {e.experiment}"
                + (" · <i>stopped early</i>" if m.get("status") == "stopped" else "")]
        if e.kind == "batch":
            params = ", ".join((m.get("parameters") or {}).values())
            rows.append(f"Batch of {m.get('n_runs', 0)} runs varying {params or 'several settings'}; "
                        f"{m.get('ions', 0):,} ions in all, {m.get('elapsed_s', 0):,.0f} s")
            rows.append(f"Ion {m.get('ion', '')} into {m.get('target', '')} · {m.get('mode', '')} mode")
        else:
            ang = f" at {m['angle_deg']:g}°" if m.get("angle_deg") else ""
            rows.append(f"{m.get('ion', '')} ({m.get('ion_mass', 0):.3f} u), {m.get('energy_keV', 0):g} keV{ang} into "
                        f"{m.get('target', '')}")
            rows.append(f"{m.get('mode', '')} mode · {m.get('ions_done', m.get('ions', 0)) or 0:,} ions · seed "
                        f"{m.get('seed', '–')}" + (f" · fluence {sci(m['fluence_cm2'])} ions/cm²"
                                                     if m.get("fluence_cm2") else ""))
            parts = []
            if res.get("rp_nm") is not None:
                parts.append(f"Rp <b>{sci(res['rp_nm'], 4)} nm</b>")
            if res.get("drp_nm") is not None:
                parts.append(f"ΔRp {sci(res['drp_nm'], 4)} nm")
            if res.get("lat_nm") is not None:
                parts.append(f"lateral {sci(res['lat_nm'], 4)} nm")
            if res.get("vac"):
                parts.append(f"{sci(res['vac'], 4)} vacancies/ion")
            if res.get("sputter"):
                parts.append(f"sputtering {sci(res['sputter'], 3)}")
            if res.get("peak_conc"):
                parts.append(f"peak {sci(res['peak_conc'], 3)} cm⁻³")
            if parts:
                rows.append(" · ".join(parts))
        rows.append(f'<span style="color:{self.theme.text2}">{e.path}</span>')
        self.d_info.setText("<br>".join(rows))
        self.b_open.setVisible(e.kind == "run" and not deleted)
        self.b_open.setEnabled(e.has_raw)
        self.b_open.setToolTip("" if e.has_raw else "Saved without its raw data: use Report, or run the setup again")
        self.b_setup.setVisible(not deleted)
        self.b_setup.setText("Load into Batch" if e.kind == "batch" else "Use this setup")
        self.b_report.setEnabled((e.path / ("batch_report.html" if e.kind == "batch" else "report.html")).exists())
        self.b_move.setVisible(not deleted)
        self.b_delete.setVisible(not deleted)
        self.b_restore.setVisible(deleted)
        for w in (self.d_title, self.d_notes, self.d_tags):
            w.setEnabled(not deleted)
        if e.kind == "batch":
            runs = m.get("runs", [])
            self.batch_runs.setRowCount(len(runs))
            for i, r in enumerate(runs):
                rp = (r.get("results") or {}).get("rp_nm")
                for c, v in enumerate([r.get("id", ""), r.get("label", ""), sci(rp, 4) if rp is not None else ""]):
                    it = QTableWidgetItem(v)
                    if c == 0:
                        it.setData(PATH_ROLE, str(e.path / r.get("folder", "")))
                    self.batch_runs.setItem(i, c, it)
            self.batch_runs.resizeColumnToContents(0)
            self.right_stack.setCurrentIndex(1)
        else:
            self.right_stack.setCurrentIndex(0)
            prof = self._profile(e)
            y = profile_of(prof, "ions", m.get("mode", ""))
            if y is not None:
                last = np.nonzero(y > 0)[0]
                xr = (0, float(prof["depth_nm"][last[-1]]) * 1.08) if len(last) else None
                self.mini.set_data([{"name": "Ions", "x": prof["depth_nm"], "y": y, "color": self.theme.cat_color(0)}],
                                   "Depth (nm)", "(atoms/cm³) / (atoms/cm²)", "Ion distribution", "", x_range=xr)
            else:
                self.mini.clear()
        self.details.setCurrentIndex(1)

    def _profile(self, e):
        key = str(e.path)
        if key not in self._profiles:
            prof = read_profiles(e.path)
            if prof is None and e.has_raw:
                try:
                    res = L.load_results(e.path)
                    prof = {"depth_nm": res.depth_A / 10.0}
                    for p in res.profiles():
                        prof[p.name] = p.values
                except Exception:
                    prof = None
            self._profiles[key] = prof
        return self._profiles[key]

    def _compare(self):
        sel = [e for e in self.selected() if e.kind == "run"][:8]
        skipped = len(self.selected()) - len(sel)
        if not sel:
            self.details.setCurrentIndex(0)
            return
        from ..io import load_job

        kind = self.c_kind.currentData()
        _, label, unit, scale = next(k for k in KINDS if k[0] == kind)
        jobs = []
        for e in sel:
            try:
                jobs.append(load_job(e.path / "job.toml"))
            except Exception:
                jobs.append(None)
        diffs = L.job_differences([j for j in jobs if j is not None]) if all(jobs) else []
        names, used = L.distinguishing_labels(diffs, len(sel))
        for i, e in enumerate(sel):
            if not names[i]:
                names[i] = _arrow(e.title)
            if names[i] in names[:i]:
                names[i] += f" ({e.created[11:16]})"
        series = []
        last = 0.0
        for i, e in enumerate(sel):
            prof = self._profile(e)
            y = profile_of(prof, kind, e.meta.get("mode", ""))
            if y is None:
                continue
            y = y * scale
            series.append({"name": names[i], "x": prof["depth_nm"], "y": y, "color": self.theme.cat_color(i)})
            nz = np.nonzero(y > 0)[0]
            if len(nz):
                last = max(last, float(prof["depth_nm"][nz[-1]]))
        sub = " and ".join(lab.split(" (")[0].lower() for lab in used)
        self.c_chart.set_data(series, "Depth (nm)", unit, label, f"lines labelled by {sub}" if sub else "",
                              x_range=(0, last * 1.05) if last > 0 else None)
        # differences + key results
        rows = list(diffs)
        metrics = [("Projected range (nm)", "rp_nm"), ("Range straggling (nm)", "drp_nm"),
                   ("Lateral straggling (nm)", "lat_nm"), ("Vacancies per ion", "vac"), ("Backscattered (%)", "back_pct"),
                   ("Sputtering yield", "sputter"), ("Peak concentration (cm⁻³)", "peak_conc")]
        res_rows = []
        for lab, key in metrics:
            vals = [(e.meta.get("results") or {}).get(key) for e in sel]
            if any(v not in (None, 0, 0.0) for v in vals):
                res_rows.append((lab, vals))
        self.c_diff.clear()
        self.c_diff.setColumnCount(len(sel) + 1)
        self.c_diff.setHorizontalHeaderLabels(["Setting"] + names)
        all_rows = ([("Settings that differ", None)] + rows if rows else [("All settings are the same", None)]) + \
            [("Results", None)] + res_rows
        self.c_diff.setRowCount(len(all_rows))
        bold = QFont(self.font())
        bold.setBold(True)
        for r, (lab, vals) in enumerate(all_rows):
            it = QTableWidgetItem(lab)
            if vals is None:
                it.setFont(bold)
            self.c_diff.setItem(r, 0, it)
            for c, v in enumerate(vals or []):
                txt = sci(v, 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else ("–" if v is None else str(v))
                cell = QTableWidgetItem(txt)
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.c_diff.setItem(r, c + 1, cell)
        self.c_diff.resizeColumnsToContents()
        note = []
        if skipped:
            note.append(f"{skipped} batch or extra run(s) not shown (up to 8 runs at a time).")
        self.c_note.setText(" ".join(note))
        self.details.setCurrentIndex(2)

    def _show_folder(self, kind, it):
        path = Path(it.data(0, PATH_ROLE))
        p, x = it.data(0, PATH_ROLE + 10)
        meta = L.read_json(path / (L.PROJECT_META if kind == "project" else L.EXPERIMENT_META))
        self._busy = True
        self.f_name.setText(p if kind == "project" else f"{p} › {x}")
        n = len(self._scope_entries())
        what = "Project" if kind == "project" else "Experiment"
        created = meta.get("created", "")[:10]
        self.f_info.setText(f"{what} · {n} run{'s' if n != 1 else ''}" + (f" · created {created}" if created else "")
                            + f" · {path}")
        self.f_notes.setPlainText(meta.get("notes", ""))
        self.f_notes.setProperty("kind", kind)
        self.f_notes.setProperty("path", str(path))
        self._busy = False
        if not self.selected():
            self.details.setCurrentIndex(3)

    # ------------------------------------------------------------------ editing
    def _save_title(self):
        e = self._current
        if e is None or self._busy:
            return
        t = self.d_title.text().strip()
        if t and t != e.title:
            self.lib.update(e, title=t)
            self._update_row(e)

    def _save_notes(self):
        e = self._current
        if e is None:
            return
        notes = self.d_notes.toPlainText()
        if notes != e.meta.get("notes", ""):
            self.lib.update(e, notes=notes)
            self._update_row(e)

    def _save_tags(self):
        e = self._current
        if e is None or self._busy:
            return
        tags = [t.strip() for t in self.d_tags.text().split(",") if t.strip()]
        if tags != e.meta.get("tags", []):
            self.lib.update(e, tags=tags)
            self._update_row(e)

    def _save_folder_notes(self):
        kind, path = self.f_notes.property("kind"), self.f_notes.property("path")
        if kind and path:
            self.lib.set_notes(kind, Path(path), self.f_notes.toPlainText())

    def _update_row(self, e):
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is not None and it.data(PATH_ROLE) == str(e.path):
                m = e.meta
                prefix = "Batch: " if e.kind == "batch" else ""
                it.setText(prefix + _arrow(e.title) + ("  (stopped)" if m.get("status") == "stopped" else ""))
                it.setToolTip(m.get("notes") or str(e.path))
                self.table.item(r, 10).setText(", ".join(m.get("tags", [])))
                notes = (m.get("notes") or "").strip().splitlines()
                self.table.item(r, 11).setText(notes[0][:80] if notes else "")

    # ------------------------------------------------------------------ actions
    def open_selected(self):
        sel = self.selected()
        if len(sel) == 1:
            e = sel[0]
            if e.kind == "batch":
                rep = e.path / "batch_report.html"
                if rep.exists():
                    _open(rep)
            elif e.has_raw and self._scope[0] != "deleted":
                self.open_run.emit(e.path)
            elif (e.path / "report.html").exists():
                _open(e.path / "report.html")

    def _open_batch_run(self, row, col):
        it = self.batch_runs.item(row, 0)
        if it is not None:
            p = Path(it.data(PATH_ROLE))
            if (p / L.RAW).exists():
                self.open_run.emit(p)
            elif (p / "report.html").exists():
                _open(p / "report.html")

    def _use_setup(self):
        e = self._current
        if e is None:
            return
        if e.kind == "batch":
            self.load_batch.emit(e.path)
        elif (e.path / "job.toml").exists():
            self.use_setup.emit(e.path / "job.toml")

    def _open_report(self):
        e = self._current
        if e is not None:
            rep = e.path / ("batch_report.html" if e.kind == "batch" else "report.html")
            if rep.exists():
                _open(rep)

    def move_selected(self, *_):
        sel = self.selected()
        if not sel:
            return
        d = ExperimentDialog(self.lib.choices(), f"Move {len(sel)} item{'s' if len(sel) > 1 else ''} to", sel[0].project,
                             sel[0].experiment, self)
        if d.exec() != QDialog.DialogCode.Accepted:
            return
        self._move(sel, *d.values())

    def _move(self, entries, project, experiment):
        moved = None
        errors = []
        for e in entries:
            try:
                moved = self.lib.move(e, project or L.DEFAULT_PROJECT, experiment or L.DEFAULT_EXPERIMENT)
            except OSError as exc:
                errors.append(f"{e.path.name}: {exc}")
        if errors:
            QMessageBox.warning(self, "Some items were not moved",
                                "Close any open files from these runs (Excel, for example) and try again.\n\n"
                                + "\n".join(errors))
        self.refresh(select=moved)

    def _dropped(self, paths, project, experiment):
        es = [e for e in self.lib.entries() if str(e.path) in set(paths)]
        if es:
            self._move(es, project, experiment)

    def delete_selected(self):
        sel = self.selected()
        if not sel:
            return
        ans = QMessageBox.question(
            self, "Delete", f"Move {len(sel)} item{'s' if len(sel) > 1 else ''} to Deleted?\n\n"
            "They stay in the library's Deleted folder, and can be restored, until you empty it.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        for e in sel:
            try:
                self.lib.delete(e.path)
            except OSError as exc:
                QMessageBox.warning(self, "Not deleted", f"{e.path.name}: {exc}")
        self.refresh()

    def restore_selected(self):
        for e in self.selected():
            try:
                self.lib.restore(e)
            except OSError as exc:
                QMessageBox.warning(self, "Not restored", f"{e.path.name}: {exc}")
        self.refresh()

    def new_project(self):
        name, ok = QInputDialog.getText(self, "New project", "Project name:")
        if ok and name.strip():
            self.lib.ensure_project(name.strip())
            exp, ok2 = QInputDialog.getText(self, "New project", "First experiment in it:", text=L.DEFAULT_EXPERIMENT)
            self.lib.ensure_experiment(name.strip(), exp.strip() if ok2 and exp.strip() else L.DEFAULT_EXPERIMENT)
            self._scope = ("experiment", name.strip(), exp.strip() if ok2 and exp.strip() else L.DEFAULT_EXPERIMENT)
            self.refresh()

    def new_experiment(self):
        kind, p, _ = self._scope
        projects = sorted(self.lib.choices())
        if kind not in ("project", "experiment"):
            if not projects:
                return self.new_project()
            p, ok = QInputDialog.getItem(self, "New experiment", "In project:", projects, 0, True)
            if not ok or not p.strip():
                return
        name, ok = QInputDialog.getText(self, "New experiment", f"Experiment name (in {p}):")
        if ok and name.strip():
            self.lib.ensure_experiment(p.strip(), name.strip())
            self._scope = ("experiment", p.strip(), name.strip())
            self.refresh()

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        kind = it.data(0, KIND_ROLE)
        m = QMenu(self)
        if kind in ("project", "experiment"):
            path = Path(it.data(0, PATH_ROLE))
            if kind == "project":
                m.addAction("New experiment…", lambda: (self.tree.setCurrentItem(it), self.new_experiment()))
            m.addAction("Rename…", lambda: self._rename(kind, path, it))
            m.addAction("Open folder", lambda: _open(path))
            m.addSeparator()
            m.addAction(f"Delete {kind}…", lambda: self._delete_folder(kind, path))
        elif kind == "deleted":
            m.addAction("Empty Deleted…", self._empty_deleted)
        else:
            m.addAction("New project…", self.new_project)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _rename(self, kind, path, it):
        p, x = it.data(0, PATH_ROLE + 10)
        old = p if kind == "project" else x
        name, ok = QInputDialog.getText(self, f"Rename {kind}", "New name:", text=old)
        if not ok or not name.strip() or name.strip() == old:
            return
        try:
            self.lib.rename_folder(kind, path, name.strip())
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Not renamed", f"{exc}\n\nClose any open files from this {kind} and try again.")
            return
        self._scope = ("project", name.strip(), "") if kind == "project" else ("experiment", p, name.strip())
        self.refresh()

    def _delete_folder(self, kind, path):
        n = sum(1 for _ in path.rglob(L.RUN_META))
        ans = QMessageBox.question(self, f"Delete {kind}",
                                   f"Move this {kind} and its {n} run(s) to Deleted?\n\nThey can be restored from "
                                   "the library's Deleted folder until you empty it.")
        if ans == QMessageBox.StandardButton.Yes:
            try:
                self.lib.delete(path)
            except OSError as exc:
                QMessageBox.warning(self, "Not deleted", str(exc))
            self._scope = ("all", "", "")
            self.refresh()

    def _empty_deleted(self):
        ans = QMessageBox.question(self, "Empty Deleted", f"Permanently delete the {len(self.lib.deleted)} item(s) in "
                                   "Deleted? This cannot be undone.")
        if ans == QMessageBox.StandardButton.Yes:
            self.lib.empty_deleted()
            self._scope = ("all", "", "")
            self.refresh()

    def _table_menu(self, pos):
        sel = self.selected()
        if not sel:
            return
        m = QMenu(self)
        if self._scope[0] == "deleted":
            m.addAction("Restore", self.restore_selected)
        else:
            if len(sel) == 1:
                m.addAction("Open", self.open_selected)
                m.addAction("Load into Batch" if sel[0].kind == "batch" else "Use this setup", self._use_setup)
                m.addAction("Open folder", lambda: _open(sel[0].path))
            m.addAction("Move to…", self.move_selected)
            m.addSeparator()
            m.addAction("Delete…", self.delete_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def change_root(self):
        d = QFileDialog.getExistingDirectory(self, "Library folder", str(self.lib.root))
        if d:
            L.set_library_root(d)
            self._scope = ("all", "", "")
            self.refresh()

    def import_results(self):
        src = QFileDialog.getExistingDirectory(self, "Choose a results folder to add to the library", str(Path.home()))
        if not src:
            return
        kind, p, x = self._scope
        dlg = ExperimentDialog(self.lib.choices(), "Add to the library", p, x, self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            dest = self.lib.import_folder(src, *dlg.values())
        except Exception as exc:
            QMessageBox.warning(self, "Not imported", str(exc))
            return
        self.refresh(select=dest)
