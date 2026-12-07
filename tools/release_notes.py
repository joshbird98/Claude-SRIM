#!/usr/bin/env python3
"""Release notes for one version: its CHANGELOG.md section, then how to install it.

    python tools/release_notes.py 0.3.0 > notes.md

STRATA's updater shows the part above the <!-- install --> marker as "What's new".
"""

import re
import sys
from pathlib import Path


def main():
    version = sys.argv[1].lstrip("v")
    text = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    heads = list(re.finditer(r"^##\s+\[?v?(\d+(?:\.\d+)+)\]?.*$", text, re.M))
    body = ""
    for i, m in enumerate(heads):
        if m.group(1) == version:
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            body = text[m.end():end].strip()
    wheel = f"strata_ions-{version}-py3-none-any.whl"
    print(body or f"STRATA {version}.")
    print("\n<!-- install -->\n")
    print("### Installing or updating\n")
    print("- **Already have STRATA?** Run `strata update`, or use *Help → Check for updates* in the app.")
    print(f"- **New computer:** download `{wheel}` below, then run `pip install \"{wheel}[gui]\"` "
          "(see *Installing on another computer* in the help).")
    print("- **Claude skill:** download `strata-ion-implant.skill` below and add it to Claude as a skill.")


if __name__ == "__main__":
    main()
