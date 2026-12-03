"""Build hook: ship the help guide inside the package, so the desktop app can show it offline.

Everything else is configured in pyproject.toml.
"""

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildPyWithDocs(build_py):
    def run(self):
        super().run()
        src = Path(__file__).resolve().parent / "docs"
        if src.is_dir() and not getattr(self, "editable_mode", False):
            dest = Path(self.build_lib) / "strata" / "docs"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(src, dest)


setup(cmdclass={"build_py": BuildPyWithDocs})
