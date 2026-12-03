#!/usr/bin/env python3
"""Make STRATA available in this environment, then compile its engine once.

Uses an existing installation if it is at least as new as the wheel bundled with this
skill (e.g. the user's own install on their laptop); otherwise installs the bundled
wheel with pip. Its dependencies (numpy, numba, pydantic, click) come from PyPI.

    python3 setup_strata.py           install if needed, then warm up the engine
    python3 setup_strata.py --check   only report what is installed
"""

import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WHEELS = sorted((HERE.parent / "assets").glob("strata_ions-*.whl"))


def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


def installed_version():
    try:
        out = subprocess.run([sys.executable, "-c", "import strata; print(strata.__version__)"],
                             capture_output=True, text=True, timeout=120)
        return out.stdout.strip() or None
    except Exception:
        return None


def pip_install(wheel):
    base = [sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", str(wheel)]
    r = subprocess.run(base, capture_output=True, text=True)
    if r.returncode != 0 and "externally-managed" in (r.stderr + r.stdout):
        r = subprocess.run(base + ["--break-system-packages"], capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
        sys.exit("pip could not install STRATA (is PyPI reachable from here? numpy and numba come from it)")


def main():
    if not WHEELS:
        sys.exit(f"no STRATA wheel found in {HERE.parent / 'assets'}")
    wheel = WHEELS[-1]
    bundled = re.search(r"strata_ions-([^-]+)-", wheel.name).group(1)
    have = installed_version()
    if "--check" in sys.argv:
        print(f"installed: {have or 'none'}; bundled wheel: {bundled}")
        return
    if have is None or version_tuple(have) < version_tuple(bundled):
        print(f"Installing STRATA {bundled} from the skill's wheel...", flush=True)
        pip_install(wheel)
        have = installed_version()
    print(f"STRATA {have} is installed.", flush=True)
    t0 = time.time()
    print("Warming up the simulation engine (compiles once; can take up to a minute)...", flush=True)
    code = ("import strata as s; s.run(s.Job(ion=s.Ion(species='B', energy_keV=1), target=[s.Layer(name='Si', "
            "thickness='20 nm', elements=[s.Element(element='Si')])], simulation=s.Simulation(mode='full', ions=2, "
            "threads=1)))")
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stderr[-3000:])
        sys.exit("STRATA is installed but a test run failed")
    print(f"Ready ({time.time() - t0:.0f} s).")


if __name__ == "__main__":
    main()
