"""The live estimate: a small, fast run of the setup as you change it.

A couple of thousand ions in *quick* mode take a tenth of a second or so once the engine
is warm, which is enough for the range, straggling, peak and backscattered fraction to a
few per cent. Edits are collected for a moment (so typing an energy does not start a run
per key), a newer edit stops an older run, and nothing is saved. The engine itself is
loaded in the background just after the window appears.
"""

from __future__ import annotations

import copy
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

PREVIEW_IONS = 2000


def preview_job(d: dict):
    """The job for the estimate: the setup, in quick mode with a fixed seed and a few ions."""
    from .. import molecule
    from ..model import Job

    d = copy.deepcopy(d)
    for k in ("title", "notes", "tags", "sweep"):
        d.pop(k, None)
    d["output"] = {}
    sim = dict(d.get("simulation", {}))
    sp = str(d.get("ion", {}).get("species", ""))
    try:
        atoms = sum(f.count for f in molecule.parse_molecule(sp) or []) or 1
    except KeyError:
        atoms = 1
    keep = {k: sim[k] for k in ("stopping", "straggling", "flight_path", "depth_bins") if k in sim}
    d["simulation"] = dict(keep, mode="quick" if sim.get("mode") != "ions-only" else "ions-only",
                           ions=max(400, PREVIEW_IONS // atoms), seed=1)
    return Job.model_validate(d)


class PreviewWorker(QObject):
    ready = Signal(object, float)  # results, seconds
    failed = Signal(str)  # the setup cannot run as it is (the message says why)
    state = Signal(str)  # "starting", "running", "idle"
    engine_ready = Signal()
    _finished = Signal()  # from the worker thread, back to the window's thread

    def __init__(self, parent=None, delay_ms: int = 250):
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(delay_ms)
        self._timer.timeout.connect(self._start)
        self._finished.connect(self._after)
        self._pending = None
        self._gen = 0
        self._thread = None
        self._stop = None
        self.engine = False
        self._announced = False  # engine_ready sent
        self.paused = False
        self.enabled = True

    # ---------------------------------------------------------------- engine
    def start_engine(self):
        """Load (the first time ever: compile) the simulation kernel in the background."""
        if self.engine or (self._thread is not None and self._thread.is_alive()):
            return
        self.state.emit("starting")

        def work():
            try:
                from .. import Element, Ion, Job, Layer, Simulation, run

                run(Job(ion=Ion(species="B", energy_keV=1), target=[Layer(name="Si", thickness="20 nm",
                        elements=[Element(element="Si")])], simulation=Simulation(mode="ions-only", ions=1,
                                                                                  threads=1)))
            except Exception:
                pass
            self.engine = True
            self._finished.emit()

        self._thread = threading.Thread(target=work, daemon=True, name="strata-engine")
        self._thread.start()

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ---------------------------------------------------------------- requests
    def request(self, job_dict: dict):
        """Ask for an estimate of this setup (the latest request wins)."""
        if not self.enabled:
            return
        self._pending = job_dict
        self._gen += 1
        if self._stop is not None:
            self._stop.set()  # an older estimate is no longer wanted
        self._timer.start()

    def _start(self):
        if self.paused or self._pending is None or not self.engine or self.busy():
            return
        d, gen = self._pending, self._gen
        self._pending = None
        try:
            job = preview_job(d)
        except Exception as e:
            from .editor import friendly_error

            self.failed.emit(friendly_error(e))
            self.state.emit("idle")
            return
        stop = threading.Event()
        self._stop = stop
        self.state.emit("running")

        def work():
            from .. import run

            t0 = time.perf_counter()
            try:
                res = run(job, stop_event=stop)
            except Exception as e:  # noqa: BLE001 - shown as the estimate's status
                if not stop.is_set() and gen == self._gen:
                    self.failed.emit(str(e).strip().splitlines()[-1] if str(e).strip() else type(e).__name__)
            else:
                if not stop.is_set() and gen == self._gen:
                    self.ready.emit(res, time.perf_counter() - t0)
            self._finished.emit()

        self._thread = threading.Thread(target=work, daemon=True, name="strata-preview")
        self._thread.start()

    def _after(self):
        if self.engine and not self._announced:
            self._announced = True
            self.engine_ready.emit()
        if self._pending is not None and not self.paused:
            self._timer.start(0)
        elif not self.busy():
            self.state.emit("idle")

    def pause(self, on: bool):
        self.paused = on
        if on and self._stop is not None:
            self._stop.set()
        if not on and self._pending is not None:
            self._timer.start(0)
