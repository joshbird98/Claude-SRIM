"""The setup bar at the top of the window: what goes in, what it goes into, and the answer.

    [ ION ]  at  [ ENERGY ]  into  [ TARGET ]      [ ESTIMATE ]      [ Run ]
    tilt · calculation · ions · fluence           saving to · more settings

The ion and target boxes open the periodic-table pickers; the estimate updates as you
edit (a quick run of a couple of thousand ions); Run does the full calculation.
"""

from __future__ import annotations

import re
import time

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from .. import elements as E
from . import icons
from .periodic import pretty_formula
from .theme import LIGHT, Theme


def _len_nm(a_A) -> str:
    if a_A is None or a_A != a_A:
        return "–"
    nm = a_A / 10.0
    if abs(nm) >= 1000:
        return f"{nm / 1000:.3g} µm"
    if abs(nm) >= 100:
        return f"{nm:.0f} nm"
    return f"{nm:.3g} nm"


class PickTile(QToolButton):
    """A large clickable box: a caption, a big value and a small line. Typing on it opens its picker."""

    typed = Signal(str)

    def __init__(self, caption: str, parent=None):
        super().__init__(parent)
        self.setObjectName("PickTile")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.caption = QLabel(caption.upper(), objectName="Caption")
        self.big = QLabel("", objectName="TileBig")
        self.small = QLabel("", objectName="TileSmall")
        for w in (self.caption, self.big, self.small):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 26, 6)
        lay.setSpacing(0)
        lay.addWidget(self.caption)
        lay.addWidget(self.big)
        lay.addWidget(self.small)
        self.arrow = QLabel("▾", self, objectName="TileArrow")
        self.arrow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Down):
            self.click()
            return
        t = e.text()
        if t and t.isprintable() and not t.isspace():
            self.typed.emit(t)
            return
        super().keyPressEvent(e)

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.arrow.adjustSize()
        self.arrow.move(self.width() - self.arrow.width() - 10, (self.height() - self.arrow.height()) // 2)

    def set_text(self, big: str, small: str, error: bool = False, tip: str = ""):
        self.big.setText(big)
        self.small.setText(small)
        self.small.setObjectName("TileError" if error else "TileSmall")
        self.small.style().unpolish(self.small)
        self.small.style().polish(self.small)
        self.setToolTip(tip)

    def sizeHint(self):  # noqa: N802
        s = super().sizeHint()
        return QSize(max(s.width(), 150), 66)


class AnswerBox(QFrame):
    """The estimate, right next to the question."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Answer")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.caption = QLabel("ESTIMATE", objectName="Caption")
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.big = QLabel("", objectName="AnswerBig")
        self.small = QLabel("", objectName="TileSmall")
        for w in (self.big, self.small):
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(0)
        lay.addWidget(self.caption)
        lay.addWidget(self.big)
        lay.addWidget(self.small)
        self.setFixedHeight(66)
        self.res = None

    def set_status(self, caption: str, big: str = None, small: str = None):
        self.caption.setText(caption)
        if big is not None:
            self.big.setText(big)
        if small is not None:
            self.small.setText(small)

    def show_results(self, res, seconds: float):
        self.res = res
        if getattr(res, "is_molecular", False):
            parts = res.fragment_stats()
            big = "  ·  ".join(f"{f['species']} Rp {_len_nm(f['projected_range_A'])}" for f in parts)
            pairs = res.sibling_stats()
            small = f"ΔRp {_len_nm(parts[0]['straggling_A'])}"
            if pairs:
                k, v = next(iter(pairs.items()))
                small += f" · atoms of a molecule {v['median_nm']:.3g} nm apart ({k})"
            n = f"{res.n_molecules:,} molecules"
        else:
            rs = res.range_stats
            rp = rs["projected"]
            big = f"Rp {_len_nm(rp['mean'])}  ·  ΔRp {_len_nm(rp['std'])}"
            fr = res.fractions
            bits = []
            prof = res.profile("ions")
            if prof.values.size and prof.values.max() > 0:
                bits.append(f"peak {_len_nm(float(res.depth_A[int(prof.values.argmax())]))}")
            bits.append(f"lateral {_len_nm(rs['lateral_projected_range'])}")
            bits.append(f"{fr['backscattered']:.1%} back")
            if fr["transmitted"] > 0.0005:
                bits.append(f"{fr['transmitted']:.1%} through")
            if res.job.simulation.mode != "ions-only":
                bits.append(f"{res.damage()['vacancies_per_ion']:,.0f} vac/ion")
            small = " · ".join(bits)
            n = f"{res.n_ions:,} ions"
        self.set_status(f"ESTIMATE · {n} · {seconds:.2g} s", big, small)


class SetupCard(QFrame):
    run_clicked = Signal()
    stop_clicked = Signal()
    settings_toggled = Signal(bool)
    place_clicked = Signal()
    target_details = Signal()

    def __init__(self, editor, settings, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.editor = editor
        self.settings = settings
        self.theme = theme
        self._ion_picker = None
        self._target_picker = None

        # ---- row 1: the question and the answer
        self.ion = PickTile("Ion")
        self.ion.clicked.connect(lambda: None if just_closed(self._ion_picker) else self.pick_ion())
        self.ion.typed.connect(lambda t: self.pick_ion(typed=t))
        self.ion.setMinimumWidth(150)
        self.energy = editor.energy
        self.energy.setObjectName("BigSpin")
        self.energy.setButtonSymbols(self.energy.ButtonSymbols.NoButtons)  # type, or use the mouse wheel / arrow keys
        self.energy.setMinimumWidth(130)
        self.energy.setFixedHeight(40)
        eb = QWidget()
        el = QVBoxLayout(eb)
        el.setContentsMargins(0, 4, 0, 4)
        el.setSpacing(2)
        el.addWidget(QLabel("ENERGY", objectName="Caption"))
        el.addWidget(self.energy)
        self.target = PickTile("Target")
        self.target.clicked.connect(lambda: None if just_closed(self._target_picker) else self.pick_target())
        self.target.typed.connect(lambda t: self.pick_target(typed=t))
        self.target.setMinimumWidth(200)
        self.answer = AnswerBox()
        self.run_btn = QPushButton("Run", objectName="RunBig")
        self.run_btn.setToolTip("The full calculation with the settings below (F5); saved in the library")
        self.run_btn.clicked.connect(self._run_or_stop)
        self.run_btn.setFixedHeight(48)
        self.run_btn.setMinimumWidth(104)
        self._running = False

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        row1.addWidget(self.ion, 2)
        row1.addWidget(QLabel("at", objectName="Joiner"))
        row1.addWidget(eb, 0)
        row1.addWidget(QLabel("into", objectName="Joiner"))
        row1.addWidget(self.target, 3)
        row1.addSpacing(6)
        row1.addWidget(self.answer, 4)
        row1.addSpacing(4)
        row1.addWidget(self.run_btn, 0, Qt.AlignmentFlag.AlignVCenter)

        # ---- row 2: the usual extras, and where the run goes
        ed = editor
        for w in (ed.angle, ed.mode, ed.ions, ed.fluence):
            w.setObjectName("Compact")
        ed.angle.setFixedWidth(78)
        ed.ions.setFixedWidth(104)
        ed.fluence.setFixedWidth(118)
        self.place = QToolButton(objectName="Place")
        self.place.setCursor(Qt.CursorShape.PointingHandCursor)
        self.place.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.place.setToolTip("Where runs are saved in the library: project › experiment (click to change, add notes)")
        self.place.clicked.connect(self.place_clicked)
        self.more = QToolButton(objectName="Place")
        self.more.setText("More settings")
        self.more.setCheckable(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more.setToolTip("Layers and elements in detail, output files, threads, seed and the physics options (F9)")
        self.more.toggled.connect(self.settings_toggled)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        for label, w, unit in (("Tilt", ed.angle, None), ("Calculation", ed.mode, None), ("Ions", ed.ions, None),
                               ("Fluence", ed.fluence, "ions/cm²")):
            row2.addWidget(QLabel(label, objectName="Muted"))
            row2.addWidget(w)
            if unit:
                row2.addWidget(QLabel(unit, objectName="Muted"))
            row2.addSpacing(10)
        row2.addStretch(1)
        row2.addWidget(self.place)
        row2.addWidget(self.more)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.setSpacing(6)
        lay.addLayout(row1)
        lay.addLayout(row2)

        editor.species.textChanged.connect(self.refresh)
        editor.energy.valueChanged.connect(self.refresh)
        editor.mass.valueChanged.connect(self.refresh)
        editor.layers.changed.connect(self.refresh)
        editor.project.currentTextChanged.connect(self.refresh_place)
        editor.experiment.currentTextChanged.connect(self.refresh_place)
        self.set_theme(theme)
        self.refresh()
        self.refresh_place()

    # ---------------------------------------------------------------- display
    def set_theme(self, theme: Theme):
        self.theme = theme
        self.run_btn.setIcon(icons.stop("#ffffff") if self._running else icons.play("#ffffff"))
        self.place.setIcon(icons.folder(theme.text2))
        self.more.setIcon(icons.gear(theme.text2))
        for p in (self._ion_picker, self._target_picker):
            if p is not None:
                p.set_theme(theme)

    def refresh(self, *_):
        ed = self.editor
        sp = ed.species.text().strip()
        big, small, err = ion_texts(sp, float(ed.energy.value()), float(ed.mass.value()))
        self.ion.set_text(big, small, err, ed.species_info.text())
        tb, ts = ed.layers.summary()
        self.target.set_text(pretty_formula(tb) if "/" not in tb else " / ".join(pretty_formula(x.strip())
                                                                                 for x in tb.split("/")), ts,
                             tip="Click to choose a material, build a formula from the periodic table, or add layers")

    def refresh_place(self, *_):
        p, x = self.editor.library_place()
        self.place.setText(f"{p} › {x}")

    def set_running(self, on: bool):
        self._running = on
        self.run_btn.setText("Stop" if on else "Run")
        self.run_btn.setObjectName("StopBig" if on else "RunBig")
        self.run_btn.style().unpolish(self.run_btn)
        self.run_btn.style().polish(self.run_btn)
        self.run_btn.setIcon(icons.stop("#ffffff") if on else icons.play("#ffffff"))
        self.run_btn.setToolTip("Stop and keep the ions finished so far (Shift+F5)" if on
                                else "The full calculation with the settings below (F5); saved in the library")
        for w in (self.ion, self.target, self.energy, self.editor.angle, self.editor.mode, self.editor.ions,
                  self.editor.fluence, self.place):
            w.setEnabled(not on)

    def _run_or_stop(self):
        (self.stop_clicked if self._running else self.run_clicked).emit()

    # ---------------------------------------------------------------- pickers
    def recent_ions(self) -> list:
        v = self.settings.value("recent_ions", [])
        if isinstance(v, str):
            v = [v]
        return [str(x) for x in (v or [])][:8]

    def remember_ion(self, sp: str):
        rec = [sp] + [x for x in self.recent_ions() if x != sp]
        self.settings.setValue("recent_ions", rec[:8])

    def pick_ion(self, typed: str = None):
        if self._ion_picker is None:
            from .periodic import IonPicker

            self._ion_picker = IonPicker(self.theme, self)
            self._ion_picker.chosen.connect(self._ion_chosen)
        self._ion_picker.open(self.ion, self.editor.species.text().strip(), self.recent_ions(), typed=typed or None)

    def _ion_chosen(self, sp: str):
        self.editor.species.setText(sp)
        self.remember_ion(sp)
        self.energy.setFocus()
        self.energy.selectAll()

    def pick_target(self, typed: str = None):
        if self._target_picker is None:
            from .periodic import TargetPicker

            self._target_picker = TargetPicker(self.editor.layers, self.theme, self)
            self._target_picker.details.connect(self.target_details)
        self._target_picker.open(self.target, typed=typed or None)


def just_closed(picker) -> bool:
    """True for a moment after this pop-up closed. On Windows the click that closes a pop-up also reaches the box
    under the mouse; when that is the box that opened it, the pop-up should stay closed, not open again."""
    return picker is not None and time.monotonic() - picker.hidden_at < 0.3


def ion_texts(sp: str, energy_keV: float, mass: float) -> tuple:
    """(big, small, error) for the ion box."""
    from .. import molecule

    if not sp:
        return "?", "click to choose", True
    try:
        mol = molecule.parse_molecule(sp)
    except KeyError:
        return pretty_formula(sp), "unknown element", True
    if mol is not None:
        parts = molecule.fragments(sp, energy_keV)
        small = " + ".join((f"{f.count} " if f.count > 1 else "") + f"{pretty_formula(f.species)} at {f.energy_keV:.3g}"
                           for f in parts)
        return pretty_formula(sp), small + " keV", False
    try:
        el, m = E.parse_species(sp)
    except Exception:
        return sp, "unknown element", True
    iso = re.search(r"\d+", sp)
    name = el.name.capitalize() + (f"-{iso.group()}" if iso else "")
    if sp in E.HYDROGEN_ALIASES:
        name = "Deuterium" if sp == "D" else "Tritium"
    big = pretty_formula(f"{iso.group()}{el.symbol}") if iso else (sp if sp in E.HYDROGEN_ALIASES else el.symbol)
    return big, f"{name} · {mass if mass > 0 else m:.4g} u", False
