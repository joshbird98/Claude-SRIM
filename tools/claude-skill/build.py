#!/usr/bin/env python3
"""Build the Claude skill: a fresh STRATA wheel inside the skill folder, zipped as a .skill file.

    python tools/claude-skill/build.py        ->  dist/strata-ion-implant.skill

Add the .skill file as a skill in Claude, so any chat can install and run STRATA for
implant-depth, range, damage and stopping-power questions.
"""

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = Path(__file__).resolve().parent / "strata-ion-implant"


def main():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / SKILL.name
        shutil.copytree(SKILL, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".gitkeep", "*.whl"))
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "-q", "-w", str(stage / "assets"), str(ROOT)],
                       check=True)
        dest = out / f"{SKILL.name}.skill"
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(stage.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(stage.parent))
    print(dest)


if __name__ == "__main__":
    main()
