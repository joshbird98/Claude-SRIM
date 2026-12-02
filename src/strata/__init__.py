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

__version__ = "0.1.0"

from .model import Element, Ion, Job, Layer, Output, Simulation  # noqa: E402


def run(job, progress=None, stop_event=None):
    """Run a simulation and return a :class:`strata.results.Results`.

    ``job`` may be a :class:`Job`, a dict, or a path to a TOML/JSON job file or a SRIM
    ``TRIM.IN`` file. ``progress(done, total, elapsed_s)`` is called as ions finish.
    """
    from .core.prepare import prepare
    from .core.runner import run_prepared
    from .io import load_job
    from .results import Results

    if not isinstance(job, Job):
        job = load_job(job)
    prep = prepare(job)
    data = run_prepared(prep, progress=progress, stop_event=stop_event)
    return Results(data)


__all__ = ["Element", "Ion", "Job", "Layer", "Output", "Simulation", "run", "__version__"]
