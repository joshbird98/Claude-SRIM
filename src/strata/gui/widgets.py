"""Small reusable widgets for the STRATA desktop app."""

from __future__ import annotations

import math

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPalette, QValidator
from PySide6.QtWidgets import (
    QAbstractSpinBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
    QStyledItemDelegate, QTableWidget, QToolButton, QVBoxLayout, QWidget,
)


def fmt_number(v, digits: int = 4) -> str:
    """Plain number for display: 50, 2.5, 1500, 1e+15 -> '1e15'."""
    if v is None:
        return ""
    if isinstance(v, float) and not math.isfinite(v):
        return "–"
    s = f"{v:.{digits}g}"
    if "e" in s:
        m, e = s.split("e")
        s = f"{m}e{int(e)}"
    return s


class NumberSpin(QDoubleSpinBox):
    """A spin box that shows plain numbers (50, 2.5, 1e15) instead of fixed decimals."""

    def __init__(self, minimum=0.0, maximum=1e9, value=0.0, step=1.0, suffix="", digits=6, parent=None):
        super().__init__(parent)
        self._digits = digits
        self.setDecimals(12)
        self.setRange(minimum, maximum)
        self.setSingleStep(step)
        self.setValue(value)
        if suffix:
            self.setSuffix(suffix)
        self.setKeyboardTracking(False)
        self.setAccelerated(True)
        self.setCorrectionMode(QAbstractSpinBox.CorrectionMode.CorrectToPreviousValue)

    def textFromValue(self, v):  # noqa: N802 (Qt API)
        return fmt_number(v, self._digits)

    def sizeHint(self):  # noqa: N802 (Qt API)
        """Room for five digits and the unit. Qt sizes a spin box from its range's end values, which print
        short here ('1e8'), so '10000 keV' was cut off."""
        s = super().sizeHint()
        w = self.fontMetrics().horizontalAdvance("88888" + self.suffix()) + 14
        if self.buttonSymbols() != QAbstractSpinBox.ButtonSymbols.NoButtons:
            w += 20
        return s.expandedTo(QSize(w, s.height()))

    def valueFromText(self, text):  # noqa: N802
        t = text.replace(self.suffix(), "").replace(self.prefix(), "").replace(",", "").strip()
        try:
            return float(t)
        except ValueError:
            return self.value()

    def validate(self, text, pos):
        t = text.replace(self.suffix(), "").replace(self.prefix(), "").replace(",", "").strip()
        if t in ("", "-", "+", ".") or t.lower().endswith(("e", "e-", "e+")):
            return QValidator.State.Intermediate, text, pos
        try:
            v = float(t)
        except ValueError:
            return QValidator.State.Invalid, text, pos
        if self.minimum() <= v <= self.maximum():
            return QValidator.State.Acceptable, text, pos
        return QValidator.State.Intermediate, text, pos


class OptionalNumber(QLineEdit):
    """A text box for an optional number (blank means 'not set' / 'default')."""

    valueChanged = Signal()

    def __init__(self, placeholder="", minimum=None, parent=None):
        super().__init__(parent)
        self._min = minimum
        self.setPlaceholderText(placeholder)
        self.textChanged.connect(self._check)
        self.editingFinished.connect(self.valueChanged)

    def value(self):
        t = self.text().strip().replace(",", "")
        if not t:
            return None
        try:
            v = float(t)
        except ValueError:
            raise ValueError(f"'{self.text()}' is not a number")
        if self._min is not None and v < self._min:
            raise ValueError(f"{t} is below the minimum of {self._min:g}")
        return v

    def set_value(self, v):
        self.setText("" if v is None else fmt_number(v, 6))

    def ok(self) -> bool:
        try:
            self.value()
            return True
        except ValueError:
            return False

    def _check(self):
        self.setProperty("bad", not self.ok())
        pal = self.palette()
        app_pal = QGuiApplication.palette()
        pal.setColor(QPalette.ColorRole.Text, QColor("#d03b3b") if not self.ok() else app_pal.color(QPalette.ColorRole.Text))
        self.setPalette(pal)


class Tile(QFrame):
    """A stat tile: label, big value, small note."""

    def __init__(self, label="", parent=None):
        super().__init__(parent)
        self.setObjectName("Tile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(1)
        self.label = QLabel(label, objectName="TileLabel")
        self.value = QLabel("–", objectName="TileValue")
        self.note = QLabel("", objectName="TileNote")
        self.note.setWordWrap(True)
        for w in (self.label, self.value, self.note):
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(w)
        lay.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

    def set(self, label, value, note=""):
        self.label.setText(label)
        self.value.setText(value)
        self.note.setText(note or " ")


class TileGrid(QWidget):
    """A grid of stat tiles that reflows to the available width."""

    def __init__(self, columns=4, parent=None):
        super().__init__(parent)
        self._columns = columns
        self._tiles = []
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)

    def set_tiles(self, tiles):
        """tiles: list of dicts with label, value, note."""
        while len(self._tiles) < len(tiles):
            # a parent from the start: a parentless tile made visible is a window for a moment, which flickers
            # and closes any open pop-up (the periodic table vanished when an estimate came in)
            self._tiles.append(Tile(parent=self))
        for i, t in enumerate(self._tiles):
            self._grid.removeWidget(t)
            t.setVisible(i < len(tiles))
        rows = max(1, -(-len(tiles) // self._columns))
        cols = max(1, -(-len(tiles) // rows))  # even rows: 7 tiles as 4 + 3, not 6 + 1
        for i, d in enumerate(tiles):
            t = self._tiles[i]
            t.set(d.get("label", ""), d.get("value", ""), d.get("note") or "")
            self._grid.addWidget(t, i // cols, i % cols)
        for c in range(max(self._columns, self._grid.columnCount())):
            self._grid.setColumnStretch(c, 1 if c < cols else 0)


class Section(QWidget):
    """A collapsible section with a clickable header."""

    toggled = Signal(bool)

    def __init__(self, title, content: QWidget, expanded=False, parent=None):
        super().__init__(parent)
        self.button = QToolButton(objectName="SectionHeader")
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(expanded)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.button.toggled.connect(self._toggle)
        self.content = content
        content.setVisible(expanded)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self.button)
        lay.addWidget(content)

    def _toggle(self, on):
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.content.setVisible(on)
        self.toggled.emit(on)


class CopyTable(QTableWidget):
    """A table whose selection copies as tab-separated text (pastes into Excel, Origin...)."""

    def keyPressEvent(self, e):  # noqa: N802
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy_selection()
            return
        super().keyPressEvent(e)

    def copy_selection(self, everything=False):
        rows = range(self.rowCount())
        cols = range(self.columnCount())
        if not everything and self.selectedRanges():
            sel = {(i.row(), i.column()) for i in self.selectedIndexes()}
            rows = sorted({r for r, _ in sel})
            cols = sorted({c for _, c in sel})
        else:
            sel = None
        lines = []
        if everything or sel is None or len(rows) > 1:
            lines.append("\t".join(self.horizontalHeaderItem(c).text() if self.horizontalHeaderItem(c) else "" for c in cols))
        for r in rows:
            vals = []
            for c in cols:
                it = self.item(r, c)
                vals.append(it.text() if it is not None and (sel is None or (r, c) in sel) else "")
            lines.append("\t".join(vals))
        QGuiApplication.clipboard().setText("\n".join(lines))


class PlaceholderDelegate(QStyledItemDelegate):
    """Draws a grey hint (Qt.UserRole + 1) in cells that are empty, e.g. a default value."""

    HINT = Qt.ItemDataRole.UserRole + 1

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        text = index.data(Qt.ItemDataRole.DisplayRole)
        hint = index.data(self.HINT)
        if (text is None or str(text) == "") and hint:
            painter.save()
            col = option.palette.color(QPalette.ColorRole.PlaceholderText)
            if str(hint).startswith("!"):
                col = QColor("#d03b3b")
                hint = str(hint)[1:]
            painter.setPen(col)
            f = option.font
            f.setItalic(True)
            painter.setFont(f)
            r = option.rect.adjusted(6, 0, -6, 0)
            painter.drawText(r, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), str(hint))
            painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        s = super().sizeHint(option, index)
        return QSize(s.width(), max(s.height(), 24))


def hbox(*widgets, stretch_last=False, spacing=6, margins=(0, 0, 0, 0)):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    for x in widgets:
        if x is None:
            lay.addStretch(1)
        elif isinstance(x, int):
            lay.addSpacing(x)
        else:
            lay.addWidget(x)
    if stretch_last:
        lay.addStretch(1)
    return w


class NavRail(QFrame):
    """The app's pages down the left edge, an icon and a name each (the same interface as a QTabBar's
    currentIndex / setCurrentIndex / currentChanged, which the window uses)."""

    currentChanged = Signal(int)

    def __init__(self, pages, parent=None):
        from PySide6.QtWidgets import QButtonGroup

        super().__init__(parent)
        self.setObjectName("Rail")
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 10, 6, 10)
        lay.setSpacing(4)
        self.buttons = []
        for i, (label, tip) in enumerate(pages):
            b = QToolButton(objectName="RailButton")
            b.setText(label)
            b.setToolTip(tip)
            b.setCheckable(True)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(22, 22))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            b.setFixedHeight(56)
            self._group.addButton(b, i)
            lay.addWidget(b)
            self.buttons.append(b)
        lay.addStretch(1)
        self.buttons[0].setChecked(True)
        self._group.idToggled.connect(lambda i, on: on and self.currentChanged.emit(i))
        self.setFixedWidth(82)

    def currentIndex(self) -> int:  # noqa: N802 (Qt-style, like QTabBar)
        return self._group.checkedId()

    def setCurrentIndex(self, i: int):  # noqa: N802
        if 0 <= i < len(self.buttons):
            self.buttons[i].setChecked(True)

    def set_icons(self, icons):
        for b, ic in zip(self.buttons, icons):
            b.setIcon(ic)


class _PageLayout(QVBoxLayout):
    """Holds a page in a scroll area. A word-wrapped label gives a layout 'height for width', and Qt then sizes
    a scroll area's page by it rather than by the window: pages were taller than the window (the batch chart
    below the fold) or, in a short window, shorter than they can be, so their parts overlapped. Without it the
    page fills the window and scrolls only below its minimum height."""

    def hasHeightForWidth(self):  # noqa: N802 (Qt API)
        return False


def scrolled_page(w):
    """A QScrollArea showing ``w``: it fills the window, and scrolls when the window is too small for it."""
    from PySide6.QtWidgets import QScrollArea

    sa = QScrollArea()
    sa.setWidgetResizable(True)
    sa.setFrameShape(QScrollArea.Shape.NoFrame)
    sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    holder = QWidget()
    lay = _PageLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(w)
    sa.setWidget(holder)
    return sa
