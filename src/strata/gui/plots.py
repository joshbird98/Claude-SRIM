"""Charts for the desktop app (pyqtgraph), following the same rules as the HTML reports.

2 px lines, recessive grid and axes, a legend above the plot for two or more series
(none for one: the title names it), a crosshair with a tooltip on hover, and a table
view of exactly the values plotted. Right-click a chart for zoom and export options.
"""

from __future__ import annotations

import csv
import math

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QFont, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QMenu, QSizePolicy, QStackedWidget, QTableView, QToolButton, QVBoxLayout,
    QWidget,
)

from .theme import LIGHT, Theme

pg.setConfigOptions(antialias=True)

_SUP = str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹")


def sci(v, digits=3) -> str:
    """2.31e20 -> '2.31×10²⁰'; ordinary numbers stay plain."""
    if v is None:
        return "–"
    try:
        v = float(v)
    except (TypeError, ValueError):
        return str(v)
    if not math.isfinite(v):
        return "–"
    if v == 0:
        return "0"
    a = abs(v)
    if 1e-3 <= a < 1e5:
        s = f"{v:.{digits}g}"
        if "e" in s:
            s = f"{v:.{digits}f}".rstrip("0").rstrip(".")
        return s
    e = int(math.floor(math.log10(a)))
    m = v / 10 ** e
    if round(abs(m), digits - 1) >= 10:
        m /= 10
        e += 1
    ms = f"{m:.{max(digits - 1, 0)}f}".rstrip("0").rstrip(".")
    return f"{ms}×10{str(e).translate(_SUP)}"


class SciAxis(pg.AxisItem):
    """Axis whose tick labels read 2×10²⁰ rather than 2e+20."""

    def logTickStrings(self, values, scale, spacing):  # noqa: N802
        out = []
        for v in values:
            x = 10 ** v * scale
            frac = v - math.floor(v)
            mant = round(10 ** frac)
            if abs(frac) > 1e-6 and mant not in (2, 5):
                out.append("")  # label only 1, 2 and 5 of each decade
            elif 1e-3 <= x < 1e5:
                out.append(f"{x:.4g}")
            else:
                out.append(sci(x, 2))
        return out

    def tickStrings(self, values, scale, spacing):  # noqa: N802
        if self.logMode:
            return self.logTickStrings(values, scale, spacing)
        vals = [v * scale for v in values]
        big = max((abs(v) for v in vals), default=0)
        if big >= 1e5 or (0 < big < 1e-3):
            return [sci(v, 3) for v in vals]
        return super().tickStrings(values, scale, spacing)


class ArrayModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.headers = []
        self.cols = []

    def set(self, headers, cols):
        self.beginResetModel()
        self.headers = list(headers)
        self.cols = [np.asarray(c) for c in cols]
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if not self.cols else max(len(c) for c in self.cols)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return len(self.cols)

    def text(self, r, c):
        col = self.cols[c]
        if r >= len(col):
            return ""
        v = col[r]
        if isinstance(v, (float, np.floating)):
            return "" if not np.isfinite(v) else f"{v:.6g}"
        return str(v)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole:
            return self.text(index.row(), index.column())
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal and section < len(self.headers):
            return self.headers[section]
        return None

    def tsv(self, rows=None, cols=None) -> str:
        rows = range(self.rowCount()) if rows is None else rows
        cols = range(self.columnCount()) if cols is None else cols
        out = ["\t".join(self.headers[c] for c in cols)]
        out += ["\t".join(self.text(r, c) for c in cols) for r in rows]
        return "\n".join(out)


class ArrayTable(QTableView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.model_ = ArrayModel()
        self.setModel(self.model_)
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(False)
        self.verticalHeader().setDefaultSectionSize(22)

    def keyPressEvent(self, e):  # noqa: N802
        if e.matches(QKeySequence.StandardKey.Copy):
            idx = self.selectedIndexes()
            if idx:
                rows = sorted({i.row() for i in idx})
                cols = sorted({i.column() for i in idx})
                QGuiApplication.clipboard().setText(self.model_.tsv(rows, cols))
            return
        super().keyPressEvent(e)


class Chart(QWidget):
    """A line chart with a title, legend, hover tooltip and a table view."""

    hovered = Signal(float)

    def __init__(self, theme: Theme = LIGHT, height=None, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.series = []
        self.x_label = ""
        self.y_label = ""
        self.logx = False
        self.logy = False
        self.vlines = []
        self._items = []
        self._x_range = None
        self._y_floor = None

        self.title = QLabel("", objectName="ChartTitle")
        self.sub = QLabel("", objectName="ChartSub")
        self.sub.setWordWrap(True)
        self.legend = QLabel("")
        self.legend.setTextFormat(Qt.TextFormat.RichText)
        self.legend.setWordWrap(True)
        self.menu_button = QToolButton()
        self.menu_button.setText("⋯")
        self.menu_button.setToolTip("Copy or save the data or the image")
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setAutoRaise(True)
        m = QMenu(self)
        self.act_table = QAction("Show as table", self, checkable=True)
        self.act_table.toggled.connect(self.show_table)
        m.addAction(self.act_table)
        m.addSeparator()
        m.addAction("Copy data", self.copy_data)
        m.addAction("Save data as CSV…", self.save_csv)
        m.addSeparator()
        m.addAction("Copy image", self.copy_image)
        m.addAction("Save image…", self.save_image)
        m.addSeparator()
        m.addAction("Reset zoom", self.reset_zoom)
        self.menu_button.setMenu(m)

        self.pw = pg.PlotWidget(axisItems={"left": SciAxis("left"), "bottom": SciAxis("bottom")})
        self.pw.setMinimumHeight(height or 220)
        self.pi = self.pw.getPlotItem()
        self.pi.hideButtons()
        self.pi.vb.setDefaultPadding(0.02)
        self.table = ArrayTable()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.pw)
        self.stack.addWidget(self.table)

        self.cross = pg.InfiniteLine(angle=90, movable=False)
        self.cross.setZValue(20)
        self.hover_dots = pg.ScatterPlotItem(size=9)
        self.hover_dots.setZValue(30)
        self.tip = QLabel(self.pw)
        self.tip.setTextFormat(Qt.TextFormat.RichText)
        self.tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tip.hide()
        self.pw.scene().sigMouseMoved.connect(self._mouse_moved)
        self.pw.viewport().installEventFilter(self)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        tt = QVBoxLayout()
        tt.setSpacing(0)
        tt.addWidget(self.title)
        tt.addWidget(self.sub)
        head.addLayout(tt, 1)
        head.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addLayout(head)
        lay.addWidget(self.legend)
        lay.addWidget(self.stack, 1)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.set_theme(theme)

    # ------------------------------------------------------------------ styling
    def set_theme(self, theme: Theme):
        self.theme = theme
        t = theme
        self.pw.setBackground(t.surface)
        font = QFont(self.font())
        font.setPointSizeF(max(font.pointSizeF() - 0.5, 7.5))
        for name in ("left", "bottom"):
            ax = self.pi.getAxis(name)
            ax.setPen(pg.mkPen(t.axis))
            ax.setTextPen(pg.mkPen(t.text2))
            ax.setStyle(tickFont=font, tickLength=-4, tickTextOffset=4)
            ax.enableAutoSIPrefix(False)
        self.pi.showGrid(x=False, y=True, alpha=0.4)
        self.cross.setPen(pg.mkPen(t.axis, width=1))
        self.tip.setStyleSheet(
            f"background:{t.surface}; color:{t.text}; border:1px solid {t.border}; border-radius:6px; padding:6px 8px;")
        if self.series:
            self._redraw()

    # ------------------------------------------------------------------ data
    def set_data(self, series, x_label="", y_label="", title="", subtitle="", logx=False, logy=False,
                 vlines=(), x_range=None, keep_view=False):
        """series: list of dicts: name, x, y, color, optional err (one standard error) and markers."""
        self.series = [dict(s) for s in series]
        self.x_label, self.y_label = x_label, y_label
        self.logx, self.logy = logx, logy
        self.vlines = list(vlines)
        self._x_range = x_range
        self.title.setText(title)
        self.title.setVisible(bool(title))
        self.sub.setText(subtitle)
        self.sub.setVisible(bool(subtitle))
        self._redraw(keep_view=keep_view)
        self._table_stale = True
        if self.stack.currentIndex() == 1:  # the numbers are on show; otherwise they are filled when asked for
            self._fill_table()

    def clear(self):
        self.series = []
        self.pi.clear()
        self._items = []
        self.legend.setText("")
        self.table.model_.set([], [])

    def _signature(self):
        return (tuple((s["name"], s["color"], s.get("err") is not None and bool(np.any(s.get("err"))),
                       bool(s.get("markers")), len(s["x"])) for s in self.series),
                self.logx, self.logy, tuple(self.vlines), self.x_label, self.y_label, id(self.theme))

    @staticmethod
    def _xy(s, logx, logy):
        x = np.asarray(s["x"], float)
        y = np.asarray(s["y"], float).copy()
        if logy:
            y[y <= 0] = np.nan
        if logx:
            x = np.where(x > 0, x, np.nan)
        return x, y

    def _redraw(self, keep_view=False):
        if keep_view and self._items and getattr(self, "_sig", None) == self._signature():
            # the same curves with new numbers (a live update): change their data instead of rebuilding the plot
            vr = self.pi.vb.viewRange()
            for s, (item, band) in zip(self.series, self._items):
                x, y = self._xy(s, self.logx, self.logy)
                item.setData(x, y)
                if band is not None:
                    e = np.asarray(s["err"], float)
                    lo, hi = y - e, y + e
                    if self.logy:
                        lo = np.where(lo > 0, lo, y * 0.05)
                    band[0].setData(x, lo)
                    band[1].setData(x, hi)
            self.pi.vb.setRange(xRange=vr[0], yRange=vr[1], padding=0)
            return
        t = self.theme
        vr = self.pi.vb.viewRange() if keep_view else None
        self.pi.clear()
        self._items = []
        self.pi.setLogMode(x=self.logx, y=self.logy)
        self.pi.setLabel("bottom", self.x_label, color=t.text2)
        self.pi.setLabel("left", self.y_label, color=t.text2)
        ymax = 0.0
        for s in self.series:
            x, y = self._xy(s, self.logx, self.logy)
            pen = pg.mkPen(s["color"], width=2)
            err = s.get("err")
            band = None
            if err is not None and np.any(err):
                e = np.asarray(err, float)
                lo, hi = y - e, y + e
                if self.logy:
                    lo = np.where(lo > 0, lo, y * 0.05)
                c1 = pg.PlotDataItem(x, lo, pen=None, connect="finite")
                c2 = pg.PlotDataItem(x, hi, pen=None, connect="finite")
                col = pg.mkColor(s["color"])
                col.setAlpha(45)
                fill = pg.FillBetweenItem(c1, c2, brush=pg.mkBrush(col))
                for it in (c1, c2, fill):
                    self.pi.addItem(it)
                band = (c1, c2)
            kw = {}
            if s.get("markers"):
                kw = dict(symbol="o", symbolSize=8, symbolBrush=s["color"], symbolPen=pg.mkPen(t.surface, width=2))
            item = self.pi.plot(x, y, pen=pen, connect="finite", name=s["name"], **kw)
            self._items.append((item, band))
            if np.any(np.isfinite(y)):
                ymax = max(ymax, float(np.nanmax(y)))
        for x, label in self.vlines:
            ln = pg.InfiniteLine(pos=math.log10(x) if self.logx and x > 0 else x, angle=90, movable=False,
                                 pen=pg.mkPen(t.axis, width=1, style=Qt.PenStyle.DashLine))
            if label:
                pg.InfLineLabel(ln, text=label, position=0.97, anchors=[(0.5, 0), (0.5, 0)], color=t.text2)
            self.pi.addItem(ln, ignoreBounds=True)
        self.pi.addItem(self.cross, ignoreBounds=True)
        self.pi.addItem(self.hover_dots, ignoreBounds=True)
        self.cross.hide()
        self.hover_dots.clear()
        if len(self.series) >= 2:
            parts = [f'<span style="color:{s["color"]}">■</span>&nbsp;<span style="color:{t.text2}">{s["name"]}</span>'
                     for s in self.series]
            self.legend.setText("&nbsp;&nbsp;&nbsp;".join(parts))
            self.legend.show()
        else:
            self.legend.hide()
        if vr is not None:
            self.pi.vb.setRange(xRange=vr[0], yRange=vr[1], padding=0)
        else:
            self.reset_zoom()
        self._sig = self._signature()

    def reset_zoom(self):
        self.pi.vb.enableAutoRange()
        if self._x_range is not None:
            a, b = self._x_range
            if self.logx:
                a, b = math.log10(max(a, 1e-30)), math.log10(max(b, 1e-30))
            self.pi.vb.setXRange(a, b, padding=0.01)
            if not self.logy:
                # fit y to what is visible, from zero
                top = 0.0
                for s in self.series:
                    x = np.asarray(s["x"], float)
                    y = np.asarray(s["y"], float)
                    m = (x >= self._x_range[0]) & (x <= self._x_range[1]) & np.isfinite(y)
                    if m.any():
                        top = max(top, float(np.max(y[m] + (np.asarray(s["err"])[m] if s.get("err") is not None else 0))))
                if top > 0:
                    self.pi.vb.setYRange(0, top, padding=0.05)

    def _fill_table(self):
        self._table_stale = False
        if not self.series:
            self.table.model_.set([], [])
            return
        x0 = np.asarray(self.series[0]["x"])
        shared = all(len(s["x"]) == len(x0) and np.allclose(np.asarray(s["x"], float), x0.astype(float))
                     for s in self.series)
        headers, cols = [], []
        if shared:
            headers.append(self.x_label)
            cols.append(x0)
            for s in self.series:
                h = s["name"] or self.y_label
                if s["name"] and self.y_label:
                    h += f" [{self.y_label}]"
                headers.append(h)
                cols.append(np.asarray(s["y"]))
                if s.get("err") is not None:
                    headers.append("± (1 s.e.)")
                    cols.append(np.asarray(s["err"]))
        else:
            for s in self.series:
                headers += [f"{s['name']}: {self.x_label}", f"{s['name']}: {self.y_label or 'value'}"]
                cols += [np.asarray(s["x"]), np.asarray(s["y"])]
        self.table.model_.set(headers, cols)
        self.table.resizeColumnsToContents()

    # ------------------------------------------------------------------ hover
    def eventFilter(self, obj, ev):  # noqa: N802
        if ev.type() == QEvent.Type.Leave:
            self.tip.hide()
            self.cross.hide()
            self.hover_dots.clear()
        return False

    def _mouse_moved(self, pos):
        if not self.series or not self.pi.sceneBoundingRect().contains(pos):
            self.tip.hide()
            self.cross.hide()
            self.hover_dots.clear()
            return
        vb = self.pi.vb
        mp = vb.mapSceneToView(pos)
        xv = 10 ** mp.x() if self.logx else mp.x()
        # nearest x among all series
        best = None
        for s in self.series:
            x = np.asarray(s["x"], float)
            if not len(x):
                continue
            d = np.abs((np.log10(np.where(x > 0, x, np.nan)) - mp.x()) if self.logx else (x - xv))
            if np.all(np.isnan(d)):
                continue
            i = int(np.nanargmin(d))
            if best is None or d[i] < best[0]:
                best = (d[i], x[i])
        if best is None:
            return
        xn = best[1]
        rows, spots = [], []
        t = self.theme
        for s in self.series:
            x = np.asarray(s["x"], float)
            hit = np.nonzero(np.isclose(x, xn, rtol=1e-9, atol=0))[0]
            if not len(hit):
                continue
            i = int(hit[0])
            y = float(np.asarray(s["y"], float)[i])
            val = sci(y)
            if s.get("err") is not None:
                e = float(np.asarray(s["err"])[i])
                if e > 0:
                    val += f" ± {sci(e, 2)}"
            name = s["name"] or self.y_label
            rows.append(f'<tr><td style="color:{s["color"]}">■</td><td style="color:{t.text2}; padding-right:8px">{name}</td>'
                        f'<td align="right"><b>{val}</b></td></tr>')
            if np.isfinite(y) and (y > 0 or not self.logy):
                spots.append({"pos": (math.log10(xn) if self.logx else xn, math.log10(y) if self.logy else y),
                              "brush": pg.mkBrush(s["color"]), "pen": pg.mkPen(t.surface, width=2)})
        xs = sci(xn, 4)
        head = f'<div style="color:{t.text2}">{self.x_label.split(" (")[0]} {xs}{self._x_unit()}</div>'
        self.tip.setText(head + "<table cellspacing=0 cellpadding=1>" + "".join(rows) + "</table>")
        self.tip.adjustSize()
        self.cross.setPos(math.log10(xn) if self.logx else xn)
        self.cross.show()
        self.hover_dots.setData(spots)
        p = self.pw.mapFromScene(pos)
        w, h = self.tip.width(), self.tip.height()
        x = p.x() + 14 if p.x() + 14 + w < self.pw.width() else p.x() - 14 - w
        y = min(max(p.y() - h // 2, 2), self.pw.height() - h - 2)
        self.tip.move(QPoint(int(x), int(y)))
        self.tip.show()
        self.tip.raise_()
        self.hovered.emit(xn)

    def _x_unit(self):
        if "(" in self.x_label and self.x_label.endswith(")"):
            return " " + self.x_label.rsplit("(", 1)[1][:-1]
        return ""

    # ------------------------------------------------------------------ export
    def show_table(self, on: bool):
        if on:
            self._ensure_table()
        self.stack.setCurrentIndex(1 if on else 0)
        if self.act_table.isChecked() != on:
            self.act_table.setChecked(on)

    def _ensure_table(self):
        if getattr(self, "_table_stale", True):
            self._fill_table()

    def copy_data(self):
        self._ensure_table()
        QGuiApplication.clipboard().setText(self.table.model_.tsv())

    def save_csv(self, path=None):
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save data", self._default_name() + ".csv", "CSV files (*.csv)")
        if not path:
            return
        self._ensure_table()
        m = self.table.model_
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(m.headers)
            for r in range(m.rowCount()):
                w.writerow([m.text(r, c) for c in range(m.columnCount())])

    def copy_image(self):
        QGuiApplication.clipboard().setPixmap(self.grab())

    def save_image(self, path=None):
        if not path:
            path, _ = QFileDialog.getSaveFileName(self, "Save image", self._default_name() + ".png",
                                                  "PNG image (*.png);;SVG image (*.svg)")
        if not path:
            return
        if path.lower().endswith(".svg"):
            from pyqtgraph.exporters import SVGExporter

            SVGExporter(self.pi).export(path)
        else:
            self.grab().save(path)

    def _default_name(self):
        import re

        return re.sub(r"[^A-Za-z0-9]+", "_", self.title.text() or "chart").strip("_").lower() or "chart"
