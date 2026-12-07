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
@click.pass_context
def main(ctx):
    """STRATA: ion stopping and transport in amorphous targets (SRIM/TRIM physics).

    Typical use:

    \b
      strata new -i B -e 50 -t Si --thickness "600 nm" -o b50.toml
      strata run b50.toml
      strata run TRIM.IN --ions 50000 --out results/
      strata new -i B,P -e 10,20,50,100 -t Si -o sweep.toml
      strata batch sweep.toml
      strata update                 # get the newest STRATA
    """
    from . import updates

    updates.cleanup_old_launchers()
    interactive = sys.stdin.isatty() and sys.stderr.isatty()
    if updates.wants_auto_check(ctx.invoked_subcommand, sys.argv[1:], interactive):
        updates._save_state(last_check=time.time())  # at most one try a day, even if this one is cut short
        bg = updates.BackgroundCheck()
        bg.start()
        ctx.call_on_close(lambda: _offer_update(bg))


def _offer_update(bg):
    """At the end of an interactive command: if the daily check found an update, offer it."""
    from . import updates

    bg.join(timeout=2.0)
    info = bg.info
    if info is None or info.error or not info.available or updates.snoozed(info.key):
        return
    _err("")
    _err(info.headline())
    if info.notes:
        _err(updates.short_notes(info.notes, 6))
    if info.blocked:
        _err(f"It cannot be installed automatically: {info.blocked}")
        updates.snooze(info.key, 7)
        return
    try:
        yes = click.confirm("Update now?", default=True, err=True)
    except (click.Abort, EOFError):
        yes = False
    if not yes:
        updates.snooze(info.key, 7)
        _err("OK. Run 'strata update' whenever you want it (or 'strata update --auto-check off' to stop asking).")
        return
    _install_update(info, source=bg.source)


def _install_update(info, as_json=False, source=None) -> bool:
    from . import updates

    try:
        version = updates.install(info, log=None if as_json else (lambda m: _err("  " + m)), source=source)
    except updates.RestartNeeded as r:  # Windows: strata.exe is running this very command
        log = updates.finish_after_exit(r)
        if not as_json:
            _err(f"STRATA {r.version} will be installed as soon as this command ends ({r.reason}). It takes a few "
                 f"seconds; the details go to {log}.")
        return True
    except updates.UpdateError as e:
        _err(f"The update did not finish:\n{e}")
        return False
    if not as_json:
        _err(f"Updated to STRATA {version}. If the desktop app is open, restart it to use the new version.")
    return True


@main.command()
@click.argument("job", type=click.Path(exists=True, dir_okay=False))
@click.option("-n", "--ions", type=int, help="Number of ions (overrides the job file)")
@click.option("-j", "--threads", type=int, help="Threads (default: all cores)")
@click.option("-s", "--seed", type=int, help="Random seed")
@click.option("-m", "--mode", type=click.Choice(["ions-only", "quick", "full", "monolayer"]))
@click.option("-o", "--out", "outdir", type=click.Path(file_okay=False), help="Output folder")
@click.option("-f", "--format", "formats", help="Comma list: srim,csv,json,xlsx,hdf5,report,raw")
@click.option("--fluence", type=float, help="Fluence [ions/cm2] for concentration and dpa profiles")
@click.option("-p", "--project", help="Save the run in this project of the STRATA library")
@click.option("-e", "--experiment", help="Experiment within the project (default: General)")
@click.option("--notes", help="Notes kept with the run in the library")
@click.option("--tag", "tags", multiple=True, help="A tag for the library (repeat for more)")
@click.option("--json", "as_json", is_flag=True, help="Print the result summary as JSON on stdout")
@click.option("-q", "--quiet", is_flag=True, help="No progress output")
def run(job, ions, threads, seed, mode, outdir, formats, fluence, project, experiment, notes, tags, as_json, quiet):
    """Run a simulation from a job file (.toml/.json) or a SRIM TRIM.IN file.

    With --project (or 'project' in the job's [output] table) the run is filed in the
    STRATA library: <library>/<project>/<experiment>/<date>_<ion><energy>_<target>/,
    where the desktop app and 'strata library list' can find it.
    """
    from . import run as run_job
    from .io import load_job
    from .output import write_outputs

    from .model import describe_errors, with_changes

    try:
        j = load_job(job)
    except Exception as exc:  # validation errors are user errors
        _err(f"Error reading {job}:\n{describe_errors(exc)}")
        sys.exit(1)
    upd = {}
    if ions is not None:
        upd["ions"] = ions
    if threads is not None:
        upd["threads"] = threads
    if seed is not None:
        upd["seed"] = seed
    if mode:
        upd["mode"] = mode
    try:
        if upd or fluence is not None:
            j = with_changes(j, simulation=upd, output={"fluence_cm2": fluence} if fluence is not None else None)
    except Exception as exc:
        _err(describe_errors(exc))
        sys.exit(1)
    fmts = [f.strip() for f in formats.split(",")] if formats else j.output.formats
    fl = fluence or j.output.fluence_cm2
    project = project or j.output.project
    experiment = experiment or j.output.experiment
    lib = None
    if outdir is None and (project or experiment):
        from .library import Library, user_label

        lib = Library().scan()
        outdir = lib.new_run_dir(j, project or "", experiment or "", label=user_label(j))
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
    if lib is not None:
        from .library import save_run, user_label

        meta = save_run(res, outdir, fmts, fl, project or "", experiment or "", user_label(j), notes or j.notes,
                        list(tags) or j.tags)
        written = meta["files"] + ["strata_run.json"]
    else:
        written = write_outputs(res, outdir, fmts, fl)
    from .output.tables import summary_dict

    s = summary_dict(res, fl)
    s["output_directory"] = str(Path(outdir).resolve())
    s["files"] = written
    if lib is not None:
        s["library"] = {"project": meta["project"], "experiment": meta["experiment"], "id": meta["id"]}
    if as_json:
        click.echo(json.dumps(s, indent=2))
        return
    if not quiet:
        rate = s.get("ions_per_second")
        _err(f"  done in {time.time() - t0:.1f} s" + (f" ({rate:,.0f} ions/s)" if rate else ""))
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
@click.option("-p", "--project", help="Save the batch in this project of the STRATA library")
@click.option("-e", "--experiment", help="Experiment within the project (default: General)")
@click.option("--notes", help="Notes kept with the batch in the library")
@click.option("--json", "as_json", is_flag=True, help="Print the batch summary as JSON on stdout")
@click.option("-q", "--quiet", is_flag=True, help="No progress output")
def batch(files, outdir, ions, threads, seed, formats, fluence, project, experiment, notes, as_json, quiet):
    """Run a parameter sweep or a list of jobs, with a combined summary and report.

    \b
    A sweep is a job file with a [sweep] table, e.g.
      [sweep]
      "ion.energy_keV" = [10, 20, 50, 100]
      "ion.species" = ["B", "P"]
    Several job or TRIM.IN files can also be given; each becomes a run.
    """
    from .batch import _batch_title, plan_batch, run_batch

    fmts = [f.strip() for f in formats.split(",")] if formats else None
    log = None if (quiet or as_json) else _err
    t0 = time.time()
    lib = None
    try:
        if outdir is None and (project or experiment):
            from .library import Library

            plan, names = plan_batch(list(files))
            params = list(dict.fromkeys(k for p, _ in plan for k in p))
            lib = Library().scan()
            outdir = lib.new_run_dir(plan[0][1], project or "", experiment or "", kind="batch",
                                     batch_title=_batch_title(plan, params, names))
            fmts = (fmts or ["json", "csv", "srim", "report"]) + ["raw"]
        res = run_batch(list(files), outdir, ions=ions, threads=threads, seed=seed, formats=fmts,
                        fluence_cm2=fluence, log=log)
    except Exception as exc:
        _err(f"Batch failed: {exc}")
        sys.exit(1)
    if lib is not None:
        from .library import RUN_META, batch_meta, write_json

        write_json(Path(outdir) / RUN_META, batch_meta(res, project or "", experiment or "", notes=notes or "",
                                                         elapsed_s=time.time() - t0))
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

    if "molecule" in s:
        _print_molecule(s, nm)
        return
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


def _print_molecule(s, nm):
    mol = s["molecule"]
    click.echo("")
    click.echo(f"  {mol['formula']} ({mol['mass']:.3f} u), {mol['energy_keV']:g} keV: {s['molecules']:,} molecules")
    for f in s["fragments"]:
        click.echo(f"  {f['species']:>5} x{f['count']} at {f['energy_keV']:.4g} keV   Rp {nm(f['projected_range_A'])}   "
                   f"straggling {nm(f['straggling_A'])}   lateral {nm(f['lateral_straggling_A'])}   "
                   f"backscattered {f['fractions']['backscattered']:.2%}")
    click.echo(f"  Vacancies per molecule {s['damage']['vacancies_per_ion']:,.2f}")
    if s["sputtering"]["total_yield"] > 0:
        click.echo(f"  Sputtering yield       {s['sputtering']['total_yield']:.3f} atoms/molecule")
    for k, v in s.get("sibling_pairs", {}).items():
        w = v["fraction_within_nm"]
        click.echo(f"  Siblings {k:>8}: median {v['median_nm']:.3g} nm, within 5 / 10 / 20 nm: "
                   f"{w['5']:.0%} / {w['10']:.0%} / {w['20']:.0%}")
    for k, v in (s.get("peak_concentration_by_species") or {}).items():
        click.echo(f"  Peak {k:>5}             {v['atoms_cm3']:.3e} cm^-3 at {nm(v['depth_A'])}")
    if s.get("peak_dpa"):
        click.echo(f"  Peak dpa               {s['peak_dpa']:.3g}")
    nb = s.get("neighbours")
    if nb:
        click.echo(f"  At {s['fluence_cm2']:.3g} molecules/cm2, {nb['within_nm']['10']:.1%} of {nb['species']} atoms have another "
                   f"within 10 nm ({nb['within_nm_as_single_atoms']['10']:.1%} if they arrived as single atoms)")
    for w in s.get("warnings", []):
        click.echo(f"  ! {w}")


@main.command()
@click.option("-i", "--ion", "ion", required=True,
              help="Ion: B, Si-28, 28Si, or a molecule (N2, 13CO2, BF2); a comma list makes a sweep")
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
            given = parts[1] if len(parts) > 1 and parts[1] else thickness
            if spec == targets[-1] and (given is None or str(given).strip().lower() == "auto"):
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
    from .molecule import parse_molecule
    from .physics.stopping import csda_path_A

    z2s = [E.get(k).Z for k in comp]
    m2s = [E.get(k).natural_mass for k in comp]
    if density is None:
        density = E.get(list(comp)[0]).density
    frags = parse_molecule(ion)
    if frags:  # a molecule: the deepest of its fragments, each with its share of the energy
        return max(csda_path_A(f.Z, f.mass, energy_keV * f.mass / sum(g.mass * g.count for g in frags),
                               z2s, m2s, list(comp.values()), density) for f in frags)
    el, m1 = E.parse_species(ion)
    return csda_path_A(el.Z, m1, energy_keV, z2s, m2s, list(comp.values()), density)


@main.group()
def library():
    """The STRATA library: runs filed by project and experiment.

    \b
      strata run job.toml -p "Ruby implants" -e "Cr fluence series" --notes "for sample S12"
      strata library list -s "Cr sapphire"
      strata library show 2026-12-03_1142
      strata library import old_results/ -p "Ruby implants" -e "Old runs"
    """


@library.command("path")
@click.option("--set", "new", type=click.Path(file_okay=False), help="Use this folder as the library from now on")
def library_path(new):
    """Print (or set) the library folder."""
    from .library import library_root, set_library_root

    if new:
        Path(new).mkdir(parents=True, exist_ok=True)
        set_library_root(new)
    click.echo(str(library_root()))


def _entry_dict(e):
    m = e.meta
    return {"folder": str(e.path), "project": e.project, "experiment": e.experiment, "kind": e.kind, "title": e.title,
            "created": m.get("created"), "status": m.get("status"), "ion": m.get("ion"), "energy_keV": m.get("energy_keV"),
            "target": m.get("target"), "mode": m.get("mode"), "ions": m.get("ions"), "results": m.get("results"),
            "notes": m.get("notes", ""), "tags": m.get("tags", []), "id": m.get("id")}


@library.command("list")
@click.option("-p", "--project", help="Only this project")
@click.option("-e", "--experiment", help="Only this experiment")
@click.option("-s", "--search", "query", help="Words that must all appear (ion, target, notes, tags...)")
@click.option("-n", "--limit", type=int, default=50, show_default=True)
@click.option("--json", "as_json", is_flag=True)
def library_list(project, experiment, query, limit, as_json):
    """List runs, newest first."""
    from .library import Library

    lib = Library().scan()
    es = [e for e in lib.entries() if (not project or e.project == project) and (not experiment or e.experiment == experiment)
          and (not query or e.matches(query))][:limit]
    if as_json:
        click.echo(json.dumps({"library": str(lib.root), "runs": [_entry_dict(e) for e in es]}, indent=2))
        return
    if not es:
        click.echo(f"No runs found in {lib.root}")
        return
    for e in es:
        m = e.meta
        r = m.get("results") or {}
        rp = r.get("rp_nm")
        what = (f"{m.get('n_runs', '?')} runs" if e.kind == "batch" else
                f"{m.get('ion', '')} {m.get('energy_keV', 0):g} keV, {m.get('mode', '')}")
        click.echo(f"{m.get('created', '')[:16].replace('T', ' ')}  {e.project} › {e.experiment}  |  {e.title}  |  {what}"
                   + (f"  |  Rp {rp:,.4g} nm" if rp else "") + ("  (stopped)" if m.get("status") == "stopped" else ""))
        click.echo(f"    {e.path}")


@library.command("projects")
@click.option("--json", "as_json", is_flag=True)
def library_projects(as_json):
    """List projects and experiments."""
    from .library import Library

    lib = Library().scan()
    data = [{"project": p.name, "notes": p.notes, "folder": str(p.path),
             "experiments": [{"experiment": x.name, "runs": len(x.entries), "notes": x.notes} for x in p.experiments]}
            for p in lib.projects]
    if as_json:
        click.echo(json.dumps({"library": str(lib.root), "projects": data}, indent=2))
        return
    click.echo(f"Library: {lib.root}")
    for p in data:
        click.echo(f"  {p['project']}")
        for x in p["experiments"]:
            click.echo(f"      {x['experiment']}  ({x['runs']} runs)")


@library.command("show")
@click.argument("run")
def library_show(run):
    """Show the record of a run (give its folder, folder name, id or the start of one)."""
    from .library import Library

    e = Library().scan().find(run)
    if e is None:
        _err(f"No single run matches '{run}'")
        sys.exit(1)
    click.echo(json.dumps(dict(e.meta, folder=str(e.path)), indent=2))


@library.command("new")
@click.argument("project")
@click.argument("experiment", required=False)
@click.option("--notes", default="", help="Notes for the project (or the experiment, if given)")
def library_new(project, experiment, notes):
    """Create a project (and optionally an experiment in it)."""
    from .library import Library

    lib = Library().scan()
    path = lib.ensure_project(project, "" if experiment else notes)
    if experiment:
        path = lib.ensure_experiment(project, experiment, notes)
    click.echo(str(path))


@library.command("note")
@click.argument("run")
@click.argument("text", required=False)
@click.option("--append", is_flag=True, help="Add to the existing notes instead of replacing them")
@click.option("--tag", "tags", multiple=True, help="Add a tag (repeat for more)")
@click.option("--title", help="Change the run's title")
def library_note(run, text, append, tags, title):
    """Set the notes, tags or title of a run."""
    from .library import Library

    lib = Library().scan()
    e = lib.find(run)
    if e is None:
        _err(f"No single run matches '{run}'")
        sys.exit(1)
    ch = {}
    if text is not None:
        old = e.meta.get("notes", "")
        ch["notes"] = (old + ("\n" if old else "") + text) if append else text
    if tags:
        ch["tags"] = list(dict.fromkeys(list(e.meta.get("tags", [])) + list(tags)))
    if title:
        ch["title"] = title
    lib.update(e, **ch)
    click.echo(json.dumps(dict(e.meta, folder=str(e.path)), indent=2))


@library.command("import")
@click.argument("folder", type=click.Path(exists=True, file_okay=False))
@click.option("-p", "--project", required=True)
@click.option("-e", "--experiment", default="General", show_default=True)
@click.option("--move", is_flag=True, help="Move the folder instead of copying it")
def library_import(folder, project, experiment, move):
    """Add an existing results folder (from 'strata run' or 'strata batch') to the library."""
    from .library import Library

    try:
        dest = Library().scan().import_folder(folder, project, experiment, move=move)
    except Exception as exc:
        _err(str(exc))
        sys.exit(1)
    click.echo(str(dest))


@main.command()
@click.argument("src", type=click.Path(exists=True, dir_okay=False))
@click.option("-o", "--out", "out", type=click.Path(dir_okay=False), help="Output file (.toml, .json or TRIM.IN)")
def convert(src, out):
    """Convert between TRIM.IN and STRATA job files (.toml/.json).

    \b
    SRIM has no molecular ions: a molecule becomes one TRIM.IN per atom type, each at its
    share of the energy (TRIM_13C.IN and TRIM_O.IN for 13CO2).
    """
    from .io import _to_toml, load_job, save_job
    from .trimin import write_trim_in, write_trim_in_files

    job = load_job(src)
    if out is None:
        if src.lower().endswith(".in"):
            click.echo(_to_toml(job.model_dump(mode="json", exclude_none=True)))
        elif job.ion.is_molecule:
            raise click.UsageError(f"{job.ion.species} is a molecule, which becomes one TRIM.IN per atom type: "
                                   "give a file name with -o, e.g. -o TRIM.IN")
        else:
            click.echo(write_trim_in(job))
        return
    if out.lower().endswith(".in"):
        written = write_trim_in_files(job, out)
        _err("Wrote " + ", ".join(str(p) for p in written))
        if job.ion.is_molecule:
            _err(f"  ({job.ion.species} has no SRIM equivalent: each file is one atom type at its share of the energy)")
        return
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
    from .molecule import describe, is_molecule
    from .physics import stopping as S

    if is_molecule(ion):
        raise click.UsageError(
            f"{ion} is a molecule. It breaks up at the surface and each atom slows down on its own, so look up "
            f"its atoms instead, each at its share of the beam energy (by mass). At {emin:g} keV: "
            f"{describe(ion, emin).split(': ', 1)[-1]}.")
    from .model import check_ion_name, clean_ion_name

    ion = clean_ion_name(ion)
    try:
        check_ion_name(ion)
        el, m1 = E.parse_species(ion)
    except (KeyError, ValueError) as exc:
        raise click.BadParameter(exc.args[0] if exc.args else str(exc), param_hint="ION")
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
@click.option("--profile", is_flag=True,
              help="Record a performance report: how long each part of STRATA takes and where it freezes. Use the "
                   "app as usual, then close it; the report's location is printed here.")
def gui(job, profile):
    """Open the STRATA desktop app, optionally with a job file.

    Needs the GUI packages: pip install "strata-ions[gui]" (or, in the STRATA
    folder, pip install -e ".[gui]"). The 'strata-gui' command does the same
    without a console window.
    """
    from importlib.util import find_spec  # installed? (without the second it takes to import them)

    if find_spec("PySide6") is None or find_spec("pyqtgraph") is None:
        _err('The desktop app needs PySide6 and pyqtgraph. Install them with:\n'
             '  pip install PySide6 pyqtgraph\n'
             'or, in the STRATA folder:  pip install -e ".[gui]"')
        sys.exit(1)
    from .gui import main as gui_main

    if profile:
        click.echo("Recording a performance report. Use STRATA as usual (start-up, an estimate, a run or two), "
                   "then close it.")
    sys.exit(gui_main(["strata-gui"] + ([job] if job else []) + (["--profile"] if profile else [])))


@main.command()
@click.option("--desktop", is_flag=True, help="Also put a shortcut on the desktop")
@click.option("--remove", is_flag=True, help="Remove the shortcuts again")
def shortcut(desktop, remove):
    """Add STRATA to the Start menu, so Windows Search finds it and it can be pinned.

    \b
    On Windows this makes a "STRATA" shortcut (with the STRATA icon) in your Start menu:
    press the Windows key, type STRATA, then right-click it and choose "Pin to taskbar".
    On Linux it adds STRATA to the applications menu. Run it again after moving Python.
    """
    from . import shortcut as sc

    try:
        if remove:
            gone = sc.remove()
            click.echo("\n".join(f"Removed {f}" for f in gone) or "No STRATA shortcuts found")
            return
        made = sc.install(desktop=desktop)
    except Exception as exc:
        _err(f"Could not make the shortcut: {exc}")
        sys.exit(1)
    for f in made:
        click.echo(f"Made {f}")
    target, args = sc.gui_command()
    click.echo(f"It starts: {target} {args}".rstrip())
    if sys.platform == "win32":
        click.echo('Press the Windows key and type STRATA. Right-click it to "Pin to taskbar" or "Pin to Start".')


@main.command()
@click.option("-y", "--yes", is_flag=True, help="Install without asking")
@click.option("--check", "check_only", is_flag=True, help="Only check; do not install")
@click.option("--token", help="Read-only GitHub access token for the private repository (saved; 'none' removes it)")
@click.option("--folder", help="Folder where new strata_ions-*.whl files are put (saved; 'none' removes it)")
@click.option("--source", type=click.Choice(["auto", "git", "github", "folder", "none"]),
              help="Where to look for updates (saved; default auto)")
@click.option("--auto-check", type=click.Choice(["on", "off"]), help="Check in the background once a day (saved)")
@click.option("--json", "as_json", is_flag=True, help="Print the result as JSON")
def update(yes, check_only, token, folder, source, auto_check, as_json):
    """Check for a newer STRATA and install it.

    \b
    Where updates come from depends on how STRATA was installed:
      a git clone (pip install -e .)  its branch on GitHub, with your git login
      a wheel                          GitHub releases (needs --token while the
                                       repository is private), or --folder
    Settings given here are saved for next time:
      strata update --token github_pat_...      (read-only token, Contents: read)
      strata update --folder "S:\\STRATA\\wheels"
      strata update --auto-check off
    """
    from . import updates

    saved = {}
    if token is not None:
        saved["token"] = None if token.lower() == "none" else token.strip()
    if folder is not None:
        saved["folder"] = None if folder.lower() == "none" else str(Path(folder).expanduser().resolve())
    if source is not None:
        saved["source"] = None if source == "auto" else source
    if auto_check is not None:
        saved["auto_check"] = auto_check == "on"
    if saved:
        updates.save_settings(**saved)
        if not as_json:
            _err("Saved: " + ", ".join(f"{k} = {'(removed)' if v is None else ('***' if k == 'token' else v)}"
                                       for k, v in saved.items()))
        if auto_check is not None and token is None and folder is None and source is None and not check_only:
            return
    done = updates.take_deferred_result()
    if done and not as_json:
        _err(f"The last update ({done.get('version')}) " + ("was installed." if done.get("ok") else
             f"did not finish; see {done.get('log')}."))
    src = updates.detect_source()
    if src is None:
        msg = ("This STRATA is not a git clone, and no update source is set. Give it a folder of wheels "
               "(strata update --folder PATH) or a GitHub token (strata update --token TOKEN).")
        if as_json:
            click.echo(json.dumps({"error": msg}, indent=2))
        else:
            _err(msg)
        sys.exit(1)
    if not as_json:
        _err(f"Checking {src.describe()}...")
    info = updates.check(interactive=True, source=src)
    result = info.to_dict()
    if info.error:
        if as_json:
            click.echo(json.dumps(result, indent=2))
        else:
            _err(info.headline())
        sys.exit(1)
    if not info.available or check_only or info.blocked:
        if as_json:
            click.echo(json.dumps(result, indent=2))
        else:
            click.echo(info.headline())
            if info.available and info.notes:
                click.echo("What's new:\n" + updates.short_notes(info.notes, 20))
            if info.blocked:
                _err(f"It cannot be installed automatically: {info.blocked}")
            elif info.available:
                _err("Install it with: strata update")
        sys.exit(1 if info.blocked else 0)
    if not as_json:
        click.echo(info.headline())
        if info.notes:
            click.echo("What's new:\n" + updates.short_notes(info.notes, 20))
    if not yes:
        if as_json or not sys.stdin.isatty():
            if as_json:
                click.echo(json.dumps(result, indent=2))
            else:
                _err("Run 'strata update --yes' to install it.")
            return
        if not click.confirm("Update now?", default=True):
            return
    ok = _install_update(info, as_json, source=src)
    if as_json:
        result["installed"] = ok
        click.echo(json.dumps(result, indent=2))
    sys.exit(0 if ok else 1)


@main.command()
@click.option("--json", "as_json", is_flag=True)
def info(as_json):
    """Show version, CPU and library information."""
    import numba
    import numpy

    from . import updates

    d = {"strata": __version__, "python": sys.version.split()[0], "numpy": numpy.__version__,
         "numba": numba.__version__, "cpu_count": os.cpu_count(), "platform": sys.platform,
         "updates": updates.describe_setup()}
    if as_json:
        click.echo(json.dumps(d, indent=2))
    else:
        for k, v in d.items():
            click.echo(f"{k:10s} {v}")


if __name__ == "__main__":
    main()
