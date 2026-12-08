"""Batch tab: vary parameters of the job in the setup bar, run every combination, compare."""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QProgressBar, QPushButton, QSplitter,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..batch import METRICS, chart_axes, param_label
from .plots import Chart, sci
from .theme import LIGHT, Theme
from .widgets import CopyTable

PARAMS = [
    ("ion.energy_keV", "Energy (keV)"),
    ("ion.species", "Ion"),
    ("ion.angle_deg", "Angle (deg)"),
    ("ion.mass", "Ion mass (u)"),
    ("simulation.ions", "Number of ions"),
    ("simulation.seed", "Random seed"),
    ("simulation.mode", "Calculation mode"),
    ("target.0.thickness", "Layer 1 thickness"),
    ("target.0.density", "Layer 1 density"),
    ("target.1.thickness", "Layer 2 thickness"),
    ("target.0.elements.0.Ed", "Layer 1, element 1 Ed"),
]

EXAMPLES = {
    "ion.energy_keV": "10, 20, 50, 100, 200",
    "ion.species": "B, P, As",
    "ion.angle_deg": "0, 7, 15, 30, 45, 60",
    "simulation.seed": "1, 2, 3, 4",
    "target.0.thickness": "20 nm, 50 nm, 100 nm",
}


def parse_values(text: str) -> list:
    out = []
    for part in text.split(","):
        p = part.strip().strip('"').strip("'")
        if not p:
            continue
        try:
            v = float(p)
            out.append(int(v) if v.is_integer() and "." not in p and "e" not in p.lower() else v)
        except ValueError:
            out.append(p)
    return out


def _fmt(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


class BatchTab(QWidget):
    run_clicked = Signal()
    stop_clicked = Signal()
    save_clicked = Signal()
    open_clicked = Signal()
    changed = Signal()

    def __init__(self, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.runs = []
        self.params = []
        self.outdir = None

        intro = QLabel("Runs the setup above once for each combination of the values below. Every run is saved "
                       "with its report, and the batch adds a summary table, an Excel workbook and a batch report.",
                       objectName="Muted")
        intro.setWordWrap(True)

        self.sweep = CopyTable(0, 2)
        self.sweep.setHorizontalHeaderLabels(["Parameter", "Values (comma separated)"])
        self.sweep.verticalHeader().setVisible(False)
        self.sweep.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.sweep.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.sweep.verticalHeader().setDefaultSectionSize(26)
        self.sweep.itemChanged.connect(self._sweep_changed)
        add = QPushButton("Add parameter")
        add.clicked.connect(lambda: self.add_param())
        rem = QPushButton("Remove")
        rem.clicked.connect(self.remove_param)
        self.combine = QComboBox()
        self.combine.addItem("every combination", "product")
        self.combine.addItem("pair the lists in order", "zip")
        self.combine.currentIndexChanged.connect(self._sweep_changed)
        self.count = QLabel("", objectName="Muted")
        self.reading = QLabel("", objectName="Muted")  # how each ion in the list is read (52Cr16O = 52Cr + 16O)
        self.reading.setWordWrap(True)
        self.reading.setVisible(False)

        self.dest = QLabel("", objectName="Muted")
        self.dest.setWordWrap(True)

        self.run_btn = QPushButton("Run batch", objectName="Primary")
        self.run_btn.setMinimumWidth(96)
        self.run_btn.clicked.connect(self.run_clicked)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_clicked)
        self.open_btn = QPushButton("Load batch file…")
        self.open_btn.clicked.connect(self.open_clicked)
        self.save_btn = QPushButton("Save batch file…")
        self.save_btn.clicked.connect(self.save_clicked)
        self.report_btn = QPushButton("Open batch report")
        self.report_btn.setEnabled(False)
        self.report_btn.clicked.connect(self.open_report)
        self.folder_btn = QPushButton("Open folder")
        self.folder_btn.setEnabled(False)
        self.folder_btn.clicked.connect(self.open_folder)

        self.state = QLabel("", objectName="Muted")
        self.state.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setVisible(False)

        self.metric_box = QComboBox()  # not "metric": that name is a Qt drawing method
        self.metric_box.currentIndexChanged.connect(self.refresh_chart)
        self.group = QComboBox()
        self.group.currentIndexChanged.connect(self.refresh_chart)
        self.group_label = QLabel("Group")
        self.chart = Chart(theme, height=240)
        self.table = CopyTable(0, 0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.setAlternatingRowColors(True)
        self.table.cellDoubleClicked.connect(self._open_run)
        self.table.setToolTip("Double-click a run to open its report")

        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(12, 10, 12, 4)
        tl.addWidget(intro)
        tl.addWidget(self.sweep)
        tl.addWidget(self.reading)
        r = QHBoxLayout()
        r.addWidget(add)
        r.addWidget(rem)
        r.addSpacing(12)
        r.addWidget(QLabel("Runs:"))
        r.addWidget(self.combine)
        r.addWidget(self.count)
        r.addStretch(1)
        r.addWidget(self.run_btn)
        r.addWidget(self.stop_btn)
        tl.addLayout(r)
        b = QHBoxLayout()
        b.addWidget(self.dest, 1)
        for w in (self.open_btn, self.save_btn, self.report_btn, self.folder_btn):
            b.addWidget(w)
        tl.addLayout(b)
        tl.addWidget(self.state)
        tl.addWidget(self.bar)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(12, 4, 12, 12)
        c = QHBoxLayout()
        c.addWidget(QLabel("Chart"))
        c.addWidget(self.metric_box)
        c.addSpacing(12)
        c.addWidget(self.group_label)
        c.addWidget(self.group)
        c.addStretch(1)
        self.metric_box.setMinimumWidth(240)
        self.group.setMinimumWidth(160)
        bl.addLayout(c)
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.chart)
        split.addWidget(self.table)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        self.table.setMinimumHeight(110)
        bl.addWidget(split, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(top)
        lay.addWidget(bottom, 1)
        self.add_param("ion.energy_keV", EXAMPLES["ion.energy_keV"])
        self._fill_metric_choices()

    def set_theme(self, theme):
        self.theme = theme
        self.chart.set_theme(theme)
        self.refresh_chart()

    # ------------------------------------------------------------------ sweep editing
    def add_param(self, path=None, values=None):
        used = set(self.sweep_dict().get("parameters", {}))
        if path is None:
            path = next((p for p, _ in PARAMS if p not in used), "ion.energy_keV")
        r = self.sweep.rowCount()
        self.sweep.blockSignals(True)
        self.sweep.insertRow(r)
        combo = QComboBox()
        combo.setEditable(True)
        for p, label in PARAMS:
            combo.addItem(f"{label}  [{p}]", p)
        i = combo.findData(path)
        if i < 0:
            combo.addItem(path, path)
            i = combo.count() - 1
        combo.setCurrentIndex(i)
        combo.setToolTip("Choose a parameter or type a path into the job, e.g. target.1.elements.0.Es")
        combo.currentIndexChanged.connect(lambda *_: self._combo_changed(combo))
        combo.lineEdit().editingFinished.connect(lambda: self._combo_changed(combo))
        self.sweep.setCellWidget(r, 0, combo)
        self.sweep.setItem(r, 1, QTableWidgetItem(values if values is not None else EXAMPLES.get(path, "")))
        self.sweep.blockSignals(False)
        self._sweep_changed()

    def remove_param(self):
        r = self.sweep.currentRow()
        if r < 0:
            r = self.sweep.rowCount() - 1
        if r >= 0:
            self.sweep.removeRow(r)
            self._sweep_changed()

    def _combo_changed(self, combo):
        path = self._path_of(combo)
        for r in range(self.sweep.rowCount()):
            if self.sweep.cellWidget(r, 0) is combo:
                it = self.sweep.item(r, 1)
                if it is not None and not it.text().strip() and path in EXAMPLES:
                    it.setText(EXAMPLES[path])
        self._sweep_changed()

    @staticmethod
    def _path_of(combo) -> str:
        text = combo.currentText().strip()
        if "[" in text and text.endswith("]"):
            return text.rsplit("[", 1)[1][:-1].strip()
        data = combo.currentData()
        if data and combo.itemText(combo.currentIndex()) == text:
            return data
        return text

    def sweep_dict(self) -> dict:
        params = {}
        for r in range(self.sweep.rowCount()):
            combo = self.sweep.cellWidget(r, 0)
            it = self.sweep.item(r, 1)
            if combo is None or it is None:
                continue
            vals = parse_values(it.text())
            path = self._path_of(combo)
            if path and vals:
                params[path] = vals
        return {"parameters": params, "combine": self.combine.currentData()} if params else {}

    def set_sweep(self, sweep: dict):
        self.sweep.setRowCount(0)
        sweep = dict(sweep or {})
        params = dict(sweep.pop("parameters", {}) or {})
        combine = sweep.pop("combine", "product")
        sweep.pop("name", None)
        params.update({k: v for k, v in sweep.items() if isinstance(v, list)})
        for k, v in params.items():
            self.add_param(k, ", ".join(_fmt(x) for x in v))
        self.combine.setCurrentIndex(max(self.combine.findData(combine), 0))
        self._sweep_changed()

    def n_runs(self) -> int:
        d = self.sweep_dict()
        if not d:
            return 0
        lens = [len(v) for v in d["parameters"].values()]
        if d["combine"] == "zip":
            return lens[0] if len(set(lens)) == 1 else -1
        return math.prod(lens)

    def _sweep_changed(self, *_):
        from .editor import fit_height

        fit_height(self.sweep, 2, 5)
        n = self.n_runs()
        if n < 0:
            self.count.setText("the lists must be the same length to pair them")
            self.count.setObjectName("Error")
        else:
            self.count.setText(f"{n} run{'s' if n != 1 else ''}")
            self.count.setObjectName("Muted")
        self.count.style().unpolish(self.count)
        self.count.style().polish(self.count)
        self._show_reading()
        self.changed.emit()

    def _show_reading(self):
        """Say how each ion of an ion list is read, so that a formula read another way shows at once."""
        from ..model import clean_ion_name
        from ..molecule import describe

        ions = self.sweep_dict().get("parameters", {}).get("ion.species", [])
        lines = []
        for sp in ions:
            try:
                lines.append(f"{sp} = {describe(clean_ion_name(str(sp)))}")
            except Exception:  # an atom (not a molecule), or a name the run itself will explain
                continue
        self.reading.setText("Molecules: " + ";  ".join(lines) if lines else "")
        self.reading.setVisible(bool(lines))

    # ------------------------------------------------------------------ running
    def set_running(self, on: bool):
        self.run_btn.setEnabled(not on)
        self.stop_btn.setEnabled(on)
        self.bar.setVisible(on)
        for w in (self.sweep, self.open_btn, self.save_btn):
            w.setEnabled(not on)

    def started(self, outdir):
        self.runs = []
        self.params = list(self.sweep_dict().get("parameters", {}))
        self.outdir = outdir
        self.report_btn.setEnabled(False)
        self.folder_btn.setEnabled(True)
        self.table.setRowCount(0)
        self.chart.clear()
        self.set_running(True)
        self.bar.setRange(0, 1000)
        self.bar.setValue(0)

    def run_started(self, i, n, job):
        self._i, self._n = i, n
        self.state.setText(f"Run {i} of {n}: {job.title}")

    def progress(self, done, total, elapsed):
        i, n = getattr(self, "_i", 1), max(getattr(self, "_n", 1), 1)
        frac = ((i - 1) + done / max(total, 1)) / n
        self.bar.setValue(int(1000 * frac))
        self.bar.setFormat(f"run {i} of {n}: {100 * done / max(total, 1):.0f}%")

    def run_done(self, i, n, run):
        self.runs.append(run)
        self._refresh_table()
        self._fill_group_choices()
        self.refresh_chart()

    def run_saved(self, i, n, run):
        """A run's files are written (they are written while the next run simulates)."""
        if self.state.text().startswith("Still writing"):
            self.state.setText("")

    def stage(self, text):
        """After the last run: say what is being written rather than leave a full bar standing."""
        self.state.setText(text)
        self.bar.setRange(0, 0)  # busy
        self.bar.setFormat(text)

    def finished(self, batch, elapsed):
        self.bar.setRange(0, 1000)
        self.set_running(False)
        done, planned = len(batch.runs), getattr(batch, "planned", len(batch.runs))
        if done < planned:
            msg = f"Stopped after {done} of {planned} runs."
        else:
            msg = f"Finished {done} runs in {elapsed:,.0f} s."
        if done:
            msg += f" Summary, workbook and report saved in {batch.outdir}"
            self.report_btn.setEnabled(True)
        self.state.setText(msg)

    def failed(self):
        self.bar.setRange(0, 1000)
        self.set_running(False)
        self.state.setText("The batch stopped with an error; see the Log tab.")

    # ------------------------------------------------------------------ table and chart
    def _used_metrics(self):
        return [m for m in METRICS if m["key"] in ("rp_nm", "drp_nm", "lat_nm", "vac", "back_pct")
                or any(r["metrics"].get(m["key"]) not in (None, 0, 0.0) for r in self.runs)]

    def _refresh_table(self):
        used = self._used_metrics()
        head = ["Run"] + [param_label(p) for p in self.params] + \
            [m["label"] + (f" ({m['unit']})" if m["unit"] else "") for m in used] + ["Time (s)"]
        self.table.setColumnCount(len(head))
        self.table.setHorizontalHeaderLabels(head)
        self.table.setRowCount(len(self.runs))
        for i, r in enumerate(self.runs):
            vals = [r["id"]] + [_fmt(r["params"].get(p)) for p in self.params] + \
                [sci(r["metrics"].get(m["key"]), 4) for m in used] + [f"{r['time_s']:.1f}"]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j > len(self.params):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, j, it)
        self.table.resizeColumnsToContents()

    def _fill_metric_choices(self):
        cur = self.metric_box.currentData()
        self.metric_box.blockSignals(True)
        self.metric_box.clear()
        for m in METRICS:
            self.metric_box.addItem(m["label"], m["key"])
        self.metric_box.addItem("Ion distributions", "profiles")
        i = self.metric_box.findData(cur)
        self.metric_box.setCurrentIndex(max(i, 0))
        self.metric_box.blockSignals(False)

    def _axes(self):
        runs = [dict(r, params=dict(r["params"])) for r in self.runs]
        return chart_axes(runs, self.params)

    def _group_of(self, r, np_, gp) -> tuple:
        """(key, legend name) of the line a run belongs to."""
        if not gp:
            return "", ""
        if gp == "group":
            others = [p for p in self.params if p != np_ and len({str(x["params"].get(p)) for x in self.runs}) > 1]
            key = ", ".join(f"{param_label(p)} {_fmt(r['params'].get(p))}" for p in others)
            return key, key
        v = _fmt(r["params"].get(gp))
        return f"{param_label(gp)} {v}", v

    def _groups(self, np_, gp) -> list:
        out = []
        for r in self.runs:
            g = self._group_of(r, np_, gp)
            if g not in out:
                out.append(g)
        return out

    def _fill_group_choices(self):
        np_, gp = self._axes()
        keys = [k for k, _ in self._groups(np_, gp)] if gp else []
        cur = self.group.currentText()
        self.group.blockSignals(True)
        self.group.clear()
        self.group.addItems(keys)
        if cur in keys:
            self.group.setCurrentText(cur)
        self.group.blockSignals(False)

    def refresh_chart(self, *_):
        if not self.runs:
            self.chart.clear()
            self.group.setVisible(False)
            self.group_label.setVisible(False)
            return
        np_, gp = self._axes()
        key = self.metric_box.currentData()
        t = self.theme
        groups = self._groups(np_, gp)
        if key == "profiles":
            self.group.setVisible(bool(gp))
            self.group_label.setVisible(bool(gp))
            g = self.group.currentText() if gp else ""
            rr = [r for r in self.runs if self._group_of(r, np_, gp)[0] == g] or list(self.runs)
            if np_:
                rr.sort(key=lambda r: r["params"][np_])
            if len(rr) > 10:  # ten evenly spaced runs keep the lines readable
                k = (len(rr) - 1) / 9
                rr = [rr[round(i * k)] for i in range(10)]
            series = []
            for i, r in enumerate(rr):
                if np_:
                    col = t.ord_color(i / (len(rr) - 1)) if len(rr) > 1 else t.ord_color(0.5)
                    name = _fmt(r["params"][np_]) + (" keV" if np_ == "ion.energy_keV" else "")
                else:
                    col, name = t.cat_color(i), r["label"]
                series.append({"name": name, "x": np.asarray(r["profile"]["depth_nm"]),
                               "y": np.asarray(r["profile"]["ions"]), "color": col})
            last = 0.0
            for sr in series:
                nz = np.nonzero(sr["y"] > 0)[0]
                if len(nz):
                    last = max(last, float(sr["x"][nz[-1]]))
            sub = (f"lighter to darker: increasing {param_label(np_).split(' (')[0].lower()}"
                   if np_ and len(rr) > 1 else "")
            self.chart.set_data(series, "Depth (nm)", "(atoms/cm³) / (atoms/cm²)", g or "Ion distributions", sub,
                                x_range=(0, last * 1.05) if last > 0 else None)
            return
        self.group.setVisible(False)
        self.group_label.setVisible(False)
        m = next(m for m in METRICS if m["key"] == key)
        series = []
        if np_:
            for i, (gk, gname) in enumerate(groups[:8]):
                rr = sorted([r for r in self.runs if self._group_of(r, np_, gp)[0] == gk],
                            key=lambda r: r["params"][np_])
                ys = [r["metrics"].get(key) for r in rr]
                series.append({"name": gname or m["label"], "x": np.array([float(r["params"][np_]) for r in rr]),
                               "y": np.array([np.nan if v is None else float(v) for v in ys]),
                               "color": t.cat_color(i), "markers": True})
            xs = [float(r["params"][np_]) for r in self.runs]
            logx = min(xs) > 0 and max(xs) / min(xs) >= 20
            xlab = param_label(np_)
        else:
            ys = [r["metrics"].get(key) for r in self.runs]
            series.append({"name": m["label"], "x": np.arange(1, len(self.runs) + 1, dtype=float),
                           "y": np.array([np.nan if v is None else float(v) for v in ys]), "color": t.cat_color(0),
                           "markers": True})
            logx = False
            xlab = "Run"
        sub = "" if np_ else "by run number (see the table)"
        if gp and len(groups) > 8:
            sub = f"first 8 of {len(groups)} groups shown; all runs are in the table"
        self.chart.set_data(series, xlab, m["unit"] or m["label"], m["label"], sub, logx=logx)

    # ------------------------------------------------------------------ files
    def open_report(self):
        if self.outdir:
            _open_path(self.outdir / "batch_report.html")

    def open_folder(self):
        if self.outdir:
            _open_path(self.outdir)

    def _open_run(self, row, col):
        if self.outdir and 0 <= row < len(self.runs):
            if not self.runs[row].get("saved", True):
                self.state.setText("Still writing this run's files: they are written while the next run simulates.")
                return
            rep = self.runs[row].get("report")
            if rep:
                _open_path(self.outdir / rep)


def _open_path(path):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
