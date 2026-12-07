"""STRATA desktop app.

Start it with ``strata-gui`` (or ``strata gui``, or ``python -m strata.gui``). It needs
the optional GUI packages: ``pip install "strata-ions[gui]"`` (or ``pip install -e ".[gui]"``
in a clone of the repository).
"""

from __future__ import annotations

import sys


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    from .. import diagnostics as D

    if "--profile" in argv[1:]:
        if not D.recording:  # record from the very start: a new process with recording on
            return D.relaunch_recording(argv[1:])
        argv = [a for a in argv if a != "--profile"]
    D.start_session_log()  # a crash or a long freeze leaves a record (see diagnostics)
    D.mark("gui: main()")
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
    D.mark("gui: Qt loaded")
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("STRATA")
    app.setOrganizationName("STRATA")
    app.setApplicationDisplayName("STRATA")
    app.setStyle("Fusion")
    D.mark("gui: QApplication ready")

    from .window import MainWindow, install_excepthook

    D.mark("gui: window code loaded")
    path = next((a for a in argv[1:] if not a.startswith("-")), None)
    win = MainWindow(path)
    D.mark("gui: window built")
    install_excepthook(win)
    win.show()
    D.mark("gui: window shown")
    if D.previous_crashes():
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1500, lambda: win.show_crash_notice(D.previous_crashes()))
    code = D.run_event_loop(app)
    if D.recording:  # the report, once the window has closed
        try:
            out = win.saved_report or D.write_report()
            print(f"Performance report: {out}")
        except Exception as e:
            print(f"Could not write the performance report: {e}", file=sys.stderr)
    D.end_session_log()
    return code
