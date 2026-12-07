"""Read and write SRIM's TRIM.IN batch input files."""

from __future__ import annotations

import shlex
from pathlib import Path

from . import elements as _el
from .model import Element, Ion, Job, Layer, Simulation

_MODE_FROM_SRIM = {1: "quick", 2: "full", 3: "monolayer"}
_MODE_TO_SRIM = {"quick": 1, "ions-only": 1, "full": 2, "monolayer": 3}


class TrimInError(ValueError):
    pass


def _numbers(line: str):
    return [float(t) for t in line.replace(",", " ").split()]


def read_trim_in(path) -> Job:
    """Parse a TRIM.IN file into a :class:`Job` with identical physics inputs."""
    raw = Path(path).read_bytes().decode("latin-1")
    lines = [ln.rstrip() for ln in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    try:
        ion_v = _numbers(lines[2])
        z1, m1, e_keV, angle, n_ions = int(ion_v[0]), ion_v[1], ion_v[2], ion_v[3], int(ion_v[4])
        casc = _numbers(lines[4])
        mode_code, seed = int(casc[0]), int(casc[1])
        tgt = shlex.split(lines[8], posix=True)
        title, n_atoms, n_layers = tgt[0], int(tgt[1]), int(tgt[2])
        i = 11  # "Target Elements" header
        if "Target Elements" not in lines[i]:
            i = next(k for k, ln in enumerate(lines) if "Target Elements" in ln)
        atoms = []
        for k in range(n_atoms):
            parts = lines[i + 1 + k].split("=")
            sym = parts[1].strip()
            zm = _numbers(parts[2])
            atoms.append({"symbol": sym, "Z": int(zm[0]), "mass": zm[1]})
        j = i + 1 + n_atoms + 2  # skip the two layer header lines
        layers_raw = []
        for k in range(n_layers):
            toks = shlex.split(lines[j + k], posix=True)
            name = toks[1]
            width, rho = float(toks[2]), float(toks[3])
            stoich = [float(t) for t in toks[4:4 + n_atoms]]
            layers_raw.append((name, width, rho, stoich))
        j += n_layers
        rest = [ln for ln in lines[j:]]

        def section(keyword):
            for k, ln in enumerate(rest):
                if keyword.lower() in ln.lower():
                    return _numbers(rest[k + 1])
            return None

        phases = section("layer phases") or [0] * n_layers
        bragg = section("Compound Corrections") or [1] * n_layers
        ed = section("displacement energies")
        el_ = section("lattice binding energies")
        es = section("surface binding energies")
    except (IndexError, ValueError, StopIteration) as exc:
        raise TrimInError(f"'{Path(path).name}' does not read as a TRIM.IN file written by SRIM's TRIM setup window "
                          f"(the ion, target and layer lines are not where TRIM puts them; {exc})") from exc

    if mode_code not in _MODE_FROM_SRIM:
        raise TrimInError(
            f"TRIM mode {mode_code} (calculations driven by TRIM.DAT) is not supported yet; "
            "supported modes are 1 (quick), 2 (full cascades) and 3 (monolayer/sputtering)."
        )
    sym1 = _el.get(z1).symbol
    layers = []
    for li, (name, width, rho, stoich) in enumerate(layers_raw):
        els = []
        for k, frac in enumerate(stoich):
            if frac <= 0:
                continue
            a = atoms[k]
            els.append(
                Element(
                    element=_el.get(a["Z"]).symbol,
                    fraction=frac,
                    mass=a["mass"],
                    Ed=ed[k] if ed else None,
                    El=el_[k] if el_ else None,
                    Es=es[k] if es else None,
                )
            )
        layers.append(
            Layer(
                name=name,
                thickness=width,
                density=rho,
                elements=els,
                phase="gas" if (li < len(phases) and phases[li] == 1) else "solid",
                compound_correction=bragg[li] if li < len(bragg) and bragg[li] > 0 else 1.0,
            )
        )
    return Job(
        title=title,
        ion=Ion(species=sym1, energy_keV=e_keV, angle_deg=angle, mass=m1),
        target=layers,
        simulation=Simulation(mode=_MODE_FROM_SRIM[mode_code], ions=n_ions, seed=seed),
    )


def write_trim_in_files(job: Job, path) -> list:
    """Write ``path``; for a molecule, one file per atom type (``TRIM_13C.IN``, ``TRIM_O.IN``).

    SRIM has no molecular ions, so each atom of the molecule becomes its own TRIM run at its
    share of the energy, with as many ions as there are atoms of it.
    """
    from pathlib import Path

    p = Path(path)
    if not job.ion.is_molecule:
        write_trim_in(job, p)
        return [p]
    from .molecule import fragment_job

    out = []
    for k, f in enumerate(job.ion.fragments()):
        q = p.with_name(f"{p.stem}_{f.species}{p.suffix}")
        write_trim_in(fragment_job(job, f, k), q)
        out.append(q)
    return out


def write_trim_in(job: Job, path=None, plot_type: int = 5) -> str:
    """Write a TRIM.IN file equivalent to ``job`` (returns the text)."""
    if job.ion.is_molecule:
        raise ValueError("SRIM's TRIM.IN cannot describe a molecular ion; write_trim_in_files() writes one "
                         "file per atom of the molecule (energy shared by mass)")
    ion = job.ion.resolved()
    atoms = []
    for li, layer in enumerate(job.target):
        for e in layer.elements:
            r = e.resolved()
            r["layer"] = li
            atoms.append(r)
    nl = len(job.target)
    mode = _MODE_TO_SRIM[job.simulation.mode]
    out = [
        "==> SRIM-2013.00 This file controls TRIM Calculations.",
        "Ion: Z1 ,  M1,  Energy (keV), Angle,Number,Bragg Corr,AutoSave Number.",
        f"{ion['Z']} {ion['mass']:g} {job.ion.energy_keV:g} {job.ion.angle_deg:g} {job.simulation.ions} 1 {job.simulation.ions}",
        "Cascades(1=No;2=Full;3=Sputt;4-5=Ions;6-7=Neutrons), Random Number Seed, Reminders",
        f"{mode} {job.simulation.seed} 0",
        "Diskfiles (0=no,1=yes): Ranges, Backscatt, Transmit, Sputtered, Collisions(1=Ion;2=Ion+Recoils), Special EXYZ.txt file",
        "1 1 1 1 0 0",
        "Target material : Number of Elements & Layers",
        f'"{job.title[:60]}" {len(atoms)} {nl}',
        "PlotType (0-5); Plot Depths: Xmin, Xmax(Ang.) [=0 0 for Viewing Full Target]",
        f"{plot_type} 0 0",
        "Target Elements:    Z   Mass(amu)",
    ]
    for k, a in enumerate(atoms, start=1):
        out.append(f"Atom {k} = {a['symbol']} =     {a['Z']} {a['mass']:g}")
    h1 = "Layer   Layer Name /               Width Density"
    h2 = "Numb.   Description                (Ang) (g/cm3)"
    for a in atoms:
        h1 += f"    {a['symbol']}({a['Z']})"
        h2 += "    Stoich"
    out += [h1, h2]
    for li, layer in enumerate(job.target):
        tot = sum(a["fraction"] for a in atoms if a["layer"] == li)
        cols = [f"{a['fraction'] / tot:.6g}" if a["layer"] == li else "0" for a in atoms]
        out.append(f'{li + 1} "{layer.name}" {layer.thickness_A:g} {layer.density:g} ' + " ".join(cols))
    out += [
        "0  Target layer phases (0=Solid, 1=Gas)",
        " ".join("1" if L.phase == "gas" else "0" for L in job.target),
        "Target Compound Corrections (Bragg)",
        " ".join(f"{L.compound_correction:g}" for L in job.target),
        "Individual target atom displacement energies (eV)",
        " ".join(f"{a['Ed']:g}" for a in atoms),
        "Individual target atom lattice binding energies (eV)",
        " ".join(f"{a['El']:g}" for a in atoms),
        "Individual target atom surface binding energies (eV)",
        " ".join(f"{a['Es']:g}" for a in atoms),
        "Stopping Power Version (1=2011, 0=2011)",
        " 0",
    ]
    text = "\r\n".join(out) + "\r\n"
    if path is not None:
        Path(path).write_bytes(text.encode("ascii"))
    return text
