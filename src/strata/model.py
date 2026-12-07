"""Job description: ion, target, simulation settings and outputs.

A job can be written as TOML/JSON (see the help guide) or built in Python::

    from strata import Job, Ion, Layer, Element
    job = Job(
        ion=Ion(species="Si-28", energy_keV=30),
        target=[Layer(name="Si", thickness="200 nm", density=2.3212, elements=[Element(element="Si")])],
    )

All lengths are stored in Angstrom internally; strings with units ("200 nm",
"1.5 um", "5000 A") are accepted wherever a thickness is expected.
"""

from __future__ import annotations

import re
from typing import List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import elements as _el

_LENGTH_UNITS = {
    "a": 1.0, "ang": 1.0, "angstrom": 1.0, "Å": 1.0,
    "nm": 10.0, "um": 1.0e4, "µm": 1.0e4, "micron": 1.0e4, "mm": 1.0e7, "cm": 1.0e8, "m": 1.0e10,
}


def parse_length_A(value) -> float:
    """Convert a number (Angstrom) or a string such as '200 nm' to Angstrom."""
    if isinstance(value, (int, float)):
        return float(value)
    m = re.fullmatch(r"\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*([A-Za-zµÅ]*)\s*", str(value))
    if not m:
        raise ValueError(f"Cannot read length '{value}'")
    num, unit = float(m.group(1)), m.group(2) or "A"
    key = unit if unit in _LENGTH_UNITS else unit.lower()
    if key not in _LENGTH_UNITS:
        raise ValueError(f"Unknown length unit '{unit}' in '{value}'")
    return num * _LENGTH_UNITS[key]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


# Where SRIM's physics (and so STRATA's) holds, and what a run can sensibly hold.
MIN_EV_PER_ATOM = 10.0  # SRIM's own lower limit: below it an atom sticks at the surface
MAX_KEV_PER_U = 1.0e6  # 1 GeV per nucleon: the end of the stopping tables (and of non-relativistic collisions)
MAX_ATOMS_PER_MOLECULE = 100
MAX_LAYERS = 1000
MAX_TARGET_ATOMS = 2000  # elements over all layers (an Excel sheet has 16,384 columns: about 8 per atom)
MAX_FLUENCE = 1.0e20  # ions/cm2: far past any real implant; the implanted atoms would outnumber the target's
ION_ALIASES = {"proton": "H", "alpha": "He", "deuteron": "D", "triton": "T"}


def clean_ion_name(text: str) -> str:
    """'  N 2 ' -> 'N2'; 'proton' -> 'H', 'alpha' -> 'He', 'deuteron' -> 'D', 'triton' -> 'T'."""
    t = re.sub(r"\s+", "", str(text))
    return ION_ALIASES.get(t.lower(), t)


def check_ion_name(sp: str) -> None:
    """Raise ValueError for names that are empty or would be misread (an ion's charge, a lowercase p)."""
    if not sp:
        raise ValueError("no ion given: type an element (B, P, Si-28), a molecule (N2, BF2) or 'proton'")
    if sp == "p":  # P is phosphorus; to an ion-beam physicist p is a proton
        raise ValueError("'p' could be a proton or phosphorus: type H (or proton) for a proton, P for phosphorus")
    if re.search(r"[+-]+$", sp) and not re.search(r"-\d+$", sp):
        bare = re.sub(r"[+-]+$", "", sp)
        raise ValueError(f"leave out the charge ('{sp}' → '{bare}'): like SRIM, STRATA does not use it, so a "
                         "negative or a multiply charged ion is simulated as the neutral atom or molecule")


def describe_errors(err) -> str:
    """A pydantic ValidationError as short readable lines ('layer 2 › density: ...'); other errors as text."""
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


def _fmt_energy(e_keV: float) -> str:
    if e_keV < 1.0:
        return f"{e_keV * 1000:.3g} eV"
    if e_keV >= 1000.0:
        return f"{e_keV / 1000:.4g} MeV"
    return f"{e_keV:.4g} keV"


class Element(_Base):
    """One element of a layer."""

    element: str = Field(description="Symbol, name or isotope, e.g. 'Si', 'silicon', 'Si-28'")
    fraction: float = Field(1.0, gt=0, description="Stoichiometric amount (normalised within the layer)")
    mass: Optional[float] = Field(None, ge=0.5, le=500, description="Atomic mass [amu]; default: natural mass")
    Ed: Optional[float] = Field(None, ge=0, description="Displacement energy [eV]")
    El: Optional[float] = Field(None, ge=0, description="Lattice binding energy [eV]")
    Es: Optional[float] = Field(None, ge=0, description="Surface binding energy [eV]")

    def resolved(self) -> dict:
        el, iso_mass = _el.parse_species(self.element)
        is_isotope = bool(re.search(r"\d", self.element)) or self.element.strip() in _el.HYDROGEN_ALIASES
        mass = self.mass if self.mass else (iso_mass if is_isotope else el.natural_mass)
        return {
            "Z": el.Z,
            "symbol": el.symbol,
            "mass": mass,
            "Ed": el.default_Ed if self.Ed is None else self.Ed,
            "El": el.default_El if self.El is None else self.El,
            "Es": el.default_Es if self.Es is None else self.Es,
            "fraction": self.fraction,
        }


class Layer(_Base):
    """A target layer. Layers are stacked from the surface downwards."""

    name: str = ""
    thickness: Union[float, str] = Field(
        description="Thickness: number in Angstrom, e.g. '200 nm', or 'auto' (last layer only: thick enough "
        "to stop the ion)"
    )
    density: Optional[float] = Field(None, gt=0, description="Mass density [g/cm3]")
    elements: List[Element]
    phase: Literal["solid", "gas"] = "solid"
    compound_correction: float = Field(1.0, gt=0, description="Multiplier on Bragg's-rule stopping")

    @field_validator("elements", mode="before")
    @classmethod
    def _composition_shorthand(cls, v):
        # allow {"Al": 2, "O": 3}
        if isinstance(v, dict):
            return [{"element": k, "fraction": float(x)} for k, x in v.items()]
        return v

    @property
    def thickness_A(self) -> float:
        return parse_length_A(self.thickness)

    @property
    def is_auto(self) -> bool:
        return isinstance(self.thickness, str) and self.thickness.strip().lower() == "auto"

    @model_validator(mode="after")
    def _check(self):
        if not self.is_auto and self.thickness_A <= 0:
            raise ValueError("layer thickness must be positive")
        if self.density is None:
            if len(self.elements) == 1:
                self.density = _el.parse_species(self.elements[0].element)[0].density
            else:
                raise ValueError(f"layer '{self.name}': density is required for compounds")
        if not self.name:
            self.name = "".join(e.element for e in self.elements)
        return self


class Ion(_Base):
    species: str = Field(description="Ion: symbol, name, isotope or molecule, e.g. 'B', 'Si-28', '28Si', 'N2', "
                                     "'13CO2', 'BF2'. A molecule splits into its atoms at the surface, each with "
                                     "its share of the energy by mass")
    energy_keV: float = Field(gt=0, description="Kinetic energy [keV]; for a molecule, of the whole molecule")
    angle_deg: float = Field(0.0, ge=0, lt=90, description="Angle of incidence from the surface normal")
    mass: Optional[float] = Field(None, ge=0.1, le=500, description="Mass [amu]; default: most abundant isotope "
                                                                    "(not used for molecules)")

    @field_validator("species", mode="before")
    @classmethod
    def _clean_species(cls, v):
        return clean_ion_name(v) if isinstance(v, str) else v

    @model_validator(mode="after")
    def _check_species(self):
        from . import molecule as _mol

        sp = self.species
        check_ion_name(sp)
        try:
            mol = _mol.parse_molecule(sp)
            if mol is None:
                _el.parse_species(sp)
        except KeyError as e:
            msg = f"unknown ion '{sp}': {e.args[0] if e.args else e}"
            guesses = []
            for cand in (sp.upper(), sp[:1].upper() + sp[1:].lower()):
                try:
                    if cand != sp and cand not in guesses and (_mol.parse_molecule(cand) or _el.parse_species(cand)):
                        guesses.append(cand)
                except KeyError:
                    pass
            if guesses:
                msg += ". Write each element with a capital letter: did you mean " + " or ".join(guesses) + "?"
            raise ValueError(msg)
        if mol is not None and self.mass is not None:
            raise ValueError("a molecular ion's mass comes from its atoms; leave 'mass' out")
        if mol is not None:
            n_atoms = sum(f.count for f in mol)
            if n_atoms > MAX_ATOMS_PER_MOLECULE:
                raise ValueError(f"'{sp}' has {n_atoms} atoms; STRATA takes molecules of up to "
                                 f"{MAX_ATOMS_PER_MOLECULE} (bigger clusters break up together, which neither "
                                 "STRATA nor SRIM models)")
            parts = [(f.species, f.energy_keV, f.mass) for f in _mol.fragments(sp, self.energy_keV)]
        else:
            el, mass = _el.parse_species(sp)
            parts = [(sp, self.energy_keV, self.mass or mass)]
        for name, e_keV, m in parts:
            what = f"each {name} atom gets {_fmt_energy(e_keV)}, which" if mol is not None else _fmt_energy(e_keV)
            if e_keV * 1000.0 < MIN_EV_PER_ATOM:
                raise ValueError(f"{what} is below {MIN_EV_PER_ATOM:g} eV, the lowest energy SRIM's physics holds "
                                 "for (an atom that slow just sticks at the surface)")
            if e_keV / m > MAX_KEV_PER_U:
                raise ValueError(f"{what} is over 1 GeV per nucleon for {name}: the stopping tables end there, and "
                                 "the collisions are no longer non-relativistic")
        return self

    @property
    def is_molecule(self) -> bool:
        from . import molecule as _mol

        return _mol.is_molecule(self.species)

    def fragments(self) -> list:
        """The atoms of a molecular ion with their energies (empty for a single atom)."""
        from . import molecule as _mol

        return _mol.fragments(self.species, self.energy_keV) if self.is_molecule else []

    @property
    def label(self) -> str:
        """How titles and folder names show the ion: 'B', '10B', '28Si', 'D', 'N2'."""
        s = self.species.strip()
        if self.is_molecule or s in _el.HYDROGEN_ALIASES:
            return s
        el, _ = _el.parse_species(s)
        m = re.search(r"\d+", s)
        return f"{m.group()}{el.symbol}" if m else el.symbol

    def resolved(self) -> dict:
        if self.is_molecule:
            from . import molecule as _mol

            return {"Z": 0, "symbol": self.species.strip(), "mass": _mol.molecular_mass(self.species), "molecule": True}
        el, mass = _el.parse_species(self.species)
        return {"Z": el.Z, "symbol": el.symbol, "mass": self.mass or mass}


class Simulation(_Base):
    mode: Literal["ions-only", "quick", "full", "monolayer"] = Field(
        "quick",
        description=(
            "quick = SRIM 'Ion distribution and quick calculation of damage' (Kinchin-Pease); "
            "full = SRIM 'Detailed calculation with full damage cascades'; "
            "monolayer = SRIM 'Monolayer collision steps / surface sputtering'; "
            "ions-only = ion tracks without damage bookkeeping"
        ),
    )
    ions: int = Field(10000, gt=0, le=2_000_000_000)
    seed: int = Field(1, ge=0, le=2**63 - 1)
    threads: int = Field(0, ge=0, le=4096, description="0 = use all cores (more than four per core are not used)")
    flight_path: Literal["srim", "trim85", "poisson", "monolayer"] = "srim"
    tmin_eV: float = Field(
        1.0, gt=0, le=1000,
        description="Minimum energy transfer that sets the free flight path of fast particles (TRIM-85 "
        "algorithm). 1 eV gives the best overall agreement with SRIM-2013 for light and heavy ions",
    )
    straggling: Literal["srim", "none", "bohr", "chu", "yang"] = Field(
        "srim",
        description="Electronic energy-loss straggling model. 'srim' (default) reproduces SRIM-2013: Bohr "
        "straggling scaled by the effective charge, sampled as a Gaussian clipped to [0, 2 x mean]. "
        "'bohr', 'chu' and 'yang' are sampled without clipping (Gamma distribution when broad)",
    )
    stopping: Literal["srim13", "srim96"] = "srim13"
    ion_final_energy_eV: float = Field(1.0, gt=0)
    recoil_final_energy_eV: Optional[float] = Field(
        None, gt=0,
        description="Energy below which recoils stop. Default: 1 eV (cascade_model 'srim') "
        "or each atom's Ed (cascade_model 'lin2023')",
    )
    cascade_model: Literal["srim", "lin2023"] = Field(
        "srim",
        description=(
            "Full-cascade bookkeeping. 'srim' reproduces SRIM-2013: moving atoms stop at 1 eV and a "
            "replacement needs the projectile to end below that energy, which is known to "
            "over-count vacancies (Agarwal 2021, Lin 2023). 'lin2023' sets the final and "
            "replacement energies to Ed, as recommended by Lin et al. (2023) and used by OpenTRIM"
        ),
    )
    sputter_model: Literal["srim", "bca", "displaced"] = Field(
        "srim",
        description=(
            "Which struck atoms can be sputtered. 'srim': atoms receiving more than Es but less "
            "than Ed are also followed, only to see whether they escape; their energy stays in "
            "the phonon tally, as in SRIM's output files. 'bca': the same atoms are followed with "
            "full energy bookkeeping (as SDTrimSP/TRIM.SP do). 'displaced': only displaced atoms "
            "(T > Ed) can be sputtered"
        ),
    )
    replacement_energy_eV: Optional[float] = Field(
        None, ge=0, le=1000,
        description="A like atom ending a collision below this energy takes the struck atom's "
        "site (replacement). Default: the recoil final energy ('srim') or Ed ('lin2023')",
    )
    depth_bins: int = Field(100, ge=10, le=10000)
    nrt_ed: Literal["element", "average"] = "element"
    lss_eps_const: float = Field(0.01014, gt=0)
    lss_kd_const: float = Field(0.1334, gt=0)
    max_recoils: int = Field(500_000, ge=1000, le=100_000_000)
    max_sputter_records: int = Field(2_000_000, ge=0, le=1_000_000_000)


class Output(_Base):
    directory: Optional[str] = None
    formats: List[Literal["srim", "csv", "json", "xlsx", "hdf5", "report", "raw"]] = ["srim", "csv", "json", "xlsx", "report"]
    project: Optional[str] = Field(
        None, description="Save the results in this project of the STRATA library (with 'experiment')")
    experiment: Optional[str] = Field(None, description="Experiment within the project")
    fluence_cm2: Optional[float] = Field(
        None, gt=0, description="Ion fluence [ions/cm2]; adds concentration and dpa profiles"
    )

    @field_validator("fluence_cm2")
    @classmethod
    def _fluence_limit(cls, v):
        if v is not None and v > MAX_FLUENCE:
            raise ValueError(f"{v:.3g} ions/cm² is above {MAX_FLUENCE:.0e}: far past any real implant (the implanted "
                             "atoms would outnumber the target's many times over)")
        return v


class Job(_Base):
    title: str = ""
    notes: str = Field("", description="Free text: what the run is for (kept with the results)")
    tags: List[str] = Field(default_factory=list, description="Labels for finding the run in the library")
    ion: Ion
    target: List[Layer]
    simulation: Simulation = Simulation()
    output: Output = Output()

    @field_validator("target", mode="before")
    @classmethod
    def _target_shorthand(cls, v):
        if isinstance(v, dict) and "layers" in v:
            return v["layers"]
        return v

    @model_validator(mode="after")
    def _limits(self):
        if not self.target:
            raise ValueError("the target has no layers")
        if len(self.target) > MAX_LAYERS:
            raise ValueError(f"{len(self.target)} layers: STRATA takes up to {MAX_LAYERS}")
        n_atoms = sum(len(L.elements) for L in self.target)
        if n_atoms > MAX_TARGET_ATOMS:
            raise ValueError(f"{n_atoms} elements over all layers: STRATA takes up to {MAX_TARGET_ATOMS}")
        lowest = min((f.energy_keV for f in self.ion.fragments()), default=self.ion.energy_keV) * 1000.0
        if self.simulation.ion_final_energy_eV >= lowest:
            raise ValueError(f"the ion's final energy ({self.simulation.ion_final_energy_eV:g} eV) must be below its "
                             f"energy ({lowest:g} eV per atom), or it stops at once")
        return self

    @model_validator(mode="after")
    def _auto_thickness(self):
        for i, layer in enumerate(self.target):
            if not layer.is_auto:
                continue
            if i != len(self.target) - 1:
                raise ValueError("only the last layer can have thickness 'auto'")
            from .physics.stopping import csda_path_A

            els = [e.resolved() for e in layer.elements]
            z2, m2, fr = [e["Z"] for e in els], [e["mass"] for e in els], [e["fraction"] for e in els]
            if self.ion.is_molecule:  # deep enough for the most penetrating atom of the molecule
                path = max(csda_path_A(f.Z, f.mass, f.energy_keV, z2, m2, fr, layer.density)
                           for f in self.ion.fragments())
            else:
                ion = self.ion.resolved()
                path = csda_path_A(ion["Z"], ion["mass"], self.ion.energy_keV, z2, m2, fr, layer.density)
            before = sum(L.thickness_A for L in self.target[:-1])
            t_A = max(3.0 * path - before, 0.5 * path, 50.0)  # range tails can reach well past 2x
            layer.thickness = f"{t_A / 10.0:.4g} nm"
        return self

    @model_validator(mode="after")
    def _title(self):
        if not self.title:
            names = " / ".join(L.name for L in self.target)
            e = self.ion.energy_keV
            energy = f"{e / 1000:g} MeV" if e >= 10_000 else f"{e:g} keV"
            self.title = f"{self.ion.label} {energy} -> {names}"
        return self

    @property
    def total_thickness_A(self) -> float:
        return sum(L.thickness_A for L in self.target)


def with_changes(job: "Job", simulation: Optional[dict] = None, output: Optional[dict] = None) -> "Job":
    """The job with some simulation or output settings changed, checked like a new job (model_copy would
    let an out-of-range value such as a negative ion count straight through to the engine)."""
    d = job.model_dump(mode="json", exclude_none=True)
    if simulation:
        d["simulation"] = {**d.get("simulation", {}), **simulation}
    if output:
        d["output"] = {**d.get("output", {}), **output}
    return Job.model_validate(d)
