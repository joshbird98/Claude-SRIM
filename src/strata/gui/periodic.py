"""The periodic table, and the ion and target pickers built on it.

``PeriodicTable`` draws H to U (the elements STRATA has data for) in the usual layout,
tinted by family. ``IonPicker`` opens from the ion box: click an element, right-click it
for an isotope, or type a symbol, name, isotope or molecule. ``TargetPicker`` opens from
the target box: pick a common material, or click elements to build a formula (the table
works like a keypad: Si, then O twice gives SiO2), and set each layer's thickness.
"""

from __future__ import annotations

import re
import time

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMenu, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget,
)

from .. import elements as E
from .materials import MATERIALS
from .theme import LIGHT, Theme

MAX_Z = 92
_SUB = str.maketrans("0123456789.", "₀₁₂₃₄₅₆₇₈₉.")
_SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


def pretty_formula(text: str) -> str:
    """'SiO2' -> 'SiO₂', '28Si' -> '²⁸Si', 'Si-28' -> '²⁸Si' (for display only)."""
    t = str(text).strip()
    m = re.fullmatch(r"([A-Z][a-z]?)-(\d+)", t)
    if m:
        return m.group(2).translate(_SUP) + m.group(1)
    out = re.sub(r"(?<![A-Za-z\d])(\d+)(?=[A-Z])", lambda m: m.group(1).translate(_SUP), t)
    return re.sub(r"(?<=[A-Za-z)])(\d+(?:\.\d+)?)", lambda m: m.group(1).translate(_SUB), out)


def _positions() -> dict:
    pos = {1: (0, 0), 2: (0, 17)}
    for period, start in ((1, 3), (2, 11)):
        pos[start], pos[start + 1] = (period, 0), (period, 1)
        for k in range(6):
            pos[start + 2 + k] = (period, 12 + k)
    for period, start in ((3, 19), (4, 37)):
        for k in range(18):
            pos[start + k] = (period, k)
    pos[55], pos[56] = (5, 0), (5, 1)
    for k, z in enumerate(range(72, 87)):
        pos[z] = (5, 3 + k)
    pos[87], pos[88] = (6, 0), (6, 1)
    for k, z in enumerate(range(57, 72)):  # lanthanides, on their own row
        pos[z] = (8, 2 + k)
    for k, z in enumerate(range(89, MAX_Z + 1)):  # actinides (STRATA's data stop at uranium)
        pos[z] = (9, 2 + k)
    return pos


POS = _positions()

FAMILIES = [  # key, label, hue
    ("alkali", "Alkali metals", "#f47230"),
    ("alkaline", "Alkaline earths", "#f2a600"),
    ("transition", "Transition metals", "#257de0"),
    ("post", "Other metals", "#00b894"),
    ("metalloid", "Metalloids", "#6a4ce2"),
    ("nonmetal", "Non-metals", "#008a17"),
    ("halogen", "Halogens", "#ee7fac"),
    ("noble", "Noble gases", "#ec4647"),
    ("lanthanide", "Lanthanides", "#b07a35"),
    ("actinide", "Actinides", "#8a8f98"),
]
_HUE = {k: h for k, _, h in FAMILIES}


def family(z: int) -> str:
    if z in (3, 11, 19, 37, 55, 87):
        return "alkali"
    if z in (4, 12, 20, 38, 56, 88):
        return "alkaline"
    if z in (2, 10, 18, 36, 54, 86):
        return "noble"
    if z in (9, 17, 35, 53, 85):
        return "halogen"
    if z in (1, 6, 7, 8, 15, 16, 34):
        return "nonmetal"
    if z in (5, 14, 32, 33, 51, 52):
        return "metalloid"
    if z in (13, 31, 49, 50, 81, 82, 83, 84):
        return "post"
    if 57 <= z <= 71:
        return "lanthanide"
    if z >= 89:
        return "actinide"
    return "transition"


def _mix(a: str, b: str, t: float) -> QColor:
    ca, cb = QColor(a), QColor(b)
    return QColor(*(round(x + (y - x) * t) for x, y in zip(ca.getRgb()[:3], cb.getRgb()[:3])))


def element_line(el) -> str:
    """'Boron · Z 5 · 10.811 u · 2.35 g/cm³'"""
    return f"{el.name.capitalize()} · Z {el.Z} · {el.natural_mass:.4g} u · {el.density:.3g} g/cm³"


def isotopes_text(el) -> str:
    iso = [i for i in el.isotopes if i.get("abundance")]
    if not iso:
        return ""
    return ", ".join(f"{str(i['A']).translate(_SUP)}{el.symbol} {i['abundance']:.3g} %" for i in iso)


def species_ok(text: str) -> bool:
    """A symbol, name, isotope or molecule STRATA can run."""
    from .. import molecule

    t = text.strip()
    if not t:
        return False
    try:
        if molecule.parse_molecule(t) is not None:
            return True
    except KeyError:
        return False
    try:
        E.parse_species(t)
        return True
    except Exception:
        return False


def normal_species(text: str) -> str:
    """'si' -> 'Si', 'boron' -> 'B', '10b' -> '10B', 'Si-28' -> '28Si'; molecules and D/T as typed."""
    from .. import molecule

    t = text.strip()
    try:
        if molecule.parse_molecule(t) is not None or t in E.HYDROGEN_ALIASES:
            return t
        el, _ = E.parse_species(t)
    except Exception:
        return t
    m = re.search(r"\d+", t)
    return f"{m.group()}{el.symbol}" if m else el.symbol


class PeriodicTable(QWidget):
    """H to U in the usual layout. Signals give the atomic number."""

    hovered = Signal(int)  # 0 when the mouse leaves
    clicked = Signal(int)
    context = Signal(int, QPoint)  # right-click: Z, global position

    GAP = 3

    def __init__(self, theme: Theme = LIGHT, cell: int = 32, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.cell = cell
        self._hover = 0
        self._selected: set = set()
        self._matches = None  # None: no filter
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFixedSize(self.sizeHint())
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):  # noqa: N802
        c, g = self.cell, self.GAP
        return QSize(18 * c + 17 * g + 2, int(9 * c + 8 * g + 0.45 * c) + 2)

    def set_theme(self, theme: Theme):
        self.theme = theme
        self.update()

    def set_selected(self, zs):
        self._selected = set(zs or ())
        self.update()

    def set_matches(self, zs):
        self._matches = None if zs is None else set(zs)
        self.update()

    def rect_of(self, z: int) -> QRectF:
        r, c = POS[z]
        g, s = self.GAP, self.cell
        y = r * (s + g) + (0.45 * s if r >= 8 else 0) - (s + g if r >= 8 else 0)
        return QRectF(1 + c * (s + g), 1 + y, s, s)

    def z_at(self, p) -> int:
        for z in range(1, MAX_Z + 1):
            if self.rect_of(z).contains(p):
                return z
        return 0

    def paintEvent(self, _e):  # noqa: N802
        t = self.theme
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            big = QFont(self.font())
            big.setPointSizeF(max(self.cell / 3.2, 8.0))
            big.setBold(True)
            small = QFont(self.font())
            small.setPointSizeF(max(self.cell / 6.0, 5.5))
            base = "#ffffff" if not t.dark else "#1c1c1c"
            tint = 0.80 if not t.dark else 0.70
            for z in range(1, MAX_Z + 1):
                r = self.rect_of(z)
                el = E.get(z)
                sel = z in self._selected
                dim = self._matches is not None and z not in self._matches
                bg = QColor(t.accent) if sel else _mix(_HUE[family(z)], base, tint)
                fg = QColor(t.accent_text) if sel else QColor(t.text)
                sub = QColor(t.accent_text) if sel else QColor(t.text2)
                if dim:
                    for col in (bg, fg, sub):
                        col.setAlpha(60)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(bg)
                p.drawRoundedRect(r, 5, 5)
                if z == self._hover and not sel:
                    p.setPen(QPen(QColor(t.accent), 1.6))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(r.adjusted(0.8, 0.8, -0.8, -0.8), 5, 5)
                p.setPen(sub)
                p.setFont(small)
                p.drawText(r.adjusted(3, 1, -2, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, str(z))
                p.setPen(fg)
                p.setFont(big)
                p.drawText(r.adjusted(0, self.cell * 0.18, 0, 0), Qt.AlignmentFlag.AlignCenter, el.symbol)
            # where the f-block rows belong
            p.setFont(small)
            p.setPen(QColor(t.text2))
            for row, text in ((5, "57–71"), (6, "89–92")):
                s, g = self.cell, self.GAP
                r = QRectF(1 + 2 * (s + g), 1 + row * (s + g), s, s)
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        finally:
            p.end()

    def mouseMoveEvent(self, e):  # noqa: N802
        z = self.z_at(e.position())
        if z != self._hover:
            self._hover = z
            self.setToolTip(element_line(E.get(z)) if z else "")
            self.update()
            self.hovered.emit(z)

    def leaveEvent(self, _e):  # noqa: N802
        if self._hover:
            self._hover = 0
            self.update()
            self.hovered.emit(0)

    def mousePressEvent(self, e):  # noqa: N802
        z = self.z_at(e.position())
        if not z:
            return
        if e.button() == Qt.MouseButton.RightButton:
            self.context.emit(z, e.globalPosition().toPoint())
        elif e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(z)


class Legend(QWidget):
    """Small family swatches under the table (wrapping onto a second line)."""

    def __init__(self, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.setFixedHeight(34)

    def set_theme(self, theme):
        self.theme = theme
        self.update()

    def paintEvent(self, _e):  # noqa: N802
        t = self.theme
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(self.font())
            f.setPointSizeF(max(f.pointSizeF() - 1.5, 6.5))
            p.setFont(f)
            fm = p.fontMetrics()
            x, y = 0, 0
            base = "#ffffff" if not t.dark else "#1c1c1c"
            tint = 0.80 if not t.dark else 0.70
            for key, label, hue in FAMILIES:
                w = fm.horizontalAdvance(label)
                if x + 14 + w > self.width() and x > 0:
                    x, y = 0, y + 17
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(_mix(hue, base, tint - 0.15))
                p.drawRoundedRect(QRectF(x, y + 3, 10, 10), 2, 2)
                p.setPen(QColor(t.text2))
                p.drawText(QRectF(x + 13, y, w + 2, 16), Qt.AlignmentFlag.AlignVCenter, label)
                x += 13 + w + 12
        finally:
            p.end()


class _Popup(QFrame):
    """A frameless pop-up that closes when you click elsewhere or press Esc."""

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("Picker")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.hidden_at = 0.0  # when it last closed (see setup_card.just_closed)

    def hideEvent(self, e):  # noqa: N802 (Qt API)
        self.hidden_at = time.monotonic()
        super().hideEvent(e)

    def show_below(self, anchor: QWidget):
        self.adjustSize()
        pos = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = QApplication.screenAt(pos) or QApplication.primaryScreen()
        geo = screen.availableGeometry()
        x = min(max(pos.x(), geo.left() + 4), geo.right() - self.width() - 4)
        y = pos.y()
        if y + self.height() > geo.bottom() - 4:
            y = max(geo.top() + 4, anchor.mapToGlobal(QPoint(0, 0)).y() - self.height() - 4)
        self.move(x, y)
        self.show()
        self.raise_()


def _chip(text: str, tip: str = "") -> QToolButton:
    b = QToolButton(objectName="Chip")
    b.setText(text)
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


COMMON_IONS = ["B", "P", "As", "Sb", "BF2", "N", "He", "H", "Si", "Ge", "C", "O"]


class _MaterialDelegate(QStyledItemDelegate):
    """A material on two lines: its name, then its formula and density in grey."""

    def __init__(self, picker):
        super().__init__(picker)
        self.picker = picker

    def paint(self, p, option, index):
        data = index.data(Qt.ItemDataRole.UserRole)
        if not data:  # a group heading
            return super().paint(p, option, index)
        t = self.picker.table.theme
        p.save()
        if option.state & QStyle.StateFlag.State_Selected or option.state & QStyle.StateFlag.State_MouseOver:
            p.fillRect(option.rect, QColor(t.wash))
        name, formula, dens = data
        r = option.rect.adjusted(8, 3, -6, -3)
        f = QFont(option.font)
        p.setFont(f)
        p.setPen(QColor(t.text))
        fm = p.fontMetrics()
        p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, fm.elidedText(name, Qt.TextElideMode.ElideRight,
                                                                                            r.width()))
        f.setPointSizeF(max(f.pointSizeF() - 1.0, 7.0))
        p.setFont(f)
        p.setPen(QColor(t.text2))
        d = "element's default density" if dens is None else f"{dens:g} g/cm³"
        p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, f"{pretty_formula(formula)} · {d}")
        p.restore()

    def sizeHint(self, option, index):  # noqa: N802
        s = super().sizeHint(option, index)
        if index.data(Qt.ItemDataRole.UserRole):
            return QSize(s.width(), int(option.fontMetrics.height() * 2.3))
        return s


class IonPicker(_Popup):
    """Choose the ion: click an element, right-click for isotopes, or type anything STRATA accepts."""

    chosen = Signal(str)

    def __init__(self, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.search = QLineEdit(objectName="PickerSearch")
        self.search.setPlaceholderText("Type a symbol, name, isotope (10B) or molecule (N2, 13CO2, BF2)…")
        self.search.textEdited.connect(self._filter)
        self.search.returnPressed.connect(self._accept_text)
        self.table = PeriodicTable(theme, 32)
        self.table.clicked.connect(lambda z: self._choose(E.get(z).symbol))
        self.table.context.connect(self._isotope_menu)
        self.table.hovered.connect(self._hovered)
        self.legend = Legend(theme)
        self.info = QLabel(" ", objectName="Muted")
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(32)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(4)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)
        lay.addWidget(self.search)
        lay.addWidget(self.table, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(self.legend)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        row.addWidget(QLabel("Recent", objectName="Muted"))
        row.addLayout(self.chips, 1)
        lay.addLayout(row)
        self._typed_hint = ""

    def set_theme(self, theme):
        self.table.set_theme(theme)
        self.legend.set_theme(theme)

    def open(self, anchor: QWidget, current: str, recent: list, typed: str = None):
        while self.chips.count():
            w = self.chips.takeAt(0).widget()
            if w:
                w.deleteLater()
        seen = []
        for s in list(recent) + COMMON_IONS:
            if s not in seen and len(seen) < 10:
                seen.append(s)
        for s in seen:
            b = _chip(pretty_formula(s), s)
            b.clicked.connect(lambda _=False, v=s: self._choose(v))
            self.chips.addWidget(b)
        self.chips.addStretch(1)
        self.search.setText(current)
        self.search.selectAll()
        self.table.set_matches(None)  # the whole table until you type
        self._typed_hint = "Click an element · right-click it for an isotope · or type, e.g. 10B, N2, 13CO2"
        self.info.setText(self._typed_hint)
        if typed:  # typing on the ion box: carry on typing here
            self.search.setText(typed)
            self._filter(typed)
        try:
            el = E.parse_species(current)[0]
            self.table.set_selected({el.Z})
        except Exception:
            self.table.set_selected(set())
        self.show_below(anchor)
        self.search.setFocus()

    # ---------------------------------------------------------------- typing
    def _matches(self, t: str) -> list:
        t = t.strip()
        if not t:
            return []
        from .. import molecule

        try:
            mol = molecule.parse_molecule(t)
        except KeyError:
            mol = None
        if mol:
            return [f.Z for f in mol]
        try:
            return [E.parse_species(t)[0].Z] if re.search(r"\d", t) else []
        except Exception:
            pass
        low = t.lower()
        exact = [e.Z for e in E.all_elements() if e.symbol.lower() == low]
        starts = [e.Z for e in E.all_elements() if e.symbol.lower().startswith(low) or e.name.lower().startswith(low)]
        return exact + [z for z in starts if z not in exact]

    def _filter(self, text: str):
        t = text.strip()
        zs = self._matches(t)
        self.table.set_matches(zs if t else None)
        if not t:
            self._typed_hint = "Click an element · right-click it for an isotope · or type, e.g. 10B, N2, 13CO2"
        elif species_ok(t):
            self._typed_hint = f"Enter: use {pretty_formula(t)}" + self._describe(t)
        elif zs:
            self._typed_hint = "Enter: " + E.get(zs[0]).name.capitalize() + (
                f" ({len(zs)} matches)" if len(zs) > 1 else "")
        else:
            self._typed_hint = "Not an element, isotope or molecule STRATA knows"
        self.info.setText(self._typed_hint)

    @staticmethod
    def _describe(t: str) -> str:
        from .. import molecule

        try:
            if molecule.is_molecule(t):
                parts = molecule.parse_molecule(t)
                return " (molecule: " + " + ".join(f"{f.count} {f.species}" if f.count > 1 else f.species
                                                   for f in parts) + ")"
            el, mass = E.parse_species(t)
            return f" ({el.name.capitalize()}, {mass:.4f} u)"
        except Exception:
            return ""

    def _accept_text(self):
        t = self.search.text().strip()
        if species_ok(t):
            self._choose(normal_species(t))
            return
        zs = self._matches(t)
        if zs:
            self._choose(E.get(zs[0]).symbol)

    def _hovered(self, z: int):
        if not z:
            self.info.setText(self._typed_hint)
            return
        el = E.get(z)
        iso = isotopes_text(el)
        self.info.setText(f"{element_line(el)}" + (f" · isotopes {iso} (right-click to choose one)" if iso else ""))

    def _isotope_menu(self, z: int, where: QPoint):
        el = E.get(z)
        m = QMenu(self)
        a = m.addAction(f"{el.name.capitalize()}: most abundant isotope ({el.mai_mass:.4f} u, as SRIM)")
        a.triggered.connect(lambda: self._choose(el.symbol))
        m.addSeparator()
        for i in el.isotopes:
            ab = f"{i['abundance']:.3g} % natural" if i.get("abundance") else "not natural"
            act = m.addAction(f"{str(i['A']).translate(_SUP)}{el.symbol}  ({i['mass']:.4f} u, {ab})")
            act.triggered.connect(lambda _=False, A=i["A"]: self._choose(f"{A}{el.symbol}"))
        m.exec(where)

    def _choose(self, species: str):
        self.hide()
        self.chosen.emit(species)


class TargetPicker(_Popup):
    """Edit the target: layers, a material from the list, or a formula typed or clicked on the table."""

    details = Signal()  # open the full layer and element tables

    def __init__(self, layers, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.layers = layers  # the LayerEditor that holds the target
        self._loading = False

        # ---- layers, from the surface down
        self.pills = QHBoxLayout()
        self.pills.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.add_btn = _chip("+ Layer on top", "Add a layer above the selected one (e.g. an oxide or a mask)")
        self.add_btn.clicked.connect(self._add_layer)
        self.del_btn = _chip("Remove layer", "Remove the selected layer")
        self.del_btn.clicked.connect(self._remove_layer)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Layers, surface first:", objectName="Muted"))
        prow.addLayout(self.pills)
        prow.addStretch(1)
        prow.addWidget(self.add_btn)
        prow.addWidget(self.del_btn)

        # ---- materials
        self.mat_search = QLineEdit()
        self.mat_search.setPlaceholderText("Search materials…")
        self.mat_search.textEdited.connect(self._fill_materials)
        self.mat_list = QListWidget(objectName="MaterialList")
        self.mat_list.setMinimumWidth(250)
        self.mat_list.setMouseTracking(True)
        self.mat_list.setItemDelegate(_MaterialDelegate(self))
        self.mat_list.itemClicked.connect(self._material_clicked)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self.mat_search)
        left.addWidget(self.mat_list, 1)

        # ---- the selected layer
        self.formula = QLineEdit()
        self.formula.setPlaceholderText("e.g. Si, SiO2, Al2O3, 28Si")
        self.formula.textEdited.connect(self._formula_edited)
        self.density = QLineEdit()
        self.density.textEdited.connect(self._density_edited)
        self.thickness = QLineEdit()
        self.thickness.setPlaceholderText("e.g. 100 nm, 1.5 um")
        self.thickness.textEdited.connect(self._thickness_edited)
        self.table = PeriodicTable(theme, 28)
        self.table.clicked.connect(self._keypad)
        self.table.hovered.connect(self._hovered)
        self.msg = QLabel(" ", objectName="Muted")
        self.msg.setWordWrap(True)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.addWidget(QLabel("Formula"), 0, 0)
        form.addWidget(self.formula, 0, 1)
        form.addWidget(QLabel("Density"), 0, 2)
        form.addWidget(self.density, 0, 3)
        form.addWidget(QLabel("g/cm³", objectName="Muted"), 0, 4)
        form.addWidget(QLabel("Thickness"), 1, 0)
        form.addWidget(self.thickness, 1, 1)
        form.setColumnStretch(1, 2)
        form.setColumnStretch(3, 1)
        right = QVBoxLayout()
        right.setSpacing(6)
        right.addLayout(form)
        right.addWidget(self.table, 0, Qt.AlignmentFlag.AlignHCenter)
        right.addWidget(QLabel("Click elements to type the formula: Si, then O twice, gives SiO₂.", objectName="Muted"))
        right.addWidget(self.msg)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addLayout(left)
        body.addLayout(right, 1)

        more = QPushButton("Per-element settings (mass, Ed, gas, …)")
        more.setObjectName("Link")
        more.clicked.connect(self._details)
        done = QPushButton("Done", objectName="Primary")
        done.clicked.connect(self.hide)
        bottom = QHBoxLayout()
        bottom.addWidget(more)
        bottom.addStretch(1)
        bottom.addWidget(done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(10)
        lay.addLayout(prow)
        lay.addLayout(body, 1)
        lay.addLayout(bottom)
        self._fill_materials("")

    def set_theme(self, theme):
        self.table.set_theme(theme)

    def open(self, anchor: QWidget, typed: str = None):
        self._render()
        self.show_below(anchor)
        self.formula.setFocus()
        self.formula.selectAll()
        if typed:  # typing on the target box: start a new formula
            self.formula.setText(typed)
            self._formula_edited(typed)

    # ---------------------------------------------------------------- layers
    def _render(self):
        self._loading = True
        try:
            for b in list(self.group.buttons()):
                self.group.removeButton(b)
                b.deleteLater()
            while self.pills.count():
                self.pills.takeAt(0)
            cur = self.layers.current()
            n = len(self.layers.layers)
            for i, L in enumerate(self.layers.layers):
                th = L["thickness"].strip()
                th = "substrate" if th.lower() == "auto" else th
                b = _chip(f"{i + 1} · {pretty_formula(self.layers.formula(i))} · {th}")
                b.setCheckable(True)
                b.setChecked(i == cur)
                b.clicked.connect(lambda _=False, k=i: self._select(k))
                self.group.addButton(b, i)
                self.pills.addWidget(b)
            self.del_btn.setEnabled(n > 1)
            L = self.layers.layers[cur] if 0 <= cur < n else None
            if L is None:
                return
            self.formula.setText(self.layers.formula(cur))
            self.density.setText("" if L["density"] is None else f"{L['density']:g}")
            self.thickness.setText(L["thickness"])
            self.thickness.setEnabled(True)
            self._update_placeholders(cur)
            self.table.set_selected(self._symbols_z(self.formula.text()))
        finally:
            self._loading = False

    def _update_placeholders(self, i):
        L = self.layers.layers[i]
        els = L["elements"]
        if len(els) == 1:
            try:
                d = E.parse_species(els[0]["element"])[0].density
                self.density.setPlaceholderText(f"{d:.4g} default")
            except Exception:
                self.density.setPlaceholderText("")
        else:
            self.density.setPlaceholderText("required for a compound")
        last = i == len(self.layers.layers) - 1
        self.thickness.setToolTip("'auto' makes the substrate thick enough to stop every ion" if last
                                  else "Thickness of this layer")
        self._check()

    def _check(self):
        msgs = []
        i = self.layers.current()
        if i < 0:
            return
        L = self.layers.layers[i]
        if len(L["elements"]) > 1 and L["density"] is None:
            msgs.append("A compound needs a density: pick a material from the list or type it.")
        t = L["thickness"].strip().lower()
        if t == "auto" and i != len(self.layers.layers) - 1:
            msgs.append("Only the bottom layer (the substrate) can be 'auto'.")
        self.msg.setObjectName("Error" if msgs else "Muted")
        self.msg.setText(" ".join(msgs) or " ")
        self.msg.style().unpolish(self.msg)
        self.msg.style().polish(self.msg)

    def _select(self, i):
        self.layers.select(i)
        self._render()

    def _add_layer(self):
        self.layers.add_layer(above=True)
        self._render()
        self.formula.setFocus()
        self.formula.selectAll()

    def _remove_layer(self):
        self.layers.remove_layer()
        self._render()

    # ---------------------------------------------------------------- materials
    def _fill_materials(self, text):
        t = text.strip().lower()
        self.mat_list.clear()
        group = None
        for g, name, formula, dens in MATERIALS:
            if t and t not in name.lower() and t not in formula.lower():
                continue
            if g != group:
                head = QListWidgetItem(g.upper())
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                f = head.font()
                f.setPointSizeF(max(f.pointSizeF() - 1.5, 6.5))
                f.setBold(True)
                head.setFont(f)
                self.mat_list.addItem(head)
                group = g
            d = " · element's default density" if dens is None else f" · {dens:g} g/cm³"
            it = QListWidgetItem(name)
            it.setToolTip(f"{name}: {formula}{d}")
            it.setData(Qt.ItemDataRole.UserRole, (name, formula, dens))
            self.mat_list.addItem(it)

    def _material_clicked(self, item):
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        name, formula, dens = data
        self.layers.set_material(name, formula, dens)
        self._render()

    # ---------------------------------------------------------------- the formula
    @staticmethod
    def _symbols_z(text):
        out = set()
        for _a, sym, _n in re.findall(r"(\d*)([A-Z][a-z]?)(\d*\.?\d*)", text or ""):
            try:
                out.add(E.get(sym).Z)
            except KeyError:
                pass
        return out

    def _keypad(self, z: int):
        sym = E.get(z).symbol
        t = self.formula.text().strip()
        m = re.search(r"([A-Z][a-z]?)(\d*)$", t)
        if m and m.group(1) == sym:  # the same element again: one more of it
            n = int(m.group(2) or 1) + 1
            t = t[:m.start()] + f"{sym}{n}"
        else:
            t = t + sym
        self.formula.setText(t)
        self._formula_edited(t)

    def _formula_edited(self, text):
        if self._loading:
            return
        i = self.layers.current()
        before = self._symbols_z(self.layers.formula(i))
        ok = self.layers.update_layer(i, formula=text)
        self.formula.setProperty("bad", not ok)
        self.formula.style().unpolish(self.formula)
        self.formula.style().polish(self.formula)
        if ok:
            # a known material brings its density; another element or compound starts again from the default
            L = self.layers.layers[i]
            key = re.sub(r"\s", "", text)
            hit = next(((d,) for _g, _n, f, d in MATERIALS if f == key), None)
            if hit is not None:
                self.layers.update_layer(i, density=hit[0] if hit[0] is not None else "default")
            elif len(L["elements"]) == 1 or self._symbols_z(text) != before:
                self.layers.update_layer(i, density="default")
            d = self.layers.layers[i]["density"]
            self.density.setText("" if d is None else f"{d:g}")
            self._refresh_pills()
            self._update_placeholders(i)
            self.table.set_selected(self._symbols_z(text))

    def _density_edited(self, text):
        if self._loading:
            return
        t = text.strip().replace(",", ".")
        try:
            v = float(t) if t else None
        except ValueError:
            return
        if v is not None and v <= 0:
            return
        self.layers.update_layer(self.layers.current(), density=v if v is not None else "default")
        self._check()

    def _thickness_edited(self, text):
        if self._loading:
            return
        ok = self.layers.update_layer(self.layers.current(), thickness=text)
        self.thickness.setProperty("bad", not ok)
        self.thickness.style().unpolish(self.thickness)
        self.thickness.style().polish(self.thickness)
        if ok:
            self._refresh_pills()
        self._check()

    def _refresh_pills(self):
        for i, b in enumerate(self.group.buttons()):
            L = self.layers.layers[i]
            th = L["thickness"].strip()
            th = "substrate" if th.lower() == "auto" else th
            b.setText(f"{i + 1} · {pretty_formula(self.layers.formula(i))} · {th}")

    def _hovered(self, z):
        if z:
            el = E.get(z)
            self.msg.setObjectName("Muted")
            self.msg.setText(element_line(el))
            self.msg.style().unpolish(self.msg)
            self.msg.style().polish(self.msg)
        else:
            self._check()

    def _details(self):
        self.hide()
        self.details.emit()
