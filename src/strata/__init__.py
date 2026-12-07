"""STRATA - Stopping and TRAnsport of ions Through Amorphous targets.

A multi-core reimplementation of the physics used by SRIM/TRIM.

Quick start::

    import strata
    job = strata.Job(
        ion=strata.Ion(species="B", energy_keV=50),
        target=[strata.Layer(name="Si", thickness="600 nm", elements=[strata.Element(element="Si")])],
        simulation=strata.Simulation(mode="quick", ions=20000),
    )
    res = strata.run(job)
    print(res.summary()["projected_range_A"])
"""

from __future__ import annotations

__version__ = "0.6.0"

from . import diagnostics  # noqa: E402,F401  (first: with recording on, it times every import after it)
from .model import Element, Ion, Job, Layer, Output, Simulation  # noqa: E402


def run(job, progress=None, stop_event=None, live=None):
    """Run a simulation and return a :class:`strata.results.Results`.

    ``job`` may be a :class:`Job`, a dict, or a path to a TOML/JSON job file or a SRIM
    ``TRIM.IN`` file. ``progress(done, total, elapsed_s)`` is called as ions finish;
    setting ``stop_event`` (a ``threading.Event``) ends the run early with the ions
    finished so far. ``live`` (a :class:`strata.core.runner.LiveTally`) gives access to
    the partial results while the run is going, for live plots.

    A molecular ion (``N2``, ``13CO2``...) returns a :class:`strata.molecule.MolecularResults`:
    each kind of atom is simulated with its share of the energy, ``simulation.ions`` molecules.
    """
    from .core.prepare import prepare
    from .core.runner import check_memory, run_prepared
    from .io import load_job
    from .results import Results

    if not isinstance(job, Job):
        job = load_job(job)
    check_memory(job)  # before anything is allocated: running out part-way can freeze the computer
    if job.ion.is_molecule:
        from .molecule import run_molecular

        return run_molecular(job, progress=progress, stop_event=stop_event, live=live)
    prep = prepare(job)
    data = run_prepared(prep, progress=progress, stop_event=stop_event, live=live)
    return Results(data)


def run_batch(sources, outdir=None, **kw):
    """Run a batch: one or more job files with optional ``[sweep]`` tables (or Job objects).

    Writes each run to ``<outdir>/runs/<id>/`` plus ``batch_summary.csv/.xlsx/.json`` and
    ``batch_report.html``; returns a :class:`strata.batch.BatchResult`.
    """
    from .batch import run_batch as _rb

    return _rb(sources, outdir, **kw)


__all__ = ["Element", "Ion", "Job", "Layer", "Output", "Simulation", "run", "run_batch", "__version__"]
