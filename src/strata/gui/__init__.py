"""STRATA desktop app.

Start it with ``strata-gui`` (or ``strata gui``, or ``python -m strata.gui``). It needs
the optional GUI packages: ``pip install "strata-ions[gui]"`` (or ``pip install -e ".[gui]"``
in a clone of the repository).
"""

from __future__ import annotations

import sys


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        msg = ("The STRATA desktop app needs PySide6 and pyqtgraph.\n"
               "Install them with:  pip install PySide6 pyqtgraph\n"
               "(or, in the STRATA folder:  pip install -e \".[gui]\")")
        print(msg, file=sys.stderr)
        return 1
    if sys.platform == "win32":
        try:  # own taskbar icon and grouping instead of Python's
            import ctypes

            from ..shortcut import APP_ID

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    from .. import updates

    updates.cleanup_old_launchers()  # left behind by an update while they were running
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("STRATA")
    app.setOrganizationName("STRATA")
    app.setApplicationDisplayName("STRATA")
    app.setStyle("Fusion")

    from .window import MainWindow, install_excepthook

    path = next((a for a in argv[1:] if not a.startswith("-")), None)
    win = MainWindow(path)
    install_excepthook(win)
    win.show()
    return app.exec()
