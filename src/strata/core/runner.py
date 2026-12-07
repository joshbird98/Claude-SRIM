"""Run a prepared job on all CPU cores."""

from __future__ import annotations

import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .. import diagnostics as D
from . import kernel as K
from .prepare import E_GRID_MIN, GRID_PER_DECADE, Prepared

_compile_lock = threading.Lock()

_compiled = False


def _call(prep: Prepared, i0, i1, seed, tally, scal, ion_rec, stack, sput_buf, sput_n):
    a = prep.arrays
    K.transport(
        i0, i1, seed,
        a["E0"], a["cos_a"], a["sin_a"],
        a["layer_x1"], a["layer_N"], a["layer_pmax0"], a["layer_ls0"], a["layer_atom_start"], a["layer_atom_n"],
        a["atom_Z"], a["atom_M"], a["atom_Ed"], a["atom_El"], a["atom_Es"], a["atom_cumfrac"],
        a["sp_Z"], a["sp_row"],
        a["pair_a"], a["pair_f"], a["pair_gamma"], a["pair_mr"],
        a["fp_a"], a["fp_f"], a["fp_epsdg"],
        a["se_tab"], a["om_tab"], a["lnE0"], a["inv_dlnE"], a["nE"],
        a["mode"], a["fp_algo"], a["straggling"], a["sp_Ef"], a["atom_Er"],
        a["kd_const"], a["eps_const"], a["nrt_average_Ed"],
        a["rand_first"], a["sub_follow"], a["sub_depth"], a["qc_tdam_rule"], a["de_frac_max"], a["sp_Efast"],
        a["inv_bin"], a["nbins"], tally, scal, ion_rec, stack, sput_buf, sput_n,
    )


class RunData:
    """Raw accumulated results of a run (before analysis)."""

    def __init__(self, prep: Prepared, n_ions, threads):
        self.prep = prep
        self.n_ions = n_ions
        self.threads = threads
        nb = prep.arrays["nbins"]
        self.tally = np.zeros((prep.n_rows, nb))
        self.tally_sq = np.zeros((prep.n_rows, nb))  # sum over chunks of (chunk mean)^2 * chunk size
        self.scal = np.zeros(prep.n_scalars)
        # per-chunk totals squared (/ chunk size), for standard errors of depth-integrated values
        self.tally_tot_sq = np.zeros(prep.n_rows)
        self.scal_sq = np.zeros(prep.n_scalars)
        self.ion_rec = np.zeros((n_ions, 8))
        self.sputtered = np.zeros((0, 8))
        self.elapsed_s = 0.0
        self.n_chunks = 0


def default_threads() -> int:
    return max(1, os.cpu_count() or 1)


def effective_threads(requested: int, n_ions: int) -> int:
    """Threads a run uses: all cores for 0, never more than four per core (each one keeps its own buffers)
    nor more than there are ions."""
    cores = default_threads()
    return max(1, min(requested or cores, 4 * cores, n_ions))


# Bytes per ion record at the peak of a run: the record itself (8 doubles), the stopped ions' coordinates
# for the statistics, and the single-precision copy written to the library.
BYTES_PER_ION = 64 + 40 + 32


def memory_estimate(job) -> dict:
    """What a run needs in memory at its peak, in bytes, by part: {'ions', 'stacks', 'sputter', 'tallies',
    'tables', 'total'}. An estimate (within a few tens of percent), not counting the program itself."""
    sim = job.simulation
    frags = job.ion.fragments()
    atoms_per_ion = sum(f.count for f in frags) if frags else 1
    biggest = max((f.count for f in frags), default=1)  # the fragments run one after another
    threads = effective_threads(sim.threads, sim.ions * biggest)
    n_atoms = sum(len(L.elements) for L in job.target)
    n_rows = K.N_FIXED_ROWS + K.ROWS_PER_ATOM * n_atoms
    kinds = len({e.element for L in job.target for e in L.elements}) + atoms_per_ion
    e_max = max((f.energy_keV for f in frags), default=job.ion.energy_keV) * 1000.0
    n_e = int(math.log10(max(e_max * 1.05, 100.0) / E_GRID_MIN) * GRID_PER_DECADE) + 2
    cascade = sim.mode in ("full", "monolayer")
    parts = {
        "ions": sim.ions * atoms_per_ion * BYTES_PER_ION,
        "stacks": threads * sim.max_recoils * K.STACK_COLS * 8 if cascade else 0,
        "sputter": max(1000 * threads, sim.max_sputter_records) * 8 * 8 if cascade else 0,
        "tallies": (3 * threads + 2) * n_rows * sim.depth_bins * 8,
        "tables": 2 * kinds * len(job.target) * n_e * 8,
    }
    parts["total"] = sum(parts.values())
    return parts


class RunTooBig(MemoryError):
    """A run would need more memory than the computer has."""


def _bytes(b) -> str:
    return f"{b / 1024:.0f} kB" if b >= 10_000 else f"{b} bytes"


def _gb(b) -> str:
    return f"{b / 2**30:.1f} GB" if b >= 2**30 else f"{b / 2**20:.0f} MB"


def check_memory(job, fraction: float = 0.9) -> dict:
    """Raise RunTooBig (with what to change) if the run would need more than ``fraction`` of the computer's
    memory; returns the estimate otherwise. Used before every run: running out of memory part-way through
    can freeze the whole computer while it pages, or end with a crash and nothing saved."""
    est = memory_estimate(job)
    total, _ = D.memory_info()
    if total and est["total"] > fraction * total:
        sim = job.simulation
        advice = {
            "ions": "Use fewer {}: each needs about {} here. For more statistics, run it several times with "
                    "different seeds instead".format("molecules" if job.ion.is_molecule else "ions",
                                                     _bytes(est["ions"] // max(sim.ions, 1))),
            "stacks": f"Lower the cascade stack size (simulation.max_recoils, now {sim.max_recoils:,}): each thread "
                      "keeps a stack that big",
            "sputter": f"Lower the number of sputtered atoms recorded (simulation.max_sputter_records, now "
                       f"{sim.max_sputter_records:,})",
            "tallies": f"Use fewer depth intervals (now {sim.depth_bins:,}) or fewer threads",
            "tables": "Use fewer layers",
        }[max((k for k in est if k != "total"), key=est.get)]
        raise RunTooBig(f"This run would need about {_gb(est['total'])} of memory, but the computer has "
                        f"{_gb(total)}. {advice}.")
    return est


LIVE_MAX_IONS = 200_000  # ion records in a live preview (the depth profiles always use every finished ion)


class LiveTally:
    """A view of a run while it is in progress, for live plots.

    Pass one to :func:`run_prepared`; :meth:`snapshot` can then be called from any
    thread. The arrays are read while workers write them, so a snapshot can be very
    slightly inconsistent; that is fine for a preview, never for final results.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._tallies = []
        self._scalars = []
        self._ion_rec = None
        self._completed = None
        self.prep = None
        self.done = 0
        self.total = 0
        self.threads = 0
        self.t0 = 0.0
        self.fragment = None  # (k, n, species) while the fragments of a molecule run one by one

    def reset(self, fragment=None):
        """Forget the previous run (the next fragment of a molecule is starting)."""
        with self._lock:
            self._tallies, self._scalars = [], []
            self._ion_rec = self._completed = self.prep = None
            self.done = self.total = 0
            self.fragment = fragment

    def _attach(self, prep, data, completed, total, threads):
        with self._lock:
            self.prep = prep
            self._ion_rec = data.ion_rec
            self._completed = completed
            self.total = total
            self.threads = threads
            self.t0 = time.time()

    def _register(self, tally, scal):
        with self._lock:
            self._tallies.append(tally)
            self._scalars.append(scal)

    def snapshot(self):
        """A :class:`RunData` of the ions finished so far, or None before the first ions finish."""
        with self._lock:
            prep, tallies, scalars = self.prep, list(self._tallies), list(self._scalars)
            rec, completed, done = self._ion_rec, self._completed, self.done
        if prep is None or not tallies or done == 0:
            return None
        data = RunData(prep, 0, self.threads)
        data.tally = sum(t.copy() for t in tallies)
        data.scal = sum(c.copy() for c in scalars)
        n = completed.size
        step = max(1, n // LIVE_MAX_IONS)
        if step == 1:
            data.ion_rec = rec[completed.copy()].copy()
        else:  # a big run: an even sample of the finished ions is plenty for a preview, and copying every
            # record (64 bytes an ion) several times a second would double the run's memory
            pick = np.arange(0, n, step)
            data.ion_rec = rec[pick[completed[pick]]].copy()
        data.n_ions = int(completed.sum())
        data.n_chunks = 2
        data.elapsed_s = time.time() - self.t0
        return data


def run_prepared(prep: Prepared, progress=None, stop_event=None, live=None) -> RunData:
    global _compiled
    sim = prep.job.simulation
    n = sim.ions
    threads = effective_threads(sim.threads, n)
    nb = prep.arrays["nbins"]

    # Compile once (single-threaded) before fanning out.
    with _compile_lock:
        if not _compiled:
            t = np.zeros((prep.n_rows, nb))
            sc = np.zeros(prep.n_scalars)
            rec = np.zeros((1, 8))
            st = np.zeros((1000, K.STACK_COLS))
            sb = np.zeros((10, 8))
            sn = np.zeros(1, dtype=np.int64)
            _call(prep, 0, 1, 987654321, t, sc, rec, st, sb, sn)
            _compiled = True

    data = RunData(prep, n, threads)
    chunk = int(min(2000, max(20, n // (threads * 20))))
    starts = list(range(0, n, chunk))
    next_idx = [0]
    idx_lock = threading.Lock()
    done = [0]
    completed = np.zeros(n, dtype=bool)
    t0 = time.time()
    # Recoils are followed (and can be sputtered) only with full cascades: quick and ions-only runs need no
    # recoil stack or sputter records (a stack is ~36 MB per thread at the default size)
    cascade = sim.mode in ("full", "monolayer")
    stack_rows = sim.max_recoils if cascade else 16
    sput_cap = max(1000, sim.max_sputter_records // threads) if cascade else 16
    if live is not None:
        live._attach(prep, data, completed, n, threads)

    def worker():
        tally = np.zeros((prep.n_rows, nb))
        tally_sq = np.zeros((prep.n_rows, nb))
        ctally = np.zeros((prep.n_rows, nb))
        scal = np.zeros(prep.n_scalars)
        cscal = np.zeros(prep.n_scalars)
        tot_sq = np.zeros(prep.n_rows)
        scal_sq = np.zeros(prep.n_scalars)
        stack = np.zeros((stack_rows, K.STACK_COLS))
        if live is not None:
            live._register(tally, scal)
        sput_buf = np.zeros((sput_cap, 8))
        sput_n = np.zeros(1, dtype=np.int64)
        n_chunks = 0
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            with idx_lock:
                if next_idx[0] >= len(starts):
                    break
                i0 = starts[next_idx[0]]
                next_idx[0] += 1
            i1 = min(n, i0 + chunk)
            ctally[:] = 0.0
            cscal[:] = 0.0
            _call(prep, i0, i1, sim.seed, ctally, cscal, data.ion_rec[i0:i1], stack, sput_buf, sput_n)
            tally += ctally
            scal += cscal
            m = i1 - i0
            tally_sq += ctally * ctally / m
            ct = ctally.sum(axis=1)
            tot_sq += ct * ct / m
            scal_sq += cscal * cscal / m
            n_chunks += 1
            with idx_lock:
                completed[i0:i1] = True
                done[0] += m
                if live is not None:
                    live.done = done[0]
                if progress is not None:
                    progress(done[0], n, time.time() - t0)
        return tally, tally_sq, scal, sput_buf[: sput_n[0]].copy(), n_chunks, tot_sq, scal_sq

    with D.span("run: kernel", ions=n, threads=threads):
        with ThreadPoolExecutor(max_workers=threads, thread_name_prefix="strata-sim") as ex:
            futs = [ex.submit(worker) for _ in range(threads)]
            parts = [f.result() for f in futs]

    for tally, tally_sq, scal, sput, nc, tot_sq, scal_sq in parts:
        data.tally += tally
        data.tally_sq += tally_sq
        data.tally_tot_sq += tot_sq
        data.scal_sq += scal_sq
        data.scal += scal
        data.n_chunks += nc
        if len(sput):
            data.sputtered = np.vstack([data.sputtered, sput])
    data.n_ions = int(completed.sum())
    if data.n_ions < n:
        data.ion_rec = data.ion_rec[completed]
    data.elapsed_s = time.time() - t0
    return data
