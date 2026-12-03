"""STRATA command-line interface.

Designed to be pleasant for people and predictable for scripts and AI agents:
every command can print machine-readable JSON (``--json``), progress goes to
stderr, and exit codes are 0 (success), 1 (simulation/user error), 2 (bad usage).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import click

from . import __version__


def _err(msg):
    click.echo(msg, err=True)


class _Progress:
    def __init__(self, enabled):
        self.enabled = enabled
        self.last = 0.0

    def __call__(self, done, total, elapsed):
        if not self.enabled:
            return
        now = time.time()
        if now - self.last < 0.5 and done < total:
            return
        self.last = now
        rate = done / elapsed if elapsed > 0 else 0.0
        eta = (total - done) / rate if rate > 0 else 0.0
        _err(f"\r  {done}/{total} ions  {rate:,.0f} ions/s  ETA {eta:,.0f} s   ")
        if done >= total:
            _err("")


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, prog_name="strata")
def main():
    """STRATA: ion stopping and transport in amorphous targets (SRIM/TRIM physics).

    Typical use:

    \b
      strata new -i B -e 50 -t Si --thickness "600 nm" -o b50.toml
      strata run b50.toml
      strata run TRIM.IN --ions 50000 --out results/
      strata new -i B,P -e 10,20,50,100 -t Si -o sweep.toml
      strata batch sweep.toml
    """


@main.command()
@click.argument("job", type=click.Path(exists=True, dir_okay=False))
@click.option("-n", "--ions", type=int, help="Number of ions (overrides the job file)")
@click.option("-j", "--threads", type=int, help="Threads (default: all cores)")
@click.option("-s", "--seed", type=int, help="Random seed")
@click.option("-m", "--mode", type=click.Choice(["ions-only", "quick", "full", "monolayer"]))
@click.option("-o", "--out", "outdir", type=click.Path(file_okay=False), help="Output folder")
@click.option("-f", "--format", "formats", help="Comma list: srim,csv,json,xlsx,hdf5,report")
@click.option("--fluence", type=float, help="Fluence [ions/cm2] for concentration and dpa profiles")
@click.option("--json", "as_json", is_flag=True, help="Print the result summary as JSON on stdout")
@click.option("-q", "--quiet", is_flag=True, help="No progress output")
def run(job, ions, threads, seed, mode, outdir, formats, fluence, as_json, quiet):
    """Run a simulation from a job file (.toml/.json) or a SRIM TRIM.IN file."""
    from . import run as run_job
    from .io import load_job
    from .output import write_outputs

    try:
        j = load_job(job)
    except Exception as exc:  # validation errors are user errors
        _err(f"Error reading {job}: {exc}")
        sys.exit(1)
    upd = {}
    if ions:
        upd["ions"] = ions
    if threads is not None:
        upd["threads"] = threads
    if seed is not None:
        upd["seed"] = seed
    if mode:
        upd["mode"] = mode
    if upd:
        j = j.model_copy(update={"simulation": j.simulation.model_copy(update=upd)})
    fmts = [f.strip() for f in formats.split(",")] if formats else j.output.formats
    fl = fluence or j.output.fluence_cm2
    if outdir is None:
        outdir = j.output.directory or (Path(job).with_suffix("").name + "_results")

    if not quiet and not as_json:
        _err(f"STRATA {__version__}: {j.title}")
        _err(f"  mode={j.simulation.mode}  ions={j.simulation.ions}  threads={j.simulation.threads or os.cpu_count()}")
    t0 = time.time()
    try:
        res = run_job(j, progress=_Progress(not quiet))
    except Exception as exc:
        _err(f"Simulation failed: {exc}")
        sys.exit(1)
    written = write_outputs(res, outdir, fmts, fl)
    from .output.tables import summary_dict

    s = summary_dict(res, fl)
    s["output_directory"] = str(Path(outdir).resolve())
    s["files"] = written
    if as_json:
        click.echo(json.dumps(s, indent=2))
        return
    if not quiet:
        _err(f"  done in {time.time() - t0:.1f} s ({s['ions_per_second']:,.0f} ions/s)")
    _print_summary(s)
    click.echo(f"\nResults written to {s['output_directory']}")


@main.command()
@click.argument("files", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--out", "outdir", type=click.Path(file_okay=False), help="Batch output folder")
@click.option("-n", "--ions", type=int, help="Ions per run (overrides the job files)")
@click.option("-j", "--threads", type=int, help="Threads per run (default: all cores)")
@click.option("-s", "--seed", type=int, help="Random seed for every run")
@click.option("-f", "--format", "formats", help="Per-run outputs, comma list (default: json,csv,srim,report)")
@click.option("--fluence", type=float, help="Fluence [ions/cm2] for concentration and dpa")
@click.option("--json", "as_json", is_flag=True, help="Print the batch summary as JSON on stdout")
@click.option("-q", "--quiet", is_flag=True, help="No progress output")
def batch(files, outdir, ions, threads, seed, formats, fluence, as_json, quiet):
    """Run a parameter sweep or a list of jobs, with a combined summary and report.

    \b
    A sweep is a job file with a [sweep] table, e.g.
      [sweep]
      "ion.energy_keV" = [10, 20, 50, 100]
      "ion.species" = ["B", "P"]
    Several job or TRIM.IN files can also be given; each becomes a run.
    """
    from .batch import run_batch

    fmts = [f.strip() for f in formats.split(",")] if formats else None
    log = None if (quiet or as_json) else _err
    t0 = time.time()
    try:
        res = run_batch(list(files), outdir, ions=ions, threads=threads, seed=seed, formats=fmts,
                        fluence_cm2=fluence, log=log)
    except Exception as exc:
        _err(f"Batch failed: {exc}")
        sys.exit(1)
    s = res.summary()
    if as_json:
        click.echo(json.dumps(s, indent=2))
        return
    if not quiet:
        _err(f"Batch of {len(res.runs)} runs finished in {time.time() - t0:.1f} s")
    click.echo(f"Report: {Path(s['output_directory']) / 'batch_report.html'}")
    click.echo(f"Summary table: {Path(s['output_directory']) / 'batch_summary.xlsx'}")


def _print_summary(s):
    def nm(v):
        return f"{v / 10:,.2f} nm" if v is not None else "-"

    click.echo("")
    click.echo(f"  Projected range      {nm(s['projected_range_A'])}  (± {nm(s['projected_range_sem_A'])})")
    click.echo(f"  Straggling           {nm(s['straggling_A'])}")
    click.echo(f"  Skewness / kurtosis  {s['skewness']:.3f} / {s['kurtosis']:.3f}" if s["skewness"] is not None else "")
    click.echo(f"  Lateral range        {nm(s['lateral_projected_range_A'])}   radial {nm(s['radial_range_A'])}")
    f = s["fractions"]
    click.echo(f"  Backscattered        {f['backscattered']:.2%}   transmitted {f['transmitted']:.2%}")
    click.echo(f"  Vacancies per ion    {s['damage']['vacancies_per_ion']:,.2f}")
    if s["sputtering"]["total_yield"] > 0:
        click.echo(f"  Sputtering yield     {s['sputtering']['total_yield']:.3f} atoms/ion")
    if s.get("peak_concentration_cm3"):
        click.echo(f"  Peak concentration   {s['peak_concentration_cm3']:.3e} cm^-3 at {nm(s['peak_concentration_depth_A'])}")
        click.echo(f"  Peak dpa             {s['peak_dpa']:.3g}")
    for w in s.get("warnings", []):
        click.echo(f"  ! {w}")


@main.command()
@click.option("-i", "--ion", "ion", required=True, help="Ion, e.g. B, Si-28, 28Si; a comma list makes a sweep")
@click.option("-e", "--energy", "energy", required=True, help="Energy [keV]; a comma list (10,20,50) makes a sweep")
@click.option("-a", "--angle", type=float, default=0.0, show_default=True, help="Angle from normal [deg]")
@click.option("-t", "--target", "targets", multiple=True, required=True,
              help="Layer as FORMULA or FORMULA:THICKNESS:DENSITY, e.g. Si, 'SiO2:50nm:2.32'. Repeat for more layers.")
@click.option("--thickness", default=None, help="Thickness for single-layer targets, e.g. '600 nm'")
@click.option("-m", "--mode", type=click.Choice(["ions-only", "quick", "full", "monolayer"]), default="quick")
@click.option("-n", "--ions", type=int, default=10000, show_default=True)
@click.option("-o", "--out", "out", type=click.Path(dir_okay=False), help="Write the job file here (.toml/.json)")
def new(ion, energy, angle, targets, thickness, mode, ions, out):
    """Create a job file from a few options (prints it if -o is not given).

    Comma lists of ions or energies create a sweep file for 'strata batch', e.g.
    strata new -i B,P,As -e 10,20,50,100 -t Si -o sweep.toml
    """
    from .io import _to_toml, save_job
    from .model import Element, Ion, Job, Layer, Simulation

    ion_list = [x.strip() for x in ion.split(",") if x.strip()]
    try:
        e_list = [float(x) for x in str(energy).split(",") if x.strip()]
    except ValueError:
        raise click.BadParameter(f"cannot read energies '{energy}'")
    layers = []
    for spec in targets:
        parts = spec.split(":")
        formula = parts[0]
        comp = parse_formula(formula)
        thick = parts[1] if len(parts) > 1 and parts[1] else thickness
        dens = float(parts[2]) if len(parts) > 2 and parts[2] else None
        if thick is None:
            if len(ion_list) > 1 or len(e_list) > 1:
                thick = "auto" if spec == targets[-1] else _auto_thickness(ion_list[0], max(e_list), comp, dens)
            else:
                thick = _auto_thickness(ion_list[0], e_list[0], comp, dens)
        layers.append(Layer(name=formula, thickness=thick, density=dens,
                            elements=[Element(element=k, fraction=v) for k, v in comp.items()]))
    job = Job(ion=Ion(species=ion_list[0], energy_keV=e_list[0], angle_deg=angle), target=layers,
              simulation=Simulation(mode=mode, ions=ions))
    sweep = {}
    if len(e_list) > 1:
        sweep["ion.energy_keV"] = [int(e) if e.is_integer() else e for e in e_list]
    if len(ion_list) > 1:
        sweep["ion.species"] = ion_list
    if sweep:
        data = job.model_dump(mode="json", exclude_none=True)
        data.pop("title", None)
        for L, spec in zip(data["target"], targets):
            parts = spec.split(":")
            if not (len(parts) > 1 and parts[1]) and thickness is None and spec == targets[-1]:
                L["thickness"] = "auto"  # sized for each run of the sweep
        text = _to_toml(data) + "[sweep]\n" + "".join(f"{json.dumps(k)} = {json.dumps(v)}\n" for k, v in sweep.items())
        if out:
            Path(out).write_text(text)
            _err(f"Wrote {out} ({_n_runs(sweep)} runs); run it with: strata batch {out}")
        else:
            click.echo(text)
        return
    if out:
        save_job(job, out)
        _err(f"Wrote {out}")
    else:
        click.echo(_to_toml(job.model_dump(mode="json", exclude_none=True)))


def _n_runs(sweep):
    n = 1
    for v in sweep.values():
        n *= len(v)
    return n


def parse_formula(formula: str) -> dict:
    """'Al2O3' -> {'Al': 2, 'O': 3};  'Si' -> {'Si': 1}."""
    import re

    out = {}
    for sym, n in re.findall(r"([A-Z][a-z]?)(\d*\.?\d*)", formula):
        out[sym] = out.get(sym, 0.0) + (float(n) if n else 1.0)
    if not out:
        raise click.BadParameter(f"cannot read formula '{formula}'")
    return out


def _auto_thickness(ion, energy_keV, comp, density):
    """A target thick enough to stop the ion: 3x the CSDA path length."""
    return f"{max(3.0 * _path_A(ion, energy_keV, comp, density) / 10.0, 5.0):.4g} nm"


def _path_A(ion, energy_keV, comp, density):
    """CSDA path length [Angstrom] of the ion in the given composition."""
    from . import elements as E
    from .physics.stopping import csda_path_A

    el, m1 = E.parse_species(ion)
    z2s = [E.get(k).Z for k in comp]
    m2s = [E.get(k).natural_mass for k in comp]
    if density is None:
        density = E.get(list(comp)[0]).density
    return csda_path_A(el.Z, m1, energy_keV, z2s, m2s, list(comp.values()), density)


@main.command()
@click.argument("src", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--out", "out", type=click.Path(dir_okay=False), help="Output file (.toml, .json or TRIM.IN)")
def convert(src, out):
    """Convert between TRIM.IN and STRATA job files (.toml/.json)."""
    from .io import _to_toml, load_job, save_job
    from .trimin import write_trim_in

    job = load_job(src)
    if out is None:
        if src.lower().endswith(".in"):
            click.echo(_to_toml(job.model_dump(mode="json", exclude_none=True)))
        else:
            click.echo(write_trim_in(job))
        return
    if out.lower().endswith(".in"):
        write_trim_in(job, out)
    else:
        save_job(job, out)
    _err(f"Wrote {out}")


@main.command()
@click.option("--batch", "batch_schema", is_flag=True, help="Schema of a batch file (a job with a [sweep] table)")
def schema(batch_schema):
    """Print the JSON Schema of a STRATA job (for editors, scripts and AI agents)."""
    if batch_schema:
        from .batch import BatchJob

        click.echo(json.dumps(BatchJob.model_json_schema(), indent=2))
        return
    from .model import Job

    click.echo(json.dumps(Job.model_json_schema(), indent=2))


@main.command()
@click.argument("ion")
@click.argument("target")
@click.option("--density", type=float, help="Target density [g/cm3] (compounds need this for length units)")
@click.option("--emin", type=float, default=10.0, show_default=True, help="Lowest energy [keV]")
@click.option("--emax", type=float, default=10000.0, show_default=True, help="Highest energy [keV]")
@click.option("--points", type=int, default=31, show_default=True)
@click.option("--model", type=click.Choice(["srim13", "srim96"]), default="srim13", show_default=True)
@click.option("--json", "as_json", is_flag=True)
def stopping(ion, target, density, emin, emax, points, model, as_json):
    """Stopping-power table (like SRIM's SR Module): e.g. strata stopping B Si."""
    import numpy as np

    from . import elements as E
    from .physics import stopping as S

    el, m1 = E.parse_species(ion)
    comp = parse_formula(target)
    z2s = [E.get(k).Z for k in comp]
    m2s = [E.get(k).natural_mass for k in comp]
    fr = np.array(list(comp.values()), float)
    fr /= fr.sum()
    if density is None:
        density = E.get(list(comp)[0]).density if len(comp) == 1 else None
    Eg = np.geomspace(emin, emax, points) * 1000.0
    se = S.bragg_xs(el.Z, m1, z2s, fr, Eg, model)
    sn = sum(f * S.nuclear_xs(el.Z, m1, z, m, Eg) for f, z, m in zip(fr, z2s, m2s))
    rows = []
    for e, a, b in zip(Eg, se, sn):
        row = {"energy_keV": e / 1000, "Se_eV_1e15at_cm2": float(a), "Sn_eV_1e15at_cm2": float(b)}
        if density:
            N = density * 0.60221408 / float(np.dot(fr, m2s))
            row["Se_keV_um"] = float(a * 10 * N * 10)
            row["Sn_keV_um"] = float(b * 10 * N * 10)
        rows.append(row)
    if as_json:
        click.echo(json.dumps({"ion": el.symbol, "ion_mass": m1, "target": comp, "density": density,
                               "model": model, "table": rows}, indent=2))
        return
    click.echo(f"{el.symbol} ({m1:.3f} amu) in {target}   stopping model {model}")
    hdr = f"{'E (keV)':>12} {'Se':>12} {'Sn':>12}"
    unit = f"{'':>12} {'eV/(1e15 at/cm2)':>25}"
    if density:
        hdr += f" {'Se (keV/um)':>12} {'Sn (keV/um)':>12}"
    click.echo(hdr)
    click.echo(unit)
    for r in rows:
        line = f"{r['energy_keV']:12.4g} {r['Se_eV_1e15at_cm2']:12.4g} {r['Sn_eV_1e15at_cm2']:12.4g}"
        if density:
            line += f" {r['Se_keV_um']:12.4g} {r['Sn_keV_um']:12.4g}"
        click.echo(line)


@main.command()
@click.argument("job", required=False, type=click.Path(exists=True, dir_okay=False))
def gui(job):
    """Open the STRATA desktop app, optionally with a job file.

    Needs the GUI packages: pip install "strata-ions[gui]" (or, in the STRATA
    folder, pip install -e ".[gui]"). The 'strata-gui' command does the same
    without a console window.
    """
    try:
        import PySide6  # noqa: F401
        import pyqtgraph  # noqa: F401
    except ImportError:
        _err('The desktop app needs PySide6 and pyqtgraph. Install them with:\n'
             '  pip install PySide6 pyqtgraph\n'
             'or, in the STRATA folder:  pip install -e ".[gui]"')
        sys.exit(1)
    from .gui import main as gui_main

    sys.exit(gui_main(["strata-gui"] + ([job] if job else [])))


@main.command()
@click.option("--json", "as_json", is_flag=True)
def info(as_json):
    """Show version, CPU and library information."""
    import numba
    import numpy

    d = {"strata": __version__, "python": sys.version.split()[0], "numpy": numpy.__version__,
         "numba": numba.__version__, "cpu_count": os.cpu_count(), "platform": sys.platform}
    if as_json:
        click.echo(json.dumps(d, indent=2))
    else:
        for k, v in d.items():
            click.echo(f"{k:10s} {v}")


if __name__ == "__main__":
    main()
