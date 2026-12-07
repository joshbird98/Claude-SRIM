"""The job editor: ion, target layers, simulation settings and output options."""

from __future__ import annotations

import copy
import os
import re

from PySide6.QtCore import QSignalBlocker, QStringListModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QCompleter, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QSpinBox, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .. import elements as E
from ..model import Job, Simulation, parse_length_A
from .materials import MATERIALS
from .widgets import NumberSpin, OptionalNumber, PlaceholderDelegate, Section, fmt_number

HINT = PlaceholderDelegate.HINT

MODES = [
    ("quick", "Quick", "The ion distribution and a Kinchin-Pease damage estimate, in seconds"),
    ("full", "Full cascades", "Follows every recoil, as SRIM's detailed calculation does: damage in full, sputtering"),
    ("monolayer", "Monolayer", "Full cascades with monolayer steps: best for surface sputtering"),
    ("ions-only", "Ions only", "Just where the ions stop (no damage)"),
]

FORMATS = [
    ("report", "HTML report"),
    ("srim", "SRIM-style text files"),
    ("csv", "CSV tables"),
    ("xlsx", "Excel workbook"),
    ("json", "JSON summary"),
    ("hdf5", "HDF5"),
]

ADVANCED = [
    # field, label, kind, choices
    ("stopping", "Electronic stopping", "choice", [("srim13", "SRIM-2013"), ("srim96", "SRIM-96")]),
    ("straggling", "Energy-loss straggling", "choice",
     [("srim", "SRIM (Bohr x charge, clipped)"), ("bohr", "Bohr"), ("chu", "Chu"), ("yang", "Yang"), ("none", "None")]),
    ("flight_path", "Free flight path", "choice",
     [("srim", "SRIM"), ("trim85", "TRIM-85"), ("poisson", "Poisson"), ("monolayer", "Monolayer")]),
    ("tmin_eV", "Minimum energy transfer", "number", (0.001, 1000.0, " eV")),
    ("ion_final_energy_eV", "Final energy of the ion", "number", (0.01, 1e6, " eV")),
    ("depth_bins", "Depth intervals", "int", (10, 100000)),
    ("cascade_model", "Cascade model", "choice", [("srim", "SRIM-2013"), ("lin2023", "Lin et al. 2023 (Ed)")]),
    ("sputter_model", "Sputter model", "choice",
     [("srim", "SRIM-2013"), ("bca", "BCA (full bookkeeping)"), ("displaced", "Displaced atoms only")]),
    ("recoil_final_energy_eV", "Final energy of recoils", "optional", "default"),
    ("replacement_energy_eV", "Replacement energy", "optional", "default"),
    ("nrt_ed", "Ed for Kinchin-Pease", "choice", [("element", "Each element's Ed"), ("average", "Average Ed")]),
    ("max_recoils", "Cascade stack size", "int", (1000, 100_000_000)),
    ("max_sputter_records", "Sputtered atoms recorded", "int", (0, 1_000_000_000)),
]


class JobError(ValueError):
    pass


def friendly_error(err) -> str:
    """Turn a pydantic ValidationError into short readable lines."""
    try:
        errors = err.errors()
    except AttributeError:
        return str(err)
    lines = []
    for e in errors:
        loc = list(e.get("loc", ()))
        where = []
        i = 0
        while i < len(loc):
            k = loc[i]
            if k == "target" and i + 1 < len(loc) and isinstance(loc[i + 1], int):
                where.append(f"layer {loc[i + 1] + 1}")
                i += 2
                continue
            if k == "elements" and i + 1 < len(loc) and isinstance(loc[i + 1], int):
                where.append(f"element {loc[i + 1] + 1}")
                i += 2
                continue
            where.append(str(k).replace("_", " "))
            i += 1
        msg = str(e.get("msg", "")).replace("Value error, ", "")
        lines.append(f"{' › '.join(where)}: {msg}" if where else msg)
    return "\n".join(lines)


# ----------------------------------------------------------------------------- composition helpers
_TOKEN = re.compile(r"\s*(\d+)?([A-Z][a-z]?)(\d*\.?\d*)\s*")


def parse_composition(text: str) -> list:
    """'Al2O3' -> [('Al', 2), ('O', 3)];  '28Si' -> [('Si-28', 1)]."""
    text = text.strip()
    if not text:
        raise ValueError("empty composition")
    out, pos = [], 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ValueError(f"cannot read '{text[pos:]}' in '{text}'")
        a, sym, n = m.groups()
        if not a and sym in E.HYDROGEN_ALIASES:  # D, T
            a, sym = str(E.HYDROGEN_ALIASES[sym]), "H"
        el = E.get(sym)  # KeyError for unknown symbols
        name = el.symbol if not a else f"{el.symbol}-{int(a)}"
        if a:
            E.parse_species(name)
        out.append((name, float(n) if n else 1.0))
        pos = m.end()
    return out


def element_symbol(name: str) -> tuple:
    """('Si', None) for 'Si' or 'silicon'; ('Si', 28) for 'Si-28' / '28Si'."""
    el, _ = E.parse_species(name)
    m = re.search(r"\d+", name)
    return el.symbol, (int(m.group()) if m else None)


def formula_of(elements: list) -> str:
    parts = []
    for e in elements:
        try:
            sym, a = element_symbol(e["element"])
        except Exception:
            parts.append(str(e["element"]))
            continue
        fr = float(e.get("fraction", 1.0))
        n = "" if abs(fr - 1.0) < 1e-12 else (str(int(round(fr))) if abs(fr - round(fr)) < 1e-9 else f"{fr:g}")
        parts.append(f"{a}{sym}{n}" if a else f"{sym}{n}")
    return "".join(parts)


def element_defaults(name: str) -> dict:
    el, mass = E.parse_species(name)
    iso = bool(re.search(r"\d", name))
    return {"mass": mass if iso else el.natural_mass, "Ed": el.default_Ed, "El": el.default_El, "Es": el.default_Es,
            "density": el.density}


def fit_height(table, min_rows=1, max_rows=6):
    """Size a table to its rows (scrolling beyond max_rows)."""
    rows = min(max(table.rowCount(), min_rows), max_rows)
    h = table.horizontalHeader().sizeHint().height() + rows * table.verticalHeader().defaultSectionSize()
    table.setFixedHeight(h + 2 * table.frameWidth() + 2)


# ----------------------------------------------------------------------------- layers
class LayerEditor(QWidget):
    """Table of layers (from the surface down) and the elements of the selected layer."""

    changed = Signal()
    LCOLS = ["Layer", "Thickness", "Density", "Composition"]
    ECOLS = ["Element", "Amount", "Atom %", "Mass", "Ed", "El", "Es"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layers = []
        self._busy = False
        delegate = PlaceholderDelegate(self)

        self.table = QTableWidget(0, len(self.LCOLS))
        self.table.setHorizontalHeaderLabels(self.LCOLS)
        tips = ["Layer name", "e.g. 200 nm, 1.5 um, 5000 A, or 'auto' for the last layer (thick enough to stop the ion)",
                "Mass density in g/cm³ (grey: the element's default)", "Chemical formula, e.g. Si, SiO2, Al2O3, 28Si"]
        for i, t in enumerate(tips):
            self.table.horizontalHeaderItem(i).setToolTip(t)
        self.table.setItemDelegate(delegate)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().setDefaultSectionSize(24)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._layer_edited)
        self.table.itemSelectionChanged.connect(self._selection_changed)

        self.etable = QTableWidget(0, len(self.ECOLS))
        self.etable.setHorizontalHeaderLabels(self.ECOLS)
        etips = ["Element symbol, name or isotope (Si, silicon, Si-28)", "Stoichiometric amount",
                 "Atom fraction (from the amounts)", "Atomic mass in u (grey: default)",
                 "Displacement energy in eV (grey: default)", "Lattice binding energy in eV (grey: default)",
                 "Surface binding energy in eV (grey: default)"]
        for i, t in enumerate(etips):
            self.etable.horizontalHeaderItem(i).setToolTip(t)
        self.etable.setItemDelegate(delegate)
        self.etable.verticalHeader().setVisible(False)
        self.etable.verticalHeader().setDefaultSectionSize(24)
        eh = self.etable.horizontalHeader()
        eh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        eh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.etable.itemChanged.connect(self._element_edited)

        self.add_btn = QPushButton("Add layer")
        self.add_btn.clicked.connect(self.add_layer)
        self.mat_btn = QToolButton()
        self.mat_btn.setText("Material ▾")
        self.mat_btn.setToolTip("Set the selected layer to a common material")
        self.mat_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        groups = {}
        for group, name, formula, dens in MATERIALS:
            if group not in groups:
                groups[group] = menu.addMenu(group)
            d = "default density" if dens is None else f"{dens:g} g/cm³"
            act = groups[group].addAction(f"{name}  ({formula}, {d})")
            act.triggered.connect(lambda _=False, n=name, f=formula, dd=dens: self.set_material(n, f, dd))
        self.mat_btn.setMenu(menu)
        self.del_btn = QPushButton("Remove")
        self.del_btn.clicked.connect(self.remove_layer)
        self.up_btn = QToolButton()
        self.up_btn.setText("▲")
        self.up_btn.setToolTip("Move the layer up (towards the surface)")
        self.up_btn.clicked.connect(lambda: self.move_layer(-1))
        self.down_btn = QToolButton()
        self.down_btn.setText("▼")
        self.down_btn.setToolTip("Move the layer down")
        self.down_btn.clicked.connect(lambda: self.move_layer(1))

        self.el_label = QLabel("Elements", objectName="Muted")
        self.add_el_btn = QPushButton("Add element")
        self.add_el_btn.clicked.connect(self.add_element)
        self.del_el_btn = QPushButton("Remove element")
        self.del_el_btn.clicked.connect(self.remove_element)
        self.gas = QCheckBox("Gas")
        self.gas.setToolTip("Treat this layer as a gas (SRIM's gas-phase stopping)")
        self.gas.toggled.connect(self._options_edited)
        self.cc = NumberSpin(0.01, 100.0, 1.0, 0.01, digits=5)
        self.cc.setToolTip("Compound correction: a multiplier on Bragg's-rule electronic stopping (1 = none)")
        self.cc.valueChanged.connect(self._options_edited)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        for w in (self.add_btn, self.mat_btn, self.del_btn):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(self.up_btn)
        row.addWidget(self.down_btn)
        lay.addLayout(row)
        lay.addWidget(self.el_label)
        lay.addWidget(self.etable)
        row2 = QHBoxLayout()
        row2.addWidget(self.add_el_btn)
        row2.addWidget(self.del_el_btn)
        row2.addStretch(1)
        row2.addWidget(self.gas)
        row2.addWidget(QLabel("Compound corr."))
        row2.addWidget(self.cc)
        lay.addLayout(row2)

    # ------------------------------------------------------------------ data in/out
    def set_layers(self, layers: list):
        self.layers = []
        for L in layers:
            els = L.get("elements", [])
            if isinstance(els, dict):
                els = [{"element": k, "fraction": float(v)} for k, v in els.items()]
            self.layers.append({
                "name": L.get("name", ""),
                "thickness": str(L.get("thickness", "100 nm")) if not isinstance(L.get("thickness"), (int, float))
                else f"{L['thickness']:g} A",
                "density": L.get("density"),
                "elements": [{"element": e.get("element", "Si"), "fraction": float(e.get("fraction", 1.0)),
                              "mass": e.get("mass"), "Ed": e.get("Ed"), "El": e.get("El"), "Es": e.get("Es")}
                             for e in els],
                "phase": L.get("phase", "solid"),
                "compound_correction": float(L.get("compound_correction", 1.0)),
            })
        self._render_layers()
        if self.layers:
            self.table.selectRow(0)
        self._render_elements()
        self.changed.emit()

    def to_list(self) -> list:
        out = []
        for L in self.layers:
            d = {"name": L["name"] or formula_of(L["elements"]), "thickness": L["thickness"].strip()}
            if L["density"] is not None:
                d["density"] = L["density"]
            if L["phase"] != "solid":
                d["phase"] = L["phase"]
            if abs(L["compound_correction"] - 1.0) > 1e-12:
                d["compound_correction"] = L["compound_correction"]
            els = []
            for e in L["elements"]:
                ed = {"element": e["element"], "fraction": e["fraction"]}
                for k in ("mass", "Ed", "El", "Es"):
                    if e.get(k) is not None:
                        ed[k] = e[k]
                els.append(ed)
            d["elements"] = els
            out.append(d)
        return out

    def current(self) -> int:
        r = self.table.currentRow()
        return r if 0 <= r < len(self.layers) else (0 if self.layers else -1)

    def formula(self, i: int) -> str:
        return formula_of(self.layers[i]["elements"]) if 0 <= i < len(self.layers) else ""

    def select(self, i: int):
        if 0 <= i < len(self.layers):
            self.table.selectRow(i)
            self._render_elements()

    def summary(self) -> tuple:
        """(big, small) text for the target box: 'Si', '2.33 g/cm³ · thick enough to stop the ions'."""
        if not self.layers:
            return "No target", "add a layer"
        names = [L["name"] or self.formula(i) for i, L in enumerate(self.layers)]
        if len(self.layers) == 1:
            L = self.layers[0]
            d = L["density"]
            if d is None and len(L["elements"]) == 1:
                try:
                    d = element_defaults(L["elements"][0]["element"])["density"]
                except Exception:
                    d = None
            th = L["thickness"].strip()
            depth = "thick enough to stop the ions" if th.lower() == "auto" else th
            dens = f"{d:.3g} g/cm³" if d else "density needed"
            return names[0], f"{dens} · {depth}"
        tops = [f"{L['thickness'].strip()}" for L in self.layers[:-1]]
        return " / ".join(names), " + ".join(tops) + f" on {names[-1]}"

    def update_layer(self, i: int, formula=None, density=None, thickness=None) -> bool:
        """Change one layer from the target pop-up. density='default' clears it. False if a value is not valid."""
        if not 0 <= i < len(self.layers):
            return False
        L = self.layers[i]
        if formula is not None:
            try:
                parsed = parse_composition(formula)
            except Exception:
                return False
            old_formula = formula_of(L["elements"])
            old = {e["element"]: e for e in L["elements"]}
            old_syms = {self._symbol(e["element"]) for e in L["elements"]}
            L["elements"] = [dict(old.get(name, {"mass": None, "Ed": None, "El": None, "Es": None}), element=name,
                                  fraction=n) for name, n in parsed]
            if not (old_syms & {self._symbol(n) for n, _ in parsed}):
                L["density"] = None  # a different material: its old density no longer applies
            if L["name"] in ("", old_formula, "Diamond") or not (old_syms & {self._symbol(n) for n, _ in parsed}):
                L["name"] = ""
        if density is not None:
            L["density"] = None if density == "default" else float(density)
        if thickness is not None:
            t = thickness.strip()
            if t.lower() == "auto":
                if i != len(self.layers) - 1:
                    return False
            else:
                try:
                    if parse_length_A(t) <= 0:
                        return False
                except ValueError:
                    return False
            L["thickness"] = t
        self._render_layers()
        self._render_elements()
        self.changed.emit()
        return True

    # ------------------------------------------------------------------ rendering
    def _render_layers(self):
        self._busy = True
        try:
            sel = self.current()
            self.table.setRowCount(len(self.layers))
            for r, L in enumerate(self.layers):
                vals = [L["name"], L["thickness"], "" if L["density"] is None else fmt_number(L["density"], 6),
                        formula_of(L["elements"])]
                for c, v in enumerate(vals):
                    it = self.table.item(r, c)
                    if it is None:
                        it = QTableWidgetItem()
                        self.table.setItem(r, c, it)
                    it.setText(v)
                self._decorate_layer(r)
            if 0 <= sel < len(self.layers):
                self.table.selectRow(sel)
            fit_height(self.table, 2, 6)
        finally:
            self._busy = False

    def _decorate_layer(self, r):
        L = self.layers[r]
        bad = QBrush(QColor("#d03b3b"))
        normal = QBrush()
        name_it, th_it, de_it, co_it = (self.table.item(r, c) for c in range(4))
        name_it.setData(HINT, formula_of(L["elements"]))
        # thickness
        ok, tip = True, ""
        t = L["thickness"].strip()
        if t.lower() == "auto":
            if r != len(self.layers) - 1:
                ok, tip = False, "Only the last layer can be 'auto'"
            else:
                tip = "Thick enough to stop the ion (3x its path length), worked out for each run"
        else:
            try:
                if parse_length_A(t) <= 0:
                    ok, tip = False, "Thickness must be positive"
            except ValueError as e:
                ok, tip = False, str(e)
        th_it.setForeground(normal if ok else bad)
        th_it.setToolTip(tip)
        # density
        els = L["elements"]
        if L["density"] is None:
            if len(els) == 1:
                try:
                    de_it.setData(HINT, fmt_number(element_defaults(els[0]["element"])["density"], 5))
                    de_it.setToolTip("Default density of the element (SRIM's value). Type a value to change it.")
                except Exception:
                    de_it.setData(HINT, "")
            else:
                de_it.setData(HINT, "!required")
                de_it.setToolTip("Compounds need a density")
        else:
            de_it.setData(HINT, "")
            de_it.setToolTip("")
        # composition
        try:
            for e in els:
                E.parse_species(e["element"])
            co_ok = bool(els)
        except Exception:
            co_ok = False
        co_it.setForeground(normal if co_ok else bad)

    def _render_elements(self):
        self._busy = True
        try:
            r = self.current()
            if r < 0:
                self.etable.setRowCount(0)
                self.el_label.setText("Elements")
                return
            L = self.layers[r]
            self.el_label.setText(f"Elements of layer {r + 1} ({L['name'] or formula_of(L['elements'])})")
            els = L["elements"]
            tot = sum(e["fraction"] for e in els) or 1.0
            self.etable.setRowCount(len(els))
            for i, e in enumerate(els):
                try:
                    dflt = element_defaults(e["element"])
                except Exception:
                    dflt = {}
                vals = [e["element"], fmt_number(e["fraction"], 6), f"{100 * e['fraction'] / tot:.4g}"]
                vals += ["" if e.get(k) is None else fmt_number(e[k], 6) for k in ("mass", "Ed", "El", "Es")]
                for c, v in enumerate(vals):
                    it = self.etable.item(i, c)
                    if it is None:
                        it = QTableWidgetItem()
                        self.etable.setItem(i, c, it)
                    it.setText(v)
                    if c == 2:
                        it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        it.setForeground(QBrush(QColor("#888888")))
                    if c >= 3:
                        key = ("mass", "Ed", "El", "Es")[c - 3]
                        it.setData(HINT, fmt_number(dflt.get(key), 5) if dflt else "")
                ok = bool(dflt)
                self.etable.item(i, 0).setForeground(QBrush() if ok else QBrush(QColor("#d03b3b")))
                self.etable.item(i, 0).setToolTip("" if ok else "Unknown element or isotope")
            with QSignalBlocker(self.gas), QSignalBlocker(self.cc):
                self.gas.setChecked(L["phase"] == "gas")
                self.cc.setValue(L["compound_correction"])
            fit_height(self.etable, 1, 6)
        finally:
            self._busy = False

    # ------------------------------------------------------------------ edits
    def _layer_edited(self, item):
        if self._busy:
            return
        r, c = item.row(), item.column()
        L = self.layers[r]
        text = item.text().strip()
        if c == 0:
            L["name"] = text
        elif c == 1:
            L["thickness"] = text
        elif c == 2:
            if not text:
                L["density"] = None
            else:
                try:
                    L["density"] = float(text.replace(",", "."))
                except ValueError:
                    pass
        elif c == 3:
            try:
                parsed = parse_composition(text)
            except Exception:
                self._render_layers()
                self._busy = True
                try:
                    it = self.table.item(r, 3)
                    it.setText(text)
                    it.setForeground(QBrush(QColor("#d03b3b")))
                    it.setToolTip("Cannot read this formula. Use e.g. Si, SiO2, Al2O3 or 28Si.")
                finally:
                    self._busy = False
                return
            old_formula = formula_of(L["elements"])
            old = {e["element"]: e for e in L["elements"]}
            old_syms = {self._symbol(e["element"]) for e in L["elements"]}
            new_syms = {self._symbol(name) for name, _ in parsed}
            L["elements"] = [dict(old.get(name, {"mass": None, "Ed": None, "El": None, "Es": None}), element=name,
                                  fraction=n) for name, n in parsed]
            if not (old_syms & new_syms):
                # a different material: its old name and density no longer apply
                L["name"] = ""
                L["density"] = None
            elif L["name"] == old_formula:
                L["name"] = ""
        self._render_layers()
        self._render_elements()
        self.changed.emit()

    def _element_edited(self, item):
        if self._busy:
            return
        r = self.current()
        if r < 0:
            return
        L = self.layers[r]
        i, c = item.row(), item.column()
        e = L["elements"][i]
        text = item.text().strip()
        if c == 0:
            e["element"] = text
        elif c == 1:
            try:
                v = float(text)
                if v > 0:
                    e["fraction"] = v
            except ValueError:
                pass
        elif c >= 3:
            key = ("mass", "Ed", "El", "Es")[c - 3]
            if not text:
                e[key] = None
            else:
                try:
                    e[key] = float(text)
                except ValueError:
                    pass
        self._render_layers()
        self._render_elements()
        self.changed.emit()

    def _options_edited(self, *_):
        if self._busy:
            return
        r = self.current()
        if r < 0:
            return
        self.layers[r]["phase"] = "gas" if self.gas.isChecked() else "solid"
        self.layers[r]["compound_correction"] = float(self.cc.value())
        self.changed.emit()

    def _selection_changed(self):
        if not self._busy:
            self._render_elements()

    # ------------------------------------------------------------------ buttons
    def add_layer(self, above=False):
        """A new layer below the selected one (above it if it is the 'auto' substrate, or with above=True).

        With above=True (the target pop-up's '+ Layer on top') the new layer is a 10 nm screen oxide,
        the commonest cap; otherwise 100 nm of Si as before.
        """
        r = self.current()
        new = {"name": "", "thickness": "100 nm", "density": None,
               "elements": [{"element": "Si", "fraction": 1.0, "mass": None, "Ed": None, "El": None, "Es": None}],
               "phase": "solid", "compound_correction": 1.0}
        if above:
            new.update(thickness="10 nm", density=2.20, elements=[
                {"element": "Si", "fraction": 1.0, "mass": None, "Ed": None, "El": None, "Es": None},
                {"element": "O", "fraction": 2.0, "mass": None, "Ed": None, "El": None, "Es": None}])
            pos = max(r, 0)
            self.layers.insert(pos, new)
        elif r >= 0 and self.layers[r]["thickness"].strip().lower() == "auto" and r == len(self.layers) - 1:
            # a new layer goes above an 'auto' substrate
            self.layers.insert(r, new)
            pos = r
        else:
            self.layers.insert(r + 1, new)
            pos = r + 1
        if above:
            pos = max(r, 0)
        self._render_layers()
        self.table.selectRow(pos)
        self._render_elements()
        self.changed.emit()

    def set_material(self, name, formula, density):
        r = self.current()
        if r < 0:
            self.add_layer()
            r = self.current()
        L = self.layers[r]
        L["elements"] = [{"element": n, "fraction": f, "mass": None, "Ed": None, "El": None, "Es": None}
                         for n, f in parse_composition(formula)]
        L["density"] = density
        L["name"] = formula if formula != "C" else "Diamond"
        self._render_layers()
        self._render_elements()
        self.changed.emit()

    def remove_layer(self):
        r = self.current()
        if r < 0 or len(self.layers) <= 1:
            return
        del self.layers[r]
        self._render_layers()
        self.table.selectRow(min(r, len(self.layers) - 1))
        self._render_elements()
        self.changed.emit()

    def move_layer(self, d):
        r = self.current()
        j = r + d
        if r < 0 or not 0 <= j < len(self.layers):
            return
        self.layers[r], self.layers[j] = self.layers[j], self.layers[r]
        self._render_layers()
        self.table.selectRow(j)
        self._render_elements()
        self.changed.emit()

    def add_element(self):
        r = self.current()
        if r < 0:
            return
        used = {element_symbol(e["element"])[0] for e in self.layers[r]["elements"] if self._known(e["element"])}
        sym = next((s for s in ("O", "N", "C", "H", "Si") if s not in used), "H")
        self.layers[r]["elements"].append({"element": sym, "fraction": 1.0, "mass": None, "Ed": None, "El": None,
                                           "Es": None})
        self._render_layers()
        self._render_elements()
        self.etable.setCurrentCell(self.etable.rowCount() - 1, 0)
        self.etable.editItem(self.etable.item(self.etable.rowCount() - 1, 0))
        self.changed.emit()

    def remove_element(self):
        r = self.current()
        i = self.etable.currentRow()
        if r < 0 or not 0 <= i < len(self.layers[r]["elements"]) or len(self.layers[r]["elements"]) <= 1:
            return
        del self.layers[r]["elements"][i]
        self._render_layers()
        self._render_elements()
        self.changed.emit()

    @staticmethod
    def _symbol(name):
        try:
            return element_symbol(name)[0]
        except Exception:
            return name

    @staticmethod
    def _known(name):
        try:
            E.parse_species(name)
            return True
        except Exception:
            return False


# ----------------------------------------------------------------------------- the whole job
class JobEditor(QWidget):
    """Everything that defines a run. ``to_dict()`` gives the job as a job-file dict."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._extra_sim = {}
        self._extra_top = {}
        self._loading = False

        # ---- ion
        self.title = QLineEdit()
        self.title.setPlaceholderText("automatic, e.g. 'B 50 keV -> Si'")
        self.species = QLineEdit("B")
        self.species.setToolTip("Element symbol, name or isotope (B, boron, Si-28, 28Si), or a molecule (N2, 13CO2, "
                                "BF2, CN2): the molecule splits at the surface and each atom gets its share of the "
                                "energy by mass")
        words = [e.symbol for e in E.all_elements()] + [e.name.capitalize() for e in E.all_elements()]
        comp = QCompleter(QStringListModel(words, self), self)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.species.setCompleter(comp)
        self.species_info = QLabel("", objectName="Muted")
        self.mass = NumberSpin(0.0, 400.0, 0.0, 0.1, " u", digits=7)
        self.mass.setSpecialValueText("default")
        self.mass.setToolTip("Ion mass; 'default' uses the most abundant isotope (or the isotope you name)")
        self.energy = NumberSpin(0.001, 1e7, 50.0, 1.0, " keV", digits=7)
        self.angle = NumberSpin(0.0, 89.99, 0.0, 1.0, " °", digits=5)
        self.angle.setToolTip("Tilt: the angle of incidence from the surface normal (7° is the usual tilt against "
                              "channelling; STRATA's targets are amorphous, so it only changes the geometry)")
        self.species.hide()  # the ion box in the setup bar edits it
        ion_box = QGroupBox("Ion")
        f = QFormLayout(ion_box)
        f.addRow(self.species_info)
        f.addRow("Mass", self.mass)

        # ---- target
        self.layers = LayerEditor()
        tgt_box = QGroupBox("Target layers, from the surface down")
        tl = QVBoxLayout(tgt_box)
        tl.addWidget(self.layers)

        # ---- simulation
        self.mode = QComboBox()
        for i, (v, label, tip) in enumerate(MODES):
            self.mode.addItem(label, v)
            self.mode.setItemData(i, tip, Qt.ItemDataRole.ToolTipRole)
        self.mode.setToolTip("Quick: ion distribution + Kinchin-Pease damage, in seconds. Full cascades: every recoil, "
                             "as SRIM's detailed calculation. Monolayer: for sputtering. Ions only: no damage.")
        self.ions = QSpinBox()
        self.ions.setRange(1, 2_000_000_000)
        self.ions.setValue(10000)
        self.ions.setSingleStep(1000)
        self.ions.setGroupSeparatorShown(True)
        self.ions.setAccelerated(True)
        self.threads = QSpinBox()
        n = os.cpu_count() or 1
        self.threads.setRange(0, max(n, 1) * 4)
        self.threads.setSpecialValueText(f"all ({n})")
        self.threads.setToolTip("CPU threads to use (0 = all)")
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_147_483_647)
        self.seed.setValue(1)
        self.seed.setToolTip("Random seed: the same seed and settings give the same result")

        self.adv = {}
        adv_w = QWidget()
        af = QFormLayout(adv_w)
        af.setContentsMargins(0, 0, 0, 0)
        defaults = Simulation()
        for field, label, kind, extra in ADVANCED:
            if kind == "choice":
                w = QComboBox()
                for v, lab in extra:
                    w.addItem(lab, v)
                w.setCurrentIndex(max(w.findData(getattr(defaults, field)), 0))
                w.currentIndexChanged.connect(self._emit)
            elif kind == "number":
                w = NumberSpin(extra[0], extra[1], getattr(defaults, field), 0.1, extra[2])
                w.valueChanged.connect(self._emit)
            elif kind == "int":
                w = QSpinBox()
                w.setRange(*extra)
                w.setValue(getattr(defaults, field))
                w.setGroupSeparatorShown(True)
                w.valueChanged.connect(self._emit)
            else:
                w = OptionalNumber(extra, minimum=0)
                w.valueChanged.connect(self._emit)
            desc = Simulation.model_fields[field].description
            if desc:
                w.setToolTip(desc)
            af.addRow(label, w)
            self.adv[field] = (kind, w)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self.reset_advanced)
        af.addRow("", reset)
        self.adv_section = Section("Advanced physics settings", adv_w)

        sim_box = QGroupBox("Calculation")
        sl = QVBoxLayout(sim_box)
        sf = QFormLayout()
        g = QHBoxLayout()
        g.addWidget(self.threads, 1)
        g.addWidget(QLabel("Seed"))
        g.addWidget(self.seed, 1)
        sf.addRow("Threads", g)
        sl.addLayout(sf)
        sl.addWidget(self.adv_section)

        # ---- output
        self.fluence = OptionalNumber("optional, e.g. 1e15", minimum=0)
        self.fluence.setToolTip("Ions (or molecules) per cm²: gives concentrations in atoms/cm³ and dpa")
        self.formats = {}
        fg = QGridLayout()
        fg.setContentsMargins(0, 0, 0, 0)
        for i, (key, label) in enumerate(FORMATS):
            cb = QCheckBox(label)
            cb.setChecked(key in ("report", "srim", "csv", "xlsx", "json"))
            cb.toggled.connect(self._emit)
            fg.addWidget(cb, i // 2, i % 2)
            self.formats[key] = cb
        from importlib.util import find_spec  # is it installed? (without the time it takes to import it)

        if find_spec("xlsxwriter") is None:
            self.formats["xlsx"].setChecked(False)
            self.formats["xlsx"].setEnabled(False)
            self.formats["xlsx"].setToolTip("Needs the xlsxwriter package: pip install xlsxwriter")
        if find_spec("h5py") is None:
            self.formats["hdf5"].setEnabled(False)
            self.formats["hdf5"].setToolTip("Needs the h5py package: pip install h5py")
        self.autosave = QCheckBox("Save every run in the library")
        self.autosave.setChecked(True)
        self.autosave.setToolTip("Each run is filed under its project and experiment, in a folder named after the date "
                                 "and the run; nothing is overwritten")

        # ---- where the run belongs (the library)
        self.project = QComboBox()
        self.project.setEditable(True)
        self.project.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.project.setToolTip("The project this run belongs to; type a new name to start a project")
        self.experiment = QComboBox()
        self.experiment.setEditable(True)
        self.experiment.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.experiment.setToolTip("The experiment within the project; type a new name to start one")
        self._choices = {}
        self.project.currentTextChanged.connect(self._project_changed)
        self.project.lineEdit().setPlaceholderText("Unsorted")
        self.experiment.lineEdit().setPlaceholderText("General")
        self.notes = QPlainTextEdit()
        self.notes.setPlaceholderText("What is this run for? e.g. 'match the SIMS profile of sample S12'")
        self.notes.setFixedHeight(54)
        self.notes.setTabChangesFocus(True)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("optional, separated by commas")
        self.save_box = QGroupBox("Saving in the library")
        tf = QFormLayout(self.save_box)
        tf.addRow("Project", self.project)
        tf.addRow("Experiment", self.experiment)
        tf.addRow("Title", self.title)
        tf.addRow("Notes", self.notes)
        tf.addRow("Tags", self.tags)
        tf.addRow("", self.autosave)
        tf.addRow("Files", fg)
        self.target_box = tgt_box

        # The setup bar shows the ion, energy, tilt, calculation, ions and fluence; this panel
        # ("More settings") holds the rest.
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 8)
        lay.setSpacing(4)
        for w in (tgt_box, self.save_box, ion_box, sim_box):
            lay.addWidget(w)
        lay.addStretch(1)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)

        # signals
        self.species.textChanged.connect(self._species_changed)
        for w in (self.title, self.species):
            w.textChanged.connect(self._emit)
        for w in (self.mass, self.energy, self.angle):
            w.valueChanged.connect(self._emit)
        self.mass.valueChanged.connect(self._species_changed)
        self.energy.valueChanged.connect(self._species_changed)
        self.mode.currentIndexChanged.connect(self._emit)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        for w in (self.ions, self.threads, self.seed):
            w.valueChanged.connect(self._emit)
        self.fluence.valueChanged.connect(self._emit)
        self.autosave.toggled.connect(self._emit)
        for w in (self.project, self.experiment):
            w.currentTextChanged.connect(self._emit)
        self.notes.textChanged.connect(self._emit)
        self.tags.textChanged.connect(self._emit)
        self.layers.changed.connect(self._emit)
        self.set_dict(default_job_dict())

    @staticmethod
    def _with_unit(w, unit):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(w, 1)
        h.addWidget(QLabel(unit, objectName="Muted"))
        return box

    def _emit(self, *_):
        if not self._loading:
            self.changed.emit()

    # ------------------------------------------------------------------ library
    def set_library_choices(self, choices: dict):
        """{project: [experiments]} from the library, for the two menus."""
        self._choices = dict(choices)
        p, x = self.project.currentText(), self.experiment.currentText()
        with QSignalBlocker(self.project):
            self.project.clear()
            self.project.addItems(sorted(self._choices, key=str.lower) or ["Unsorted"])
            self.project.setCurrentText(p or "Unsorted")
        self._project_changed()
        if x:
            self.experiment.setCurrentText(x)

    def _project_changed(self, *_):
        x = self.experiment.currentText()
        exps = self._choices.get(self.project.currentText(), [])
        with QSignalBlocker(self.experiment):
            self.experiment.clear()
            self.experiment.addItems(exps or ["General"])
            self.experiment.setCurrentText(x if x in exps or not exps else exps[0])

    def library_place(self) -> tuple:
        return (self.project.currentText().strip() or "Unsorted", self.experiment.currentText().strip() or "General")

    def run_label(self):
        return self.title.text().strip() or None

    def run_notes(self) -> str:
        return self.notes.toPlainText().strip()

    def run_tags(self) -> list:
        return [t.strip() for t in self.tags.text().split(",") if t.strip()]

    def _species_changed(self, *_):
        t = self.species.text().strip()
        from .. import molecule as _mol

        try:
            mol = _mol.parse_molecule(t)
        except KeyError as e:
            mol = None
            self.species_info.setObjectName("Error")
            self.species_info.setText(f"Unknown element or isotope in the formula ({e.args[0] if e.args else ''})")
            self.species_info.style().unpolish(self.species_info)
            self.species_info.style().polish(self.species_info)
            return
        self.mass.setEnabled(mol is None)
        if mol is not None:
            self.species_info.setObjectName("Muted")
            self.species_info.setText("Molecule: " + _mol.describe(t, float(self.energy.value())))
            self.species_info.style().unpolish(self.species_info)
            self.species_info.style().polish(self.species_info)
            return
        try:
            el, mass = E.parse_species(t)
        except Exception:
            self.species_info.setObjectName("Error")
            self.species_info.setText("Unknown element or isotope" if t else "Type an element, e.g. B or Si-28")
        else:
            iso = re.search(r"\d+", t)
            name = el.name.capitalize() + (f"-{iso.group()}" if iso else "")
            m = self.mass.value()
            if m > 0:
                txt = f"{name} (Z = {el.Z}), mass set to {m:g} u"
            else:
                txt = f"{name} (Z = {el.Z}), {mass:.3f} u" + ("" if iso else ", most abundant isotope")
            self.species_info.setObjectName("Muted")
            self.species_info.setText(txt)
        self.species_info.style().unpolish(self.species_info)
        self.species_info.style().polish(self.species_info)

    def _mode_changed(self, *_):
        cascade = self.mode.currentData() in ("full", "monolayer")
        for field in ("cascade_model", "sputter_model", "recoil_final_energy_eV", "replacement_energy_eV"):
            self.adv[field][1].setEnabled(cascade)

    def reset_advanced(self):
        d = Simulation()
        self._loading = True
        try:
            for field, (kind, w) in self.adv.items():
                self._set_adv(kind, w, getattr(d, field))
        finally:
            self._loading = False
        self.changed.emit()

    @staticmethod
    def _set_adv(kind, w, v):
        if kind == "choice":
            i = w.findData(v)
            w.setCurrentIndex(max(i, 0))
        elif kind in ("number", "int"):
            w.setValue(v)
        else:
            w.set_value(v)

    # ------------------------------------------------------------------ dict in/out
    def set_dict(self, d: dict):
        d = copy.deepcopy(d)
        self._loading = True
        try:
            known = ("title", "notes", "tags", "ion", "target", "simulation", "output", "sweep")
            self._extra_top = {k: v for k, v in d.items() if k not in known}
            self.title.setText(d.get("title", "") or "")
            self.notes.setPlainText(d.get("notes", "") or "")
            self.tags.setText(", ".join(d.get("tags", []) or []))
            ion = d.get("ion", {})
            self.species.setText(str(ion.get("species", "B")))
            self.energy.setValue(float(ion.get("energy_keV", 50)))
            self.angle.setValue(float(ion.get("angle_deg", 0)))
            self.mass.setValue(float(ion.get("mass") or 0))
            tgt = d.get("target", [])
            if isinstance(tgt, dict):
                tgt = tgt.get("layers", [])
            self.layers.set_layers(tgt or default_job_dict()["target"])
            sim = dict(d.get("simulation", {}))
            defaults = Simulation()
            self.mode.setCurrentIndex(max(self.mode.findData(sim.pop("mode", "quick")), 0))
            self.ions.setValue(int(sim.pop("ions", 10000)))
            self.seed.setValue(int(sim.pop("seed", 1)))
            self.threads.setValue(int(sim.pop("threads", 0)))
            for field, (kind, w) in self.adv.items():
                self._set_adv(kind, w, sim.pop(field, getattr(defaults, field)))
            self._extra_sim = sim
            out = d.get("output", {})
            self.fluence.set_value(out.get("fluence_cm2"))
            fmts = out.get("formats")
            if fmts:
                for k, cb in self.formats.items():
                    cb.setChecked(k in fmts and cb.isEnabled())
            if out.get("project"):
                self.project.setCurrentText(out["project"])
                self._project_changed()
            if out.get("experiment"):
                self.experiment.setCurrentText(out["experiment"])
            self._extra_out = {k: v for k, v in out.items() if k not in ("formats", "fluence_cm2", "project", "experiment")}
            self._mode_changed()
            self._species_changed()
        finally:
            self._loading = False

    def to_dict(self) -> dict:
        d = {}
        if self.title.text().strip():
            d["title"] = self.title.text().strip()
        if self.run_notes():
            d["notes"] = self.run_notes()
        if self.run_tags():
            d["tags"] = self.run_tags()
        ion = {"species": self.species.text().strip(), "energy_keV": float(self.energy.value())}
        if self.angle.value():
            ion["angle_deg"] = float(self.angle.value())
        if self.mass.value() > 0 and self.mass.isEnabled():
            ion["mass"] = float(self.mass.value())
        d["ion"] = ion
        d["target"] = self.layers.to_list()
        sim = {"mode": self.mode.currentData(), "ions": int(self.ions.value()), "seed": int(self.seed.value())}
        if self.threads.value():
            sim["threads"] = int(self.threads.value())
        defaults = Simulation()
        for field, (kind, w) in self.adv.items():
            if kind == "choice":
                v = w.currentData()
            elif kind == "number":
                v = float(w.value())
            elif kind == "int":
                v = int(w.value())
            else:
                try:
                    v = w.value()
                except ValueError:
                    v = None
            if v != getattr(defaults, field):
                sim[field] = v
        sim.update(self._extra_sim)
        d["simulation"] = sim
        out = {"formats": self.selected_formats()}
        try:
            fl = self.fluence.value()
        except ValueError:
            fl = None
        if fl:
            out["fluence_cm2"] = fl
        out["project"], out["experiment"] = self.library_place()
        out.update(getattr(self, "_extra_out", {}))
        d["output"] = out
        d.update(self._extra_top)
        return d

    def selected_formats(self) -> list:
        return [k for k, cb in self.formats.items() if cb.isChecked()]

    def fluence_value(self):
        try:
            return self.fluence.value()
        except ValueError:
            return None

    def job(self) -> Job:
        """The validated job; raises JobError with a readable message."""
        if not self.fluence.ok():
            raise JobError("Fluence: not a number")
        for field, (kind, w) in self.adv.items():
            if kind == "optional" and not w.ok():
                raise JobError(f"{field.replace('_', ' ')}: not a number")
        from .. import molecule as _mol

        sp = self.species.text().strip()
        try:
            if not _mol.is_molecule(sp):
                E.parse_species(sp)
        except Exception:
            raise JobError(f"Ion: unknown element, isotope or molecule '{sp}'")
        try:
            return Job.model_validate(copy.deepcopy(self.to_dict()))
        except Exception as e:  # pydantic.ValidationError or ValueError
            raise JobError(friendly_error(e))


def default_job_dict() -> dict:
    return {
        "ion": {"species": "B", "energy_keV": 50.0},
        "target": [{"name": "Si", "thickness": "auto", "elements": [{"element": "Si", "fraction": 1.0}]}],
        "simulation": {"mode": "quick", "ions": 10000, "seed": 1},
        "output": {"formats": ["report", "srim", "csv", "xlsx", "json"]},
    }
