"""Results panel: summary tiles and tables, depth profiles and final ion positions."""

from __future__ import annotations

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QScrollArea, QSplitter, QStyledItemDelegate, QTabWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import kernel as K
from .plots import Chart, SciAxis, sci
from .theme import LIGHT, Theme
from .widgets import CopyTable, TileGrid

UNITS = {"Å": 1.0, "nm": 10.0, "µm": 1.0e4}


def atom_name(res, k) -> str:
    """'Si', or 'Si in SiO2' when the same element is in more than one layer."""
    a = res.atoms[k]
    if sum(1 for b in res.atoms if b["symbol"] == a["symbol"]) > 1:
        return f"{a['symbol']} in {res.job.target[a['layer']].name}"
    return a["symbol"]


def _len(a_A, unit=None):
    if a_A is None or not np.isfinite(a_A):
        return "–"
    nm = a_A / 10.0
    if unit == "Å":
        return f"{a_A:,.4g} Å"
    if abs(nm) >= 1000:
        return f"{nm / 1000:,.4g} µm"
    return f"{nm:,.4g} nm"


class BarDelegate(QStyledItemDelegate):
    """Draws a proportional bar under a percentage (one hue)."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view

    def paint(self, painter, option, index):
        v = index.data(Qt.ItemDataRole.UserRole)
        if v is not None:
            painter.save()
            r = option.rect.adjusted(4, 5, -4, -5)
            frac = max(min(float(v) / 100.0, 1.0), 0.0)
            col = QColor(self.view.theme.cat[0])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            if frac > 0:
                painter.drawRoundedRect(QRectF(r.left(), r.top(), max(r.width() * frac, 2), r.height()), 3, 3)
            painter.restore()
            return
        super().paint(painter, option, index)


class ResultsView(QWidget):
    """Shows a finished run (or a live preview of a running one)."""

    def __init__(self, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.res = None
        self.fluence = None
        self._live = False
        self._unit = "nm"

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)

        # ---- summary
        self.heading = QLabel("No results yet", objectName="Heading")
        self.heading.setWordWrap(True)
        self.subheading = QLabel("Set up a run on the left and press Run (F5).", objectName="Muted")
        self.subheading.setWordWrap(True)
        self.tiles = TileGrid(4)
        self.warnings = QLabel("", objectName="Warn")
        self.warnings.setWordWrap(True)
        self.warnings.hide()
        self.mini = Chart(theme, height=230)
        self.mini.setSizePolicy(self.mini.sizePolicy().horizontalPolicy(), self.mini.sizePolicy().Policy.Fixed)
        self.mini.setFixedHeight(290)
        self.stats = CopyTable(0, 2)
        self.stats.setHorizontalHeaderLabels(["Quantity", "Value"])
        self.stats.verticalHeader().setVisible(False)
        self.stats.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.stats.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.stats.setEditTriggers(CopyTable.EditTrigger.NoEditTriggers)
        self.stats.setAlternatingRowColors(True)
        self.stats.verticalHeader().setDefaultSectionSize(22)
        self.energy = CopyTable(0, 3)
        self.energy.setHorizontalHeaderLabels(["Where the ion's energy went", "% of E₀", ""])
        self.energy.verticalHeader().setVisible(False)
        self.energy.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.energy.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.energy.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.energy.setEditTriggers(CopyTable.EditTrigger.NoEditTriggers)
        self.energy.setItemDelegateForColumn(2, BarDelegate(self, self.energy))
        self.energy.verticalHeader().setDefaultSectionSize(22)
        self.energy.setShowGrid(False)

        sw = QWidget()
        sl = QVBoxLayout(sw)
        sl.setContentsMargins(12, 10, 12, 12)
        sl.setSpacing(8)
        sl.addWidget(self.heading)
        sl.addWidget(self.subheading)
        sl.addWidget(self.tiles)
        sl.addWidget(self.warnings)
        sl.addWidget(self.mini)
        self.tables = QSplitter(Qt.Orientation.Horizontal)
        self.tables.addWidget(self.stats)
        self.tables.addWidget(self.energy)
        self.tables.setSizes([500, 500])
        self.tables.setMinimumHeight(330)
        sl.addWidget(self.tables, 1)
        self.empty_tips = QLabel(
            "<p><b>Getting started</b></p><ul>"
            "<li>Choose the ion and its energy, then the target layers (the Material button has common "
            "materials and densities).</li>"
            "<li><i>Quick</i> mode gives the ion distribution and a Kinchin-Pease damage estimate in seconds; "
            "<i>Full damage cascades</i> follows every recoil, as SRIM's detailed calculation does.</li>"
            "<li>Press <b>Run</b> (F5). Results appear here as the ions finish, and are saved with an HTML report.</li>"
            "<li>The <b>Batch</b> tab runs a series, for example several energies or ions; "
            "<b>Stopping powers</b> plots dE/dx like SRIM's SR Module.</li>"
            "<li>File › Open reads STRATA job files and SRIM TRIM.IN files.</li></ul>")
        self.empty_tips.setWordWrap(True)
        self.empty_tips.setObjectName("Muted")
        sl.addWidget(self.empty_tips)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(sw)
        self.tabs.addTab(scroll, "Summary")

        # ---- profiles
        self.view = QComboBox()
        self.view.currentIndexChanged.connect(self.refresh_profiles)
        self.logy = QCheckBox("Log scale")
        self.logy.toggled.connect(self.refresh_profiles)
        self.errors = QCheckBox("Statistical error")
        self.errors.setToolTip("Shade ±1 standard error of the Monte Carlo estimate")
        self.errors.toggled.connect(self.refresh_profiles)
        self.unit = QComboBox()
        self.unit.addItems(list(UNITS))
        self.unit.setCurrentText("nm")
        self.unit.currentTextChanged.connect(self._unit_changed)
        self.chart = Chart(theme, height=320)
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(12, 10, 12, 12)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show"))
        row.addWidget(self.view, 1)
        row.addSpacing(12)
        row.addWidget(self.logy)
        row.addWidget(self.errors)
        row.addSpacing(12)
        row.addWidget(QLabel("Depth in"))
        row.addWidget(self.unit)
        pl.addLayout(row)
        pl.addWidget(self.chart, 1)
        hint = QLabel("Drag to pan, scroll to zoom, right-click for more; the ⋯ menu copies or saves the data.",
                      objectName="Muted")
        pl.addWidget(hint)
        self.tabs.addTab(pw, "Depth profiles")

        # ---- positions
        self.pos_view = QComboBox()
        self.pos_view.addItems(["Side view (depth and lateral position)", "View from the beam (lateral positions)"])
        self.pos_view.currentIndexChanged.connect(self.refresh_positions)
        self.pos_note = QLabel("", objectName="Muted")
        self.pos_plot = pg.PlotWidget(axisItems={"left": SciAxis("left"), "bottom": SciAxis("bottom")})
        self.pos_plot.getPlotItem().hideButtons()
        self.pos_scatter = pg.ScatterPlotItem(size=3, pen=None)
        self.pos_plot.addItem(self.pos_scatter)
        self.pos_readout = QLabel("", objectName="Muted")
        self.pos_plot.scene().sigMouseMoved.connect(self._pos_moved)
        qw = QWidget()
        ql = QVBoxLayout(qw)
        ql.setContentsMargins(12, 10, 12, 12)
        r2 = QHBoxLayout()
        r2.addWidget(self.pos_view, 1)
        r2.addWidget(self.pos_note)
        ql.addLayout(r2)
        ql.addWidget(self.pos_plot, 1)
        ql.addWidget(self.pos_readout)
        self.tabs.addTab(qw, "Ion positions")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.tabs)
        self.set_theme(theme)
        self._set_views(None)
        self._show_empty(True)

    # ------------------------------------------------------------------ theme
    def set_theme(self, theme: Theme):
        self.theme = theme
        self.chart.set_theme(theme)
        self.mini.set_theme(theme)
        self.pos_plot.setBackground(theme.surface)
        pi = self.pos_plot.getPlotItem()
        font = QFont(self.font())
        font.setPointSizeF(max(font.pointSizeF() - 0.5, 7.5))
        for name in ("left", "bottom"):
            ax = pi.getAxis(name)
            ax.setPen(pg.mkPen(theme.axis))
            ax.setTextPen(pg.mkPen(theme.text2))
            ax.setStyle(tickFont=font, tickLength=-4)
            ax.enableAutoSIPrefix(False)
        pi.showGrid(x=True, y=True, alpha=0.4)
        self.energy.viewport().update()
        if self.res is not None:
            self.refresh_positions()

    # ------------------------------------------------------------------ public
    def _show_empty(self, empty: bool):
        for w in (self.mini, self.tables):
            w.setVisible(not empty)
        self.empty_tips.setVisible(empty)

    def clear(self):
        self.res = None
        self._show_empty(True)
        self.heading.setText("No results yet")
        self.subheading.setText("Set up a run on the left and press Run (F5).")
        self.tiles.set_tiles([])
        self.chart.clear()
        self.mini.clear()
        self.stats.setRowCount(0)
        self.energy.setRowCount(0)
        self.pos_scatter.clear()

    def show_live(self, res, done, total, elapsed):
        """Update from a snapshot of a run in progress."""
        first = not self._live
        self._live = True
        self.res = res
        self._show_empty(False)
        self.tables.setVisible(False)
        self._set_views(res, keep=not first)
        rs = res.range_stats
        rp = rs["projected"]
        rate = done / elapsed if elapsed > 0 else 0
        eta = (total - done) / rate if rate > 0 else None
        self.heading.setText(res.job.title)
        self.subheading.setText(f"Running: {done:,} of {total:,} ions ({100 * done / max(total, 1):.0f}%)"
                                + (f", about {_dur(eta)} left" if eta is not None else ""))
        tiles = [
            {"label": "Projected range", "value": _len(rp["mean"]), "note": f"± {_len(rp['sem'])} so far"},
            {"label": "Range straggling", "value": _len(rp["std"]), "note": ""},
            {"label": "Lateral range", "value": _len(rs["lateral_projected_range"]), "note": ""},
            {"label": "Vacancies per ion", "value": f"{res.damage()['vacancies_per_ion']:,.4g}", "note": ""},
        ]
        tiles.append({"label": "Backscattered", "value": f"{res.fractions['backscattered']:.2%}", "note": ""})
        tiles.append({"label": "Speed", "value": f"{rate:,.0f} ions/s", "note": f"{res.threads} threads"})
        self.tiles.set_tiles(tiles)
        self.warnings.hide()
        self.refresh_profiles(keep_view=not first)
        self._refresh_mini(keep_view=False)

    def show_results(self, res, fluence=None, saved_to=None):
        from ..report import run_report_data, run_subtitle

        self._live = False
        self.res = res
        self.fluence = fluence
        self._show_empty(False)
        self._set_views(res, keep=True)
        data = run_report_data(res, fluence)
        self.heading.setText(res.job.title)
        sub = run_subtitle(res)
        if res.n_ions < res.job.simulation.ions:
            sub += f" · stopped early: {res.n_ions:,} of {res.job.simulation.ions:,} ions"
        if saved_to:
            sub += "\n" + (saved_to if str(saved_to).startswith("Saved") else f"Saved in {saved_to}")
        self.subheading.setText(sub)
        self.tiles.set_tiles(data["tiles"])
        if data["warnings"]:
            self.warnings.setText("\n".join(f"⚠  {w}" for w in data["warnings"]))
            self.warnings.show()
        else:
            self.warnings.hide()
        self._fill_stats(res)
        self._fill_energy(data["partition"])
        self.refresh_profiles()
        self._refresh_mini()
        self.refresh_positions()

    def set_fluence(self, fluence):
        self.fluence = fluence
        if self.res is not None and not self._live:
            self._set_views(self.res, keep=True)
            self.refresh_profiles(keep_view=True)

    # ------------------------------------------------------------------ profiles
    def _set_views(self, res, keep=True):
        views = [("ions", "Ion distribution")]
        if res is not None:
            mode = res.job.simulation.mode
            if mode != "ions-only":
                views.append(("vac", "Vacancies"))
            if mode in ("full", "monolayer"):
                views.append(("repl", "Replacement collisions"))
                views.append(("recoils", "Recoils at rest (interstitials)"))
            if self.fluence and mode != "ions-only":
                views.append(("dpa", "Displacements per atom (dpa)"))
            views.append(("energy", "Energy loss (ionisation and phonons)"))
        cur = self.view.currentData()
        keys = [self.view.itemData(i) for i in range(self.view.count())]
        if keys != [k for k, _ in views]:
            self.view.blockSignals(True)
            self.view.clear()
            for k, label in views:
                self.view.addItem(label, k)
            i = self.view.findData(cur) if keep else 0
            self.view.setCurrentIndex(max(i, 0))
            self.view.blockSignals(False)

    def _unit_changed(self, u):
        self._unit = u
        self.refresh_profiles()
        self._refresh_mini()
        self.refresh_positions()

    def _layer_lines(self, res, f):
        lines = []
        x = 0.0
        names = [L.name for L in res.job.target]
        for i, L in enumerate(res.job.target[:-1]):
            x += L.thickness_A
            lines.append((x / f, f"{names[i]} | {names[i + 1]}"))
        return lines

    def _x_extent(self, res):
        """Depth range worth showing: where the ions and damage are (the target may be much thicker)."""
        t = res.data.tally
        rows = [K.T_ION_STOP, K.T_VAC_ION, K.T_VAC_REC, K.T_IONIZ_ION]
        nz = np.zeros(t.shape[1], bool)
        for r in rows:
            nz |= t[r] > 0
        total = res.job.total_thickness_A
        if res.fractions["transmitted"] > 0.001 or not nz.any():
            return total
        last = (np.nonzero(nz)[0][-1] + 1) * res.bin_width_A
        return min(total, max(last * 1.08, 0.05 * total))

    def series_for(self, res, view):
        f = UNITS[self._unit]
        u = self._unit
        depth = res.depth_A / f
        cat = self.theme.cat_color
        show_err = self.errors.isChecked() and not self._live
        out = []

        def add(name, prof, scale=1.0, color=None):
            out.append({"name": name, "x": depth, "y": prof.values * scale,
                        "err": prof.error * scale if show_err else None, "color": color or cat(len(out))})

        mode = res.job.simulation.mode
        fl = self.fluence
        if view == "ions":
            p = res.profile("ions")
            if fl:
                add("Implanted ions", p, fl)
                return out, "Concentration (atoms/cm³)", "Implanted ion concentration", f"at a fluence of {sci(fl)} ions/cm²"
            add("Ions", p)
            return out, "(atoms/cm³) / (atoms/cm²)", "Ion distribution", "multiply by the fluence for atoms/cm³"
        if view == "vac":
            if mode == "quick":
                a, b = res.profile("vacancies_by_ions"), res.profile("vacancies_by_recoils")
                add("By the ion", a, f)
                add("By recoils", b, f)
                out.append({"name": "Total", "x": depth, "y": (a.values + b.values) * f,
                            "err": np.sqrt(a.error ** 2 + b.error ** 2) * f if show_err else None, "color": cat(2)})
                sub = "Kinchin-Pease estimate (SRIM's quick calculation)"
            else:
                tot = None
                for k in range(len(res.atoms)):
                    lab = res.atom_label(k)
                    p = res.profile(f"vacancies_{lab}")
                    add(f"{atom_name(res, k)} vacancies", p, f)
                    tot = p.values if tot is None else tot + p.values
                if len(res.atoms) > 1:
                    out.append({"name": "All vacancies", "x": depth, "y": tot * f, "err": None, "color": cat(len(out))})
                sub = "from the full collision cascades"
            return out, f"Vacancies / ({u} · ion)", "Vacancies", sub
        if view == "repl":
            for k in range(len(res.atoms)):
                lab = res.atom_label(k)
                add(f"{atom_name(res, k)} replacements", res.profile(f"replacements_{lab}"), f)
            return out, f"Replacements / ({u} · ion)", "Replacement collisions", "a moving atom takes the place of a like atom"
        if view == "recoils":
            for k in range(len(res.atoms)):
                lab = res.atom_label(k)
                add(f"{atom_name(res, k)} at rest", res.profile(f"recoils_at_rest_{lab}"))
            return out, "(atoms/cm³) / (atoms/cm²)", "Recoils at rest", "displaced target atoms where they stop (interstitials)"
        if view == "dpa":
            from ..output.tables import dpa_profile

            out.append({"name": "dpa", "x": depth, "y": dpa_profile(res, fl), "err": None, "color": cat(0)})
            return out, "Displacements per atom", "Displacements per atom", f"at a fluence of {sci(fl)} ions/cm²"
        if view == "energy":
            add("Ionisation by the ion", res.profile("ionization_by_ions"), f)
            add("Ionisation by recoils", res.profile("ionization_by_recoils"), f)
            add("Phonons from the ion", res.profile("phonons_by_ions"), f)
            add("Phonons from recoils", res.profile("phonons_by_recoils"), f)
            return out, f"Energy loss, eV / ({u} · ion)", "Energy loss", "electronic (ionisation) and nuclear (phonons)"
        return out, "", "", ""

    def refresh_profiles(self, *_, keep_view=False):
        res = self.res
        if res is None:
            return
        view = self.view.currentData() or "ions"
        series, ylab, title, sub = self.series_for(res, view)
        f = UNITS[self._unit]
        self.chart.set_data(series, f"Depth ({self._unit})", ylab, title, sub, logy=self.logy.isChecked(),
                            vlines=self._layer_lines(res, f), x_range=(0, self._x_extent(res) / f),
                            keep_view=keep_view)

    def _refresh_mini(self, keep_view=False):
        res = self.res
        if res is None:
            return
        series, ylab, title, sub = self.series_for(res, "ions")
        f = UNITS[self._unit]
        for s in series:
            s["err"] = None
        self.mini.set_data(series, f"Depth ({self._unit})", ylab, title, sub, vlines=self._layer_lines(res, f),
                           x_range=(0, self._x_extent(res) / f), keep_view=keep_view)

    # ------------------------------------------------------------------ positions
    def refresh_positions(self, *_):
        res = self.res
        pi = self.pos_plot.getPlotItem()
        for it in list(pi.items):
            if isinstance(it, pg.InfiniteLine):
                pi.removeItem(it)
        if res is None or self._live:
            return
        f = UNITS[self._unit]
        xyz = res.final_xyz[res.stopped_mask]
        n = len(xyz)
        cap = 20000
        if n > cap:
            idx = np.random.default_rng(0).choice(n, cap, replace=False)
            xyz = xyz[idx]
            self.pos_note.setText(f"{cap:,} of {n:,} stopped ions shown")
        else:
            self.pos_note.setText(f"{n:,} stopped ions")
        col = QColor(self.theme.cat[0])
        col.setAlpha(110 if n > 3000 else 170)
        u = self._unit
        side = self.pos_view.currentIndex() == 0
        if side:
            x, y = xyz[:, 0] / f, xyz[:, 1] / f
            pi.setLabel("bottom", f"Depth ({u})", color=self.theme.text2)
            pi.setLabel("left", f"Lateral position y ({u})", color=self.theme.text2)
            for xl, label in self._layer_lines(res, f):
                ln = pg.InfiniteLine(pos=xl, angle=90, pen=pg.mkPen(self.theme.axis, style=Qt.PenStyle.DashLine))
                pg.InfLineLabel(ln, text=label, position=0.97, anchors=[(0.5, 0), (0.5, 0)], color=self.theme.text2)
                pi.addItem(ln, ignoreBounds=True)
            pi.setAspectLocked(False)
        else:
            x, y = xyz[:, 1] / f, xyz[:, 2] / f
            pi.setLabel("bottom", f"Lateral position y ({u})", color=self.theme.text2)
            pi.setLabel("left", f"Lateral position z ({u})", color=self.theme.text2)
            pi.setAspectLocked(True)
        self.pos_scatter.setData(x, y, brush=pg.mkBrush(col), size=3 if n > 3000 else 4, pen=None)
        pi.enableAutoRange()

    def _pos_moved(self, pos):
        pi = self.pos_plot.getPlotItem()
        if not pi.sceneBoundingRect().contains(pos) or self.res is None:
            self.pos_readout.setText("")
            return
        p = pi.vb.mapSceneToView(pos)
        u = self._unit
        if self.pos_view.currentIndex() == 0:
            self.pos_readout.setText(f"Depth {sci(p.x(), 4)} {u}, lateral {sci(p.y(), 4)} {u}")
        else:
            self.pos_readout.setText(f"y {sci(p.x(), 4)} {u}, z {sci(p.y(), 4)} {u}")

    # ------------------------------------------------------------------ tables
    def _fill_stats(self, res):
        s = res.summary()
        rs = res.range_stats
        dmg = s["damage"]
        rows = [
            ("Ions", f"{res.n_ions:,}"),
            ("Projected range", _len(s["projected_range_A"]) + f"  (± {_len(s['projected_range_sem_A'])})"),
            ("Range straggling", _len(s["straggling_A"])),
            ("Skewness", f"{s['skewness']:.3f}"),
            ("Kurtosis", f"{s['kurtosis']:.3f}"),
            ("Lateral projected range", _len(s["lateral_projected_range_A"])),
            ("Lateral straggling", _len(s["lateral_straggling_A"])),
            ("Radial range", _len(s["radial_range_A"])),
            ("Radial straggling", _len(s["radial_straggling_A"])),
            ("Stopped in the target", f"{s['fractions']['stopped']:.3%}"),
            ("Backscattered", f"{s['fractions']['backscattered']:.3%}"),
            ("Transmitted", f"{s['fractions']['transmitted']:.3%}"),
        ]
        if res.job.simulation.mode != "ions-only":
            rows.append(("Vacancies per ion", f"{dmg['vacancies_per_ion']:,.5g}"))
            rows.append(("  made by the ion", f"{dmg['vacancies_by_ion']:,.5g}"))
            rows.append(("  made by recoils", f"{dmg['vacancies_by_recoils']:,.5g}"))
        if "replacements_per_ion" in dmg:
            rows.append(("Replacement collisions per ion", f"{dmg['replacements_per_ion']:,.5g}"))
            for k, (lab, d) in enumerate(dmg["per_atom"].items()):
                rows.append((f"  {atom_name(res, k)}: vacancies / replacements",
                             f"{d['vacancies']:,.4g} / {d['replacements']:,.4g}"))
        if res.job.simulation.mode in ("full", "monolayer"):
            sp = s["sputtering"]
            rows.append(("Sputtering yield (atoms/ion)", f"{sp['total_yield']:.4g}"))
            for k, (lab, d) in enumerate(sp["per_atom"].items()):
                if d["yield"] > 0:
                    rows.append((f"  {atom_name(res, k)}", f"{d['yield']:.4g} (mean energy {d['mean_energy_eV']:.3g} eV)"))
        rows.append(("Run time", f"{res.elapsed_s:,.1f} s on {res.threads} threads"))
        rows.append(("Speed", f"{res.n_ions / max(res.elapsed_s, 1e-9):,.0f} ions/s"))
        self.stats.setRowCount(len(rows))
        for i, (a, b) in enumerate(rows):
            self.stats.setItem(i, 0, QTableWidgetItem(a))
            it = QTableWidgetItem(b)
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.stats.setItem(i, 1, it)
        _ = rs

    def _fill_energy(self, partition):
        self.energy.setRowCount(len(partition))
        for i, p in enumerate(partition):
            self.energy.setItem(i, 0, QTableWidgetItem(p["name"]))
            it = QTableWidgetItem(f"{p['value']:.2f}")
            it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.energy.setItem(i, 1, it)
            bar = QTableWidgetItem("")
            bar.setData(Qt.ItemDataRole.UserRole, float(p["value"]))
            self.energy.setItem(i, 2, bar)


def _dur(s):
    if s is None:
        return "–"
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {(s % 3600) // 60:02d} min"
