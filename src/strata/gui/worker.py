"""Background threads for runs and batches, so the window stays responsive.

The simulation kernel releases Python's lock while it works, so the interface keeps
running smoothly even with every core busy. Signals carry results back to the window.
"""

from __future__ import annotations

import threading
import time
import traceback

from PySide6.QtCore import QObject, Signal


class RunWorker(QObject):
    status = Signal(str)
    progress = Signal(int, int, float)  # ions done, total, seconds
    finished = Signal(object, object)  # Results, folder saved to (or None)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.stop_event = threading.Event()
        self.live = None
        self._thread = None
        self._last = 0.0

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, job, save_dir=None, formats=(), fluence=None):
        from ..core.runner import LiveTally

        self.stop_event.clear()
        self.live = LiveTally()
        self._thread = threading.Thread(target=self._work, args=(job, save_dir, list(formats), fluence), daemon=True)
        self._thread.start()

    def stop(self):
        self.stop_event.set()

    def _progress(self, done, total, elapsed):
        now = time.monotonic()
        if now - self._last > 0.1 or done >= total:
            self._last = now
            self.progress.emit(done, total, elapsed)

    def _work(self, job, save_dir, formats, fluence):
        try:
            from ..core import runner
            from ..core.prepare import prepare
            from ..results import Results

            self.status.emit("Preparing…" if runner._compiled else
                             "Starting the simulation engine (the very first run compiles it, which can take a minute)…")
            prep = prepare(job)
            data = runner.run_prepared(prep, progress=self._progress, stop_event=self.stop_event, live=self.live)
            res = Results(data)
            saved = None
            if save_dir and data.n_ions > 0:
                self.status.emit("Saving files…")
                from ..output import write_outputs

                write_outputs(res, save_dir, formats, fluence)
                saved = str(save_dir)
            self.finished.emit(res, saved)
        except Exception:
            self.failed.emit(traceback.format_exc())


class BatchWorker(QObject):
    status = Signal(str)
    progress = Signal(int, int, float)
    run_started = Signal(int, int, object)  # i, n, Job
    run_done = Signal(int, int, object)  # i, n, run record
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

    def start(self, source: dict, outdir, formats, fluence=None):
        self.stop_event.clear()
        self._thread = threading.Thread(target=self._work, args=(source, outdir, list(formats), fluence), daemon=True)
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

    def _work(self, source, outdir, formats, fluence):
        try:
            from ..batch import run_batch

            res = run_batch(source, outdir, formats=formats, fluence_cm2=fluence, progress=self._progress,
                            stop_event=self.stop_event,
                            on_run_start=lambda i, n, job: self.run_started.emit(i, n, job),
                            on_run_done=lambda i, n, run: self.run_done.emit(i, n, run),
                            live_factory=self._new_live)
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
