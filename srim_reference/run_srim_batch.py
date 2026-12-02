"""Run the STRATA reference test matrix through SRIM-2013 in batch mode.

Usage (from a Windows command prompt in this folder):

    python run_srim_batch.py --srim "C:\\SRIM-2013"

Useful options:

    --workers 3          number of SRIM copies to run in parallel (default: cores-1, max 4)
    --only R04,R07,S     run only these case IDs / ID prefixes
    --ion-scale 0.05     scale every ion count (0.05 = quick smoke test)
    --skip-trim          only run the SR Module stopping spot-checks
    --skip-stopping      only run the TRIM cases
    --force              re-run cases that already finished
    --timeout-min 360    give up on a single case after this many minutes

The script never modifies your SRIM installation: it copies it into
``work/worker_N`` folders and runs TRIM / SR Module there, using SRIM's own
batch mode (TRIM.IN + TRIMAUTO=1, and SR.IN for SR Module).

Results go to ``results/``; finished cases are skipped on re-runs, so you can
stop and restart at any time. When everything is done a zip file is written
next to this script - send that back.

Only the Python standard library is needed (Python 3.8+).
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import json
import os
import platform
import queue
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES_DIR = HERE / "cases"
STOPPING_DIR = HERE / "stopping"

TRIM_OUTPUT_FILES = [
    "TDATA.txt", "RANGE.txt", "RANGE_3D.txt", "VACANCY.txt", "NOVAC.txt", "IONIZ.txt",
    "PHONON.txt", "E2RECOIL.txt", "LATERAL.txt", "BACKSCAT.txt", "TRANSMIT.txt",
    "SPUTTER.txt", "COLLISON.txt", "TRIMOUT.txt", "EXYZ.txt",
]

COMMON_SRIM_LOCATIONS = [
    r"C:\SRIM-2013", r"C:\SRIM 2013", r"C:\SRIM", r"C:\SRIM2013",
    r"C:\Program Files (x86)\SRIM-2013", r"C:\Program Files\SRIM-2013",
    r"C:\Program Files (x86)\SRIM", r"C:\Program Files\SRIM",
]

print_lock = threading.Lock()


def log(msg: str, logfile: Path | None = None):
    stamp = dt.datetime.now().strftime("%H:%M:%S")
    line = f"[{stamp}] {msg}"
    with print_lock:
        print(line, flush=True)
        if logfile is not None:
            with open(logfile, "a", encoding="utf-8") as f:
                f.write(line + "\n")


# ---------------------------------------------------------------------------
# SRIM installation helpers
# ---------------------------------------------------------------------------
def find_srim(user_path: str | None) -> Path:
    candidates = []
    if user_path:
        candidates.append(Path(user_path))
    home = Path.home()
    candidates += [Path(p) for p in COMMON_SRIM_LOCATIONS]
    for sub in ["SRIM-2013", "SRIM 2013", "SRIM"]:
        for base in [home, home / "Desktop", home / "Downloads", home / "Documents"]:
            candidates.append(base / sub)
    for c in candidates:
        if (c / "TRIM.exe").is_file() or (c / "TRIM.EXE").is_file():
            return c
    if user_path:
        raise SystemExit(
            f"Could not find TRIM.exe in '{user_path}'. Point --srim at the folder that contains TRIM.exe."
        )
    raise SystemExit(
        "Could not find your SRIM installation. Re-run with --srim \"C:\\path\\to\\SRIM-2013\" "
        "(the folder that contains TRIM.exe)."
    )


def find_exe(folder: Path, names) -> Path | None:
    if not folder.is_dir():
        return None
    lower = {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
    for n in names:
        if n.lower() in lower:
            return lower[n.lower()]
    return None


def find_srmodule(srim: Path) -> Path | None:
    for sub in ["SR Module", "SRModule", "SR_Module", "srmodule"]:
        d = srim / sub
        exe = find_exe(d, ["SRModule.exe", "SR Module.exe", "SR_Module.exe"])
        if exe:
            return exe
        if d.is_dir():
            for p in d.iterdir():
                if p.suffix.lower() == ".exe" and "module" in p.name.lower():
                    return p
    return None


def make_worker_copy(srim: Path, dest: Path):
    """Copy the SRIM installation, skipping bulky old outputs."""
    if dest.exists():
        return

    def ignore(dirpath, names):
        d = Path(dirpath)
        if d.name in ("SRIM Outputs", "SRIM Restore"):
            return names  # copy the folder itself but not its old contents
        return []

    shutil.copytree(srim, dest, ignore=ignore)
    (dest / "SRIM Outputs").mkdir(exist_ok=True)
    (dest / "SRIM Restore").mkdir(exist_ok=True)


def popen_kwargs():
    """Start SRIM minimised and at below-normal priority so the laptop stays usable."""
    kw = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        kw["startupinfo"] = si
        kw["creationflags"] = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    return kw


def run_exe(exe: Path, cwd: Path, timeout_s: float) -> tuple[str, int | None]:
    proc = subprocess.Popen([str(exe)], cwd=str(cwd), **popen_kwargs())
    try:
        rc = proc.wait(timeout=timeout_s)
        return "finished", rc
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        return "timeout", None


# ---------------------------------------------------------------------------
# TRIM cases
# ---------------------------------------------------------------------------
def crlf(text: str) -> str:
    """SRIM expects Windows line endings; normalise whatever git gave us."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")


def scaled_trim_in(text: str, scale: float) -> tuple[str, int]:
    """Scale the ion count (and autosave) on line 3 of TRIM.IN."""
    lines = crlf(text).split("\r\n")
    fields = lines[2].split()
    n = int(fields[4])
    if scale != 1.0:
        n = max(10, int(round(n * scale)))
        fields[4] = str(n)
        fields[6] = str(n)
        lines[2] = " ".join(fields)
    return "\r\n".join(lines), n


def clear_trim_outputs(work: Path):
    for d in [work, work / "SRIM Outputs"]:
        for name in TRIM_OUTPUT_FILES:
            p = d / name
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass


def collect_trim_outputs(work: Path, dest: Path, t_start: float) -> list:
    found = []
    for d in [work / "SRIM Outputs", work]:
        if not d.is_dir():
            continue
        names = {p.name.lower(): p for p in d.iterdir() if p.is_file()}
        for name in TRIM_OUTPUT_FILES:
            p = names.get(name.lower())
            if p is None or name in found:
                continue
            if p.stat().st_mtime >= t_start - 5:
                shutil.copy2(p, dest / name)
                found.append(name)
    restore = work / "SRIM Restore"
    if restore.is_dir():
        rdest = dest / "SRIM Restore"
        for p in restore.iterdir():
            if p.is_file() and p.stat().st_mtime >= t_start - 5:
                rdest.mkdir(exist_ok=True)
                shutil.copy2(p, rdest / p.name)
    return found


def run_trim_case(case: dict, work: Path, results: Path, args, logfile: Path) -> dict:
    cid = case["id"]
    dest = results / cid
    dest.mkdir(parents=True, exist_ok=True)
    text = (CASES_DIR / cid / "TRIM.IN").read_bytes().decode("ascii")
    text, n_ions = scaled_trim_in(text, args.ion_scale)

    trim_exe = find_exe(work, ["TRIM.exe"])
    clear_trim_outputs(work)
    (work / "TRIM.IN").write_bytes(text.encode("ascii"))
    (work / "TRIMAUTO").write_bytes(b"1\r\n\r\nSee TRIMAUTO.txt for details\r\n")
    (dest / "TRIM.IN").write_bytes(text.encode("ascii"))

    log(f"START {cid}  {case['title']}  ({n_ions} ions, worker {work.name})", logfile)
    t0 = time.time()
    status, rc = run_exe(trim_exe, work, args.timeout_min * 60)
    elapsed = time.time() - t0
    found = collect_trim_outputs(work, dest, t0)
    if status == "finished" and not found:
        status = "no-output"
    elif status == "finished":
        status = "ok"
    info = {
        "id": cid,
        "title": case["title"],
        "status": status,
        "return_code": rc,
        "ions": n_ions,
        "ion_scale": args.ion_scale,
        "elapsed_s": round(elapsed, 2),
        "ions_per_s": round(n_ions / elapsed, 3) if elapsed > 0 else None,
        "files": found,
        "worker": work.name,
        "finished_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    (dest / "run_info.json").write_text(json.dumps(info, indent=2))
    log(f"{status.upper():9s} {cid}  {elapsed/60:.1f} min  files: {', '.join(found) or 'none'}", logfile)
    return info


# ---------------------------------------------------------------------------
# SR Module stopping spot-checks
# ---------------------------------------------------------------------------
def run_sr_job(job: dict, work: Path, results: Path, args, logfile: Path) -> dict:
    jid = job["id"]
    dest_dir = results / "stopping"
    dest_dir.mkdir(parents=True, exist_ok=True)
    srmod = find_srmodule(work)
    srdir = srmod.parent
    out = srdir / "SR_OUTPUT.txt"
    if out.exists():
        out.unlink()
    sr_text = crlf((STOPPING_DIR / f"{jid}.IN").read_bytes().decode("ascii"))
    (srdir / "SR.IN").write_bytes(sr_text.encode("ascii"))
    t0 = time.time()
    status, rc = run_exe(srmod, srdir, 120)
    elapsed = time.time() - t0
    if out.exists():
        shutil.copy2(out, dest_dir / f"{jid}.txt")
        status = "ok"
    elif status == "finished":
        # some SRIM versions name the file differently: grab any new .txt
        new = []
        for d in [srdir, work / "SRIM Outputs"]:
            if d.is_dir():
                new += [p for p in d.iterdir() if p.is_file() and p.suffix.lower() == ".txt"
                        and p.stat().st_mtime >= t0 - 2]
        if new:
            shutil.copy2(new[0], dest_dir / f"{jid}.txt")
            status = "ok"
        else:
            status = "no-output"
    return {"id": jid, "status": status, "elapsed_s": round(elapsed, 2)}


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def select(items, only):
    if not only:
        return items
    keys = [k.strip().upper() for k in only.split(",") if k.strip()]
    return [it for it in items if any(it["id"].upper() == k or it["id"].upper().startswith(k) for k in keys)]


def system_info(srim: Path) -> dict:
    info = {
        "python": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "srim_folder": str(srim),
        "date": dt.datetime.now().isoformat(timespec="seconds"),
    }
    for vf in [srim / "VERSION", srim / "SR Module" / "VERSION"]:
        if vf.is_file():
            try:
                info["srim_version_file"] = vf.read_text(errors="replace")[:2000]
                break
            except OSError:
                pass
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--srim", help="SRIM-2013 folder (the one containing TRIM.exe)")
    default_workers = max(1, min(4, (os.cpu_count() or 2) // 2 - 1 if (os.cpu_count() or 2) > 4 else 1))
    ap.add_argument("--workers", type=int, default=default_workers)
    ap.add_argument("--only", default="", help="comma-separated case IDs or prefixes, e.g. R04,D,S01")
    ap.add_argument("--ion-scale", type=float, default=1.0)
    ap.add_argument("--timeout-min", type=float, default=360.0)
    ap.add_argument("--skip-trim", action="store_true")
    ap.add_argument("--skip-stopping", action="store_true")
    ap.add_argument("--force", action="store_true", help="re-run finished cases")
    ap.add_argument("--results", default=None, help="results folder (default: results, or results_smoketest when --ion-scale != 1)")
    ap.add_argument("--workdir", default=str(HERE / "work"))
    ap.add_argument("--no-zip", action="store_true")
    args = ap.parse_args(argv)

    if os.name != "nt":
        print("Note: this script is meant to run on Windows next to a SRIM-2013 installation.")

    srim = find_srim(args.srim)
    if args.results is None:
        args.results = str(HERE / ("results" if args.ion_scale == 1.0 else "results_smoketest"))
    results = Path(args.results)
    results.mkdir(parents=True, exist_ok=True)
    logfile = results / "run_log.txt"
    log(f"SRIM folder: {srim}", logfile)
    (results / "system.json").write_text(json.dumps(system_info(srim), indent=2))

    cases = select(json.loads((CASES_DIR / "manifest.json").read_text()), args.only)
    sr_jobs = select(json.loads((STOPPING_DIR / "manifest.json").read_text()), args.only)
    if args.skip_trim:
        cases = []
    if args.skip_stopping:
        sr_jobs = []
    if find_srmodule(srim) is None and sr_jobs:
        log("SR Module not found in your SRIM folder - skipping stopping spot-checks.", logfile)
        sr_jobs = []

    if not args.force:
        def done(cid):
            f = results / cid / "run_info.json"
            if not f.is_file():
                return False
            info = json.loads(f.read_text())
            return info.get("status") == "ok" and float(info.get("ion_scale", 1.0)) == args.ion_scale
        skipped = [c["id"] for c in cases if done(c["id"])]
        cases = [c for c in cases if not done(c["id"])]
        if skipped:
            log(f"Skipping {len(skipped)} cases that already finished: {', '.join(skipped)}", logfile)
        sr_jobs = [j for j in sr_jobs if not (results / "stopping" / f"{j['id']}.txt").is_file()]

    n_workers = max(1, args.workers)
    log(f"{len(cases)} TRIM cases and {len(sr_jobs)} SR Module jobs to run on {n_workers} worker(s).", logfile)
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    workers = []
    for k in range(n_workers):
        w = workdir / f"worker_{k + 1}"
        make_worker_copy(srim, w)
        workers.append(w)
    pool_q: "queue.Queue[Path]" = queue.Queue()
    for w in workers:
        pool_q.put(w)

    fail_state = {"consecutive": 0, "abort": False}
    fail_lock = threading.Lock()

    def with_worker(fn, item):
        if fail_state["abort"]:
            return {"id": item["id"], "status": "skipped"}
        w = pool_q.get()
        try:
            return fn(item, w, results, args, logfile)
        except Exception as exc:  # keep the batch going
            log(f"ERROR {item['id']}: {exc!r}", logfile)
            return {"id": item["id"], "status": "error", "error": repr(exc)}
        finally:
            pool_q.put(w)

    t_start = time.time()
    summary = []
    if sr_jobs:
        log("Running SR Module stopping spot-checks (quick)...", logfile)
        first = with_worker(run_sr_job, sr_jobs[0])
        if first["status"] != "ok":
            log("SR Module test job failed - skipping the stopping spot-checks.", logfile)
            sr_results = [first]
        else:
            with cf.ThreadPoolExecutor(max_workers=n_workers) as ex:
                sr_results = [first] + list(ex.map(lambda j: with_worker(run_sr_job, j), sr_jobs[1:]))
        ok = sum(r["status"] == "ok" for r in sr_results)
        log(f"SR Module: {ok}/{len(sr_results)} tables written.", logfile)
        if ok == 0:
            log("SR Module produced no output; the TRIM cases will still run.", logfile)

    if cases:
        # longest jobs first keeps the workers busy until the end
        cases.sort(key=lambda c: (-c["mode"], -c["ions"]))
        with cf.ThreadPoolExecutor(max_workers=n_workers) as ex:
            futs = [ex.submit(with_worker, run_trim_case, c) for c in cases]
            for i, fut in enumerate(cf.as_completed(futs), start=1):
                info = fut.result()
                summary.append(info)
                with fail_lock:
                    if info.get("status") in ("ok", "skipped"):
                        fail_state["consecutive"] = 0 if info.get("status") == "ok" else fail_state["consecutive"]
                    else:
                        fail_state["consecutive"] += 1
                        if fail_state["consecutive"] >= 3 and not fail_state["abort"]:
                            fail_state["abort"] = True
                            log("Three cases in a row failed - stopping. Check run_log.txt and the "
                                "troubleshooting section of README.md.", logfile)
                log(f"Progress: {i}/{len(cases)} cases done", logfile)

    # summary over everything in results/ (including earlier sessions)
    rows = []
    for p in sorted(results.glob("*/run_info.json")):
        rows.append(json.loads(p.read_text()))
    with open(results / "summary.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        wr.writerow(["id", "title", "status", "ions", "elapsed_s", "ions_per_s", "files"])
        for r in rows:
            wr.writerow([r["id"], r.get("title", ""), r["status"], r.get("ions"), r.get("elapsed_s"),
                         r.get("ions_per_s"), " ".join(r.get("files", []))])
    n_ok = sum(r["status"] == "ok" for r in rows)
    log(f"Finished this session in {(time.time() - t_start)/60:.1f} min. "
        f"{n_ok}/{len(rows)} TRIM cases OK so far.", logfile)

    if not args.no_zip:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        zpath = HERE / f"srim_reference_results_{stamp}.zip"
        with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for p in results.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(results.parent))
        size_mb = zpath.stat().st_size / 1e6
        log(f"Wrote {zpath.name} ({size_mb:.1f} MB). Send this file back.", logfile)


if __name__ == "__main__":
    main()
