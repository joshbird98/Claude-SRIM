"""Background threads for runs and batches, so the window stays responsive.

The simulation kernel releases Python's lock while it works, so the interface keeps
running smoothly even with every core busy. Signals carry results back to the window.

A run hands its results over the moment the last ion is done (``computed``); its files
are then written by a separate saving thread (``saved``), so the results appear at once
and the next run can start while the last one is still being filed.
"""

from __future__ import annotations

import threading
import time
import traceback

from PySide6.QtCore import QObject, Signal

from .. import diagnostics as D


class RunWorker(QObject):
    status = Signal(str)
    progress = Signal(int, int, float)  # ions done, total, seconds
    computed = Signal(object)  # Results, as soon as the simulation ends (before any file is written)
    nothing = Signal()  # stopped before a single ion (or molecule) finished: no results
    saved = Signal(object, object, str)  # Results, folder, "library" or "export": the files are written
    save_failed = Signal(object, str, str)  # Results, error, "library" or "export"
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stop_event = threading.Event()
        self.live = None
        self._thread = None
        self._savers = []
        self._drawn = threading.Event()
        self._last = 0.0

    def results_drawn(self):
        """The window has drawn the results: writing the files can start without slowing that down."""
        self._drawn.set()

    def busy(self) -> bool:
        """A simulation is running (files still being written do not count)."""
        return self._thread is not None and self._thread.is_alive()

    def saving(self) -> bool:
        self._savers = [t for t in self._savers if t.is_alive()]
        return bool(self._savers)

    def wait_saved(self, timeout: float = 120.0) -> bool:
        """Wait for files still being written (before quitting). False if they are not done in time."""
        end = time.monotonic() + timeout
        for t in list(self._savers):
            t.join(max(0.0, end - time.monotonic()))
        return not self.saving()

    def start(self, job, save_dir=None, formats=(), fluence=None, meta=None):
        """meta: dict(project, experiment, label, notes, tags) to file the run in the library."""
        from ..core.runner import LiveTally

        self.stop_event.clear()
        self._drawn.clear()
        self.live = LiveTally()
        self._thread = threading.Thread(target=self._work, args=(job, save_dir, list(formats), fluence, meta),
                                        daemon=True, name="strata-run")
        self._thread.start()

    def stop(self):
        self.stop_event.set()

    def _progress(self, done, total, elapsed):
        now = time.monotonic()
        if now - self._last > 0.1 or done >= total:
            self._last = now
            self.progress.emit(done, total, elapsed)

    def _work(self, job, save_dir, formats, fluence, meta=None):
        try:
            from ..core import runner
            from ..core.prepare import prepare
            from ..results import Results

            runner.check_memory(job)
            self.status.emit("Preparing…" if runner._compiled else
                             "Starting the simulation engine (the very first run compiles it, which can take a minute)…")
            with D.span("run: simulate", ions=job.simulation.ions, mode=job.simulation.mode):
                if job.ion.is_molecule:
                    from ..molecule import run_molecular

                    res = run_molecular(job, progress=self._progress, stop_event=self.stop_event, live=self.live)
                else:
                    with D.span("run: prepare"):
                        prep = prepare(job)
                    raw = runner.run_prepared(prep, progress=self._progress, stop_event=self.stop_event, live=self.live)
                    with D.span("run: collect results"):
                        res = Results(raw)
        except Exception:
            if self.stop_event.is_set():  # e.g. a molecule stopped before its first atom finished
                self.nothing.emit()
            else:
                self.failed.emit(traceback.format_exc())
            if save_dir:
                import shutil

                shutil.rmtree(save_dir, ignore_errors=True)
            return
        try:  # here, not in the window's thread, which then only reads the answers when it shows the results
            with D.span("run: statistics"):
                res.summary()  # range statistics (and for a molecule, the distances between its atoms) are kept
                if fluence and getattr(res, "is_molecular", False):
                    res.precompute(fluence)  # the nearest neighbours at the fluence
        except Exception:
            pass  # the results view asks again and shows what went wrong
        self.computed.emit(res)
        if save_dir and res.n_ions > 0:
            self._drawn.wait(3.0)  # let the window draw the results first
            self.save(res, save_dir, formats, fluence, meta)
        elif save_dir:
            import shutil

            shutil.rmtree(save_dir, ignore_errors=True)  # stopped before any ion finished

    def save(self, res, folder, formats, fluence, meta=None, kind="library"):
        """Write a finished run's files in the background: into the library (meta = project, experiment,
        label, notes, tags) or, with meta None, as a plain export. Emits saved or save_failed."""

        def work():
            try:
                with D.span(f"save: {kind}", formats=",".join(formats)):
                    if meta is not None:
                        from ..library import save_run

                        save_run(res, folder, formats, fluence, **meta)
                    else:
                        from ..output import write_outputs

                        write_outputs(res, folder, formats, fluence)
            except Exception:
                self.save_failed.emit(res, traceback.format_exc(), kind)
            else:
                self.saved.emit(res, str(folder), kind)

        t = threading.Thread(target=work, daemon=True, name="strata-save")
        self._savers.append(t)
        t.start()


class BatchWorker(QObject):
    status = Signal(str)
    progress = Signal(int, int, float)
    run_started = Signal(int, int, object)  # i, n, Job
    run_done = Signal(int, int, object)  # i, n, run record (as soon as it is simulated)
    run_saved = Signal(int, int, object)  # i, n, run record: its files are written (while the next run simulates)
    stage = Signal(str)  # after the last run: what is being written
    finished = Signal(object)  # BatchResult
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stop_event = threading.Event()
        self.live = None
        self._thread = None
        self._last = 0.0

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, source: dict, outdir, formats, fluence=None, meta=None):
        self.stop_event.clear()
        self._thread = threading.Thread(target=self._work, args=(source, outdir, list(formats), fluence, meta),
                                        daemon=True, name="strata-batch")
        self._thread.start()

    def stop(self):
        self.stop_event.set()

    def _progress(self, done, total, elapsed):
        now = time.monotonic()
        if now - self._last > 0.1 or done >= total:
            self._last = now
            self.progress.emit(done, total, elapsed)

    def _new_live(self):
        from ..core.runner import LiveTally

        self.live = LiveTally()
        return self.live

    def _work(self, source, outdir, formats, fluence, meta=None):
        try:
            from ..batch import run_batch

            t0 = time.time()
            res = run_batch(source, outdir, formats=formats, fluence_cm2=fluence, progress=self._progress,
                            stop_event=self.stop_event,
                            on_run_start=lambda i, n, job: self.run_started.emit(i, n, job),
                            on_run_done=lambda i, n, run: self.run_done.emit(i, n, run),
                            on_run_saved=lambda i, n, run: self.run_saved.emit(i, n, run),
                            on_status=self.stage.emit, live_factory=self._new_live)
            if meta is not None:
                from pathlib import Path

                from ..library import RUN_META, batch_meta, write_json

                if res.runs:
                    write_json(Path(outdir) / RUN_META, batch_meta(res, elapsed_s=time.time() - t0, **meta))
                else:
                    import shutil

                    shutil.rmtree(outdir, ignore_errors=True)
            self.finished.emit(res)
        except Exception:
            self.failed.emit(traceback.format_exc())


def warm_up():
    """Load (or, the first time, compile) the simulation kernel in the background."""

    def work():
        try:
            from .. import Element, Ion, Job, Layer, Simulation, run

            run(Job(ion=Ion(species="B", energy_keV=1), target=[Layer(name="Si", thickness="20 nm",
                    elements=[Element(element="Si")])], simulation=Simulation(mode="ions-only", ions=1, threads=1)))
        except Exception:
            pass

    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t
