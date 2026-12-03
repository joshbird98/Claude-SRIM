"""Time STRATA on the SRIM reference cases, on the same computer that ran SRIM.

SRIM's run times come from ``summary.csv`` in the reference results folder. Run this
script on that computer so both programs use the same hardware:

    python validation/speed_benchmark.py                 (uses srim_reference/results)
    python validation/speed_benchmark.py --single-thread
    python validation/speed_benchmark.py path/to/results_or_zip --cases R04,R07,D01

By default every case is run with all CPU threads (what a user gets). ``--single-thread``
also runs each case on one thread, which compares the per-core speed of the two programs.

Note: ``run_srim_batch.py`` runs several SRIM copies side by side, so each SRIM time is a
single-core time measured while other copies were running. For the cleanest SRIM numbers,
re-run a few cases on their own: ``python srim_reference/run_srim_batch.py --workers 1
--only R04,R07,D01 --force``.

Writes ``speed_benchmark.csv`` next to this script.
"""

from __future__ import annotations

import argparse
import csv
import os
import platform
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE))

import strata  # noqa: E402
from strata.trimin import read_trim_in  # noqa: E402
from srim_results import find_results  # noqa: E402

INVALID_SRIM_SECONDS = 5000.0  # longer runs were interrupted by the computer sleeping


def run_case(trim_in: Path, ions: int, threads: int) -> float:
    job = read_trim_in(trim_in)
    job.simulation.ions = ions
    job.simulation.threads = threads
    t0 = time.perf_counter()
    strata.run(job)
    return time.perf_counter() - t0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", nargs="?", default=None,
                    help="SRIM reference results folder or zip (default: srim_reference/results)")
    ap.add_argument("--cases", default="", help="comma-separated case IDs (default: all with a valid SRIM time)")
    ap.add_argument("--threads", type=int, default=0, help="threads for the main run (0 = all)")
    ap.add_argument("--single-thread", action="store_true", help="also time each case on one thread")
    ap.add_argument("--out", default=str(HERE / "speed_benchmark.csv"))
    args = ap.parse_args(argv)

    results = find_results(args.results)
    print(f"SRIM results: {results}")
    rows = list(csv.DictReader((results / "summary.csv").open()))
    wanted = {c for c in args.cases.split(",") if c}
    threads = args.threads or os.cpu_count() or 1
    print(f"Computer: {platform.processor() or platform.machine()}, {os.cpu_count()} logical CPUs, {platform.platform()}")
    print(f"STRATA {strata.__version__}, {threads} threads\n")

    # warm-up: compile the transport kernel once so it is not counted
    first = next(r for r in rows if (results / r["id"] / "TRIM.IN").is_file())
    run_case(results / first["id"] / "TRIM.IN", 20, 1)

    out = []
    hdr = f"{'case':5s} {'title':42s} {'ions':>6s} {'SRIM s':>9s} {'STRATA s':>9s} {'speed-up':>9s}"
    if args.single_thread:
        hdr += f" {'1-thread s':>10s} {'per core':>9s}"
    print(hdr)
    tot_s = tot_t = 0.0
    for r in rows:
        cid = r["id"]
        if wanted and cid not in wanted:
            continue
        trim_in = results / cid / "TRIM.IN"
        if r.get("status") != "ok" or not trim_in.is_file():
            continue
        srim_s = float(r["elapsed_s"])
        valid = srim_s < INVALID_SRIM_SECONDS
        ions = int(float(r["ions"]))
        t_all = run_case(trim_in, ions, threads)
        line = f"{cid:5s} {r['title'][:42]:42s} {ions:6d} {srim_s if valid else float('nan'):9.1f} {t_all:9.2f} " \
               f"{(srim_s / t_all) if valid else float('nan'):8.0f}x"
        rec = {"case": cid, "title": r["title"], "ions": ions, "srim_s": srim_s if valid else "",
               "strata_s": round(t_all, 3), "threads": threads, "speedup": round(srim_s / t_all, 1) if valid else ""}
        if args.single_thread:
            t1 = run_case(trim_in, ions, 1)
            line += f" {t1:10.2f} {(srim_s / t1) if valid else float('nan'):8.0f}x"
            rec.update({"strata_1thread_s": round(t1, 3), "speedup_per_core": round(srim_s / t1, 1) if valid else ""})
        if valid:
            tot_s += srim_s
            tot_t += t_all
        print(line, flush=True)
        out.append(rec)
    if tot_t > 0:
        print(f"\nTotal over cases with valid SRIM times: SRIM {tot_s / 60:.1f} min, STRATA {tot_t:.1f} s "
              f"({tot_s / tot_t:.0f} times faster)")
    if out:
        fields = max((list(rec) for rec in out), key=len)
        with open(args.out, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader()
            w.writerows(out)
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
