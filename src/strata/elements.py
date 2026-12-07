"""Periodic-table data used by STRATA.

Masses, default densities and heats of sublimation follow SRIM's element table
(SRIM-96 ``scoef.95a``), so that STRATA's defaults match SRIM's. Isotope data
come from the `periodictable` package (NIST).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources

# SRIM-style default displacement energies [eV] where they differ from 25 eV.
_ED_DEFAULTS = {"H": 10.0, "He": 5.0, "C": 28.0, "N": 28.0, "O": 28.0, "Si": 15.0, "Ge": 15.0,
                "Ne": 5.0, "Ar": 5.0, "Kr": 5.0, "Xe": 5.0, "Rn": 5.0}
# Default lattice binding energies [eV] where they differ from 3 eV.
_EL_DEFAULTS = {"Si": 2.0, "Ge": 2.0, "He": 1.0, "Ne": 1.0, "Ar": 1.0, "Kr": 1.0, "Xe": 1.0, "Rn": 1.0}


@dataclass(frozen=True)
class Element:
    Z: int
    symbol: str
    name: str
    mai_mass: float  # mass of the most abundant isotope [amu] (SRIM's default ion mass)
    natural_mass: float  # standard atomic weight [amu] (SRIM's default target mass)
    density: float  # SRIM default density [g/cm3]
    fermi_velocity: float
    heat_of_sublimation: float  # [eV]
    isotopes: tuple = field(default_factory=tuple)

    @property
    def default_Ed(self) -> float:
        return _ED_DEFAULTS.get(self.symbol, 25.0)

    @property
    def default_El(self) -> float:
        return _EL_DEFAULTS.get(self.symbol, 3.0)

    @property
    def default_Es(self) -> float:
        # SRIM uses the heat of sublimation; gases have none tabulated, SRIM shows 2 eV.
        return self.heat_of_sublimation if self.heat_of_sublimation > 0 else 2.0

    def isotope_mass(self, A: int) -> float:
        for iso in self.isotopes:
            if iso["A"] == A:
                return iso["mass"]
        if (self.symbol, A) in _UNSTABLE:
            return _UNSTABLE[(self.symbol, A)]
        raise KeyError(f"{self.symbol}-{A} is not a stable isotope in the table")


# isotopes worth having although they are not stable: tritium (AME2020 mass)
_UNSTABLE = {("H", 3): 3.01604928}
# names for hydrogen isotopes: D = 2H, T = 3H
HYDROGEN_ALIASES = {"D": 2, "T": 3}


@lru_cache(maxsize=1)
def _table() -> tuple:
    raw = json.loads(resources.files("strata.data").joinpath("elements.json").read_text())
    els = []
    for r in raw:
        els.append(
            Element(
                Z=r["Z"],
                symbol=r["symbol"],
                name=r["name"],
                mai_mass=r["mai_mass"],
                natural_mass=r["natural_mass"],
                density=r["density"],
                fermi_velocity=r["fermi_velocity"],
                heat_of_sublimation=r["heat_of_sublimation"],
                isotopes=tuple(r["isotopes"]),
            )
        )
    return tuple(els)


def all_elements() -> tuple:
    return _table()


def get(key) -> Element:
    """Look up an element by Z (int), symbol ("Si") or name ("silicon")."""
    els = _table()
    if isinstance(key, Element):
        return key
    if isinstance(key, int) or (isinstance(key, str) and key.isdigit()):
        z = int(key)
        if not 1 <= z <= 92:
            raise KeyError(f"Z={z} is outside 1..92")
        return els[z - 1]
    k = str(key).strip()
    for e in els:
        if e.symbol == k or e.symbol.lower() == k.lower() or e.name.lower() == k.lower():
            return e
    raise KeyError(f"Unknown element '{key}'")


def parse_species(text: str) -> tuple:
    """Parse '28Si', 'Si-28', 'Si28' or 'Si' -> (Element, mass).

    Without a mass number the most abundant isotope's mass is used (SRIM's convention
    for ions).
    """
    t = str(text).strip()
    import re

    if t in HYDROGEN_ALIASES:  # D and T: deuterium and tritium
        el = get("H")
        return el, el.isotope_mass(HYDROGEN_ALIASES[t])
    m = re.fullmatch(r"(\d+)\s*-?\s*([A-Za-z]{1,2})", t) or re.fullmatch(r"([A-Za-z]{1,2})\s*-?\s*(\d+)", t)
    if m:
        a, b = m.groups()
        if a.isdigit():
            A, sym = int(a), b
        else:
            sym, A = a, int(b)
        el = get(sym)
        return el, el.isotope_mass(A)
    el = get(t)
    return el, el.mai_mass
