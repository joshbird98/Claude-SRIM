"""Stopping-power calculator (like SRIM's SR Module) for the ion and layers in the setup bar."""

from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from .. import elements as E
from .plots import Chart
from .theme import LIGHT, Theme
from .widgets import NumberSpin

UNITS = [
    ("eV/(1e15 atoms/cm²)", "eV / (10¹⁵ atoms/cm²)"),
    ("keV/um", "keV/µm"),
    ("MeV cm2/mg", "MeV·cm²/mg"),
    ("eV/A", "eV/Å"),
]


class StoppingTab(QWidget):
    def __init__(self, theme: Theme = LIGHT, parent=None):
        super().__init__(parent)
        self.theme = theme
        self.job_dict = None
        self.ion_label = QLabel("", objectName="Muted")
        self.layer = QComboBox()
        self.layer.currentIndexChanged.connect(self.refresh)
        self.emin = NumberSpin(0.001, 1e7, 1.0, 1.0, " keV")
        self.emax = NumberSpin(0.01, 1e8, 10000.0, 100.0, " keV")
        self.points = QSpinBox()
        self.points.setRange(5, 500)
        self.points.setValue(60)
        self.unit = QComboBox()
        for k, label in UNITS:
            self.unit.addItem(label, k)
        for w in (self.emin, self.emax, self.points):
            w.valueChanged.connect(self.refresh)
        self.unit.currentIndexChanged.connect(self.refresh)
        self.note = QLabel("", objectName="Muted")
        self.note.setWordWrap(True)
        self.chart = Chart(theme, height=300)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Ion"))
        r1.addWidget(self.ion_label, 1)
        r1.addWidget(QLabel("in"))
        r1.addWidget(self.layer, 1)
        lay.addLayout(r1)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("From"))
        r2.addWidget(self.emin)
        r2.addWidget(QLabel("to"))
        r2.addWidget(self.emax)
        r2.addWidget(QLabel("Points"))
        r2.addWidget(self.points)
        r2.addSpacing(12)
        r2.addWidget(QLabel("Units"))
        r2.addWidget(self.unit, 1)
        lay.addLayout(r2)
        lay.addWidget(self.chart, 1)
        lay.addWidget(self.note)

    def set_theme(self, theme):
        self.theme = theme
        self.chart.set_theme(theme)

    def set_job(self, d: dict):
        """Take the ion and layers from the job editor's dict."""
        self.job_dict = d
        cur = self.layer.currentIndex()
        self.layer.blockSignals(True)
        self.layer.clear()
        for i, L in enumerate(d.get("target", [])):
            self.layer.addItem(f"Layer {i + 1}: {L.get('name') or ''}", i)
        self.layer.setCurrentIndex(cur if 0 <= cur < self.layer.count() else 0)
        self.layer.blockSignals(False)
        self.refresh()

    def refresh(self, *_):
        from ..physics import stopping as S

        d = self.job_dict
        if not d or not self.isVisible():
            return
        try:
            ion = d["ion"]
            from .. import molecule as _mol
            from ..model import check_ion_name, clean_ion_name

            species = clean_ion_name(ion["species"])  # 'proton', ' N 2 ' and so on, as in a run
            check_ion_name(species)
            if _mol.is_molecule(species):
                f0 = _mol.parse_molecule(species)[0]
                el, m1 = E.get(f0.symbol), f0.mass
            else:
                el, m1 = E.parse_species(species)
                if ion.get("mass"):
                    m1 = float(ion["mass"])
            L = d["target"][max(self.layer.currentIndex(), 0)]
            els = L["elements"]
            names = [e["element"] for e in els]
            res = [E.parse_species(n) for n in names]
            z2s = [r[0].Z for r in res]
            m2s = [e.get("mass") or (r[1] if any(ch.isdigit() for ch in n) else r[0].natural_mass)
                   for e, r, n in zip(els, res, names)]
            fr = np.array([float(e.get("fraction", 1.0)) for e in els])
            fr /= fr.sum()
            dens = L.get("density") or (res[0][0].density if len(res) == 1 else None)
            model = d.get("simulation", {}).get("stopping", "srim13")
            corr = float(L.get("compound_correction", 1.0))
        except Exception as e:
            self.note.setText(f"Cannot work out the stopping: {e}")
            self.chart.clear()
            return
        self.ion_label.setText(f"{el.symbol} ({m1:.3f} u)")
        lo, hi = sorted((self.emin.value(), self.emax.value()))
        Eg = np.geomspace(lo, max(hi, lo * 1.01), self.points.value()) * 1000.0
        se = S.bragg_xs(el.Z, m1, z2s, fr, Eg, model, corr)  # eV / (1e15 atoms/cm2)
        sn = sum(f * S.nuclear_xs(el.Z, m1, z, m, Eg) for f, z, m in zip(fr, z2s, m2s))
        unit = self.unit.currentData()
        mbar = float(np.dot(fr, m2s))
        if unit != "eV/(1e15 atoms/cm²)" and not dens:
            self.note.setText("This layer has no density, so only eV/(10¹⁵ atoms/cm²) is available.")
            unit = "eV/(1e15 atoms/cm²)"
        # atoms per cubic Angstrom; 1e15 atoms/cm2 = 1 atom per 10 square Angstrom
        N = dens * 0.60221408 / mbar if dens else None
        if unit == "keV/um":
            k, ylab = 100.0 * N, "Stopping, keV/µm"
        elif unit == "MeV cm2/mg":
            k, ylab = 0.60221408 / mbar, "Stopping, MeV·cm²/mg"
        elif unit == "eV/A":
            k, ylab = 10.0 * N, "Stopping, eV/Å"
        else:
            k, ylab = 1.0, "Stopping, eV / (10¹⁵ atoms/cm²)"
        t = self.theme
        series = [
            {"name": "Electronic", "x": Eg / 1000.0, "y": se * k, "color": t.cat_color(0)},
            {"name": "Nuclear", "x": Eg / 1000.0, "y": sn * k, "color": t.cat_color(1)},
            {"name": "Total", "x": Eg / 1000.0, "y": (se + sn) * k, "color": t.cat_color(2)},
        ]
        target = L.get("name") or "".join(names)
        self.chart.set_data(series, "Ion energy (keV)", ylab, f"Stopping of {el.symbol} in {target}",
                            f"{'SRIM-2013' if model == 'srim13' else 'SRIM-96'} electronic stopping (Bragg's rule for "
                            "compounds), ZBL nuclear stopping", logx=True, logy=True)
        if dens:
            self.note.setText(f"Density {dens:g} g/cm³. Electronic stopping comes from the SRIM tables down to "
                              "1 keV/u and falls as the square root of the energy below that, as in SRIM-2013.")

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        self.refresh()
