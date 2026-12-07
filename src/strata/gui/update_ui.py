"""Updates in the desktop app: a bar at the top of the window, and Help → Check for updates.

The check and the installation run in background threads (see ``strata.updates``); the bar
offers *Update now* when a newer STRATA exists, then *Restart now* once it is installed.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QProgressBar, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from .. import diagnostics as D
from .. import updates


class UpdateWorker(QObject):
    """Checks and installs in background threads; results come back as signals."""

    checked = Signal(object)        # UpdateInfo
    installed = Signal(str)         # version now installed
    deferred = Signal(object)       # RestartNeeded: it can only be installed once STRATA closes (Windows)
    failed = Signal(str)            # why the installation failed
    message = Signal(str)           # progress lines

    def __init__(self, parent=None):
        super().__init__(parent)
        self.source = None
        self.info = None
        self._thread = None

    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def check(self, interactive=False):
        if self.busy():
            return

        def work():
            try:
                with D.span("update: check"):
                    self.source = updates.detect_source()
                    info = updates.check(interactive=interactive, source=self.source)
            except Exception as e:  # a failed check must never disturb the app
                info = updates.UpdateInfo("none", "", error=str(e))
            self.info = info
            self.checked.emit(info)

        self._thread = threading.Thread(target=work, daemon=True, name="strata-update-check")
        self._thread.start()

    def install(self, info=None):
        info = info or self.info
        if self.busy() or info is None:
            return

        def work():
            try:
                updates.preload_modules()  # this session keeps running one consistent version
                version = updates.install(info, log=self.message.emit, source=self.source)
            except updates.RestartNeeded as r:
                self.deferred.emit(r)
                return
            except Exception as e:
                self.failed.emit(str(e))
                return
            self.installed.emit(version)

        self._thread = threading.Thread(target=work, daemon=True, name="strata-update-install")
        self._thread.start()


class UpdateBar(QFrame):
    """A slim bar above the panels: what is available, and one button to get it."""

    update_clicked = Signal()
    notes_clicked = Signal()
    restart_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, objectName="UpdateBar")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.busy = QProgressBar()
        self.busy.setRange(0, 0)
        self.busy.setMaximumWidth(160)
        self.update_btn = QPushButton("Update now", objectName="Primary")
        self.restart_btn = QPushButton("Restart now", objectName="Primary")
        self.notes_btn = QPushButton("What's new")
        self.later_btn = QPushButton("Not now")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 6, 8, 6)
        lay.addWidget(self.text, 1)
        for w in (self.busy, self.notes_btn, self.update_btn, self.restart_btn, self.later_btn):
            lay.addWidget(w)
        self.update_btn.clicked.connect(self.update_clicked)
        self.restart_btn.clicked.connect(self.restart_clicked)
        self.notes_btn.clicked.connect(self.notes_clicked)
        self.later_btn.clicked.connect(self.dismiss)
        self.info = None
        self.hide()

    def _show(self, text, *, update=False, restart=False, notes=False, busy=False, later=True, later_text="Not now"):
        self.text.setText(text)
        self.update_btn.setVisible(update)
        self.restart_btn.setVisible(restart)
        self.notes_btn.setVisible(notes)
        self.busy.setVisible(busy)
        self.later_btn.setVisible(later)
        self.later_btn.setText(later_text)
        self.show()

    def show_available(self, info):
        self.info = info
        if info.blocked:
            self._show(f"{info.headline()} It cannot be installed automatically: {info.blocked}",
                       notes=bool(info.notes), later_text="Close")
        else:
            self._show(info.headline(), update=True, notes=bool(info.notes))

    def show_installing(self):
        self._show("Updating STRATA… you can keep working.", busy=True, later=False)

    def show_message(self, text):
        if self.busy.isVisible():
            self.text.setText(f"Updating STRATA… {text}")

    def show_installed(self, version):
        self._show(f"STRATA {version} is installed. Restart STRATA to start using it.", restart=True,
                   notes=bool(self.info and self.info.notes), later_text="Later")

    def show_ready(self, version):
        self._show(f"STRATA {version} is ready. Restart STRATA to finish installing it (Windows cannot replace a "
                   "program while it runs); otherwise it installs when you close STRATA.", restart=True,
                   notes=bool(self.info and self.info.notes), later_text="Later")

    def show_failed(self, msg):
        first = msg.strip().splitlines()[0] if msg.strip() else "unknown error"
        self._show(f"The update did not finish: {first}", notes=False, later_text="Close")
        self.setToolTip(msg)

    def dismiss(self):
        if self.info is not None and self.info.key and not self.restart_btn.isVisible():
            updates.snooze(self.info.key, 1)  # ask again tomorrow
        self.hide()


def show_notes(parent, info):
    d = QDialog(parent)
    d.setWindowTitle("What's new in STRATA")
    d.resize(620, 480)
    lay = QVBoxLayout(d)
    head = QLabel(info.headline(), objectName="Heading")
    head.setWordWrap(True)
    lay.addWidget(head)
    view = QTextBrowser()
    view.setOpenExternalLinks(True)
    view.setMarkdown(info.notes or "No notes were given for this update.")
    lay.addWidget(view, 1)
    lay.addWidget(QLabel(f"From: {info.where}", objectName="Muted"))
    box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    box.rejected.connect(d.reject)
    lay.addWidget(box)
    d.exec()


class UpdateDialog(QDialog):
    """Help → Check for updates: the result of a fresh check, and the update settings."""

    def __init__(self, parent, worker: UpdateWorker):
        super().__init__(parent)
        self.setWindowTitle("Updates")
        self.resize(600, 440)
        self.worker = worker
        self.info = None
        self.status = QLabel("Checking for updates…", objectName="Heading")
        self.status.setWordWrap(True)
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.notes.hide()
        self.where = QLabel(objectName="Muted")
        self.where.setWordWrap(True)

        st = updates.settings()
        self.auto = QCheckBox("Check for updates when STRATA starts")
        self.auto.setChecked(bool(st.get("auto_check", True)))
        self.token = QLineEdit(st.get("token", ""))
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        self.token.setPlaceholderText("github_pat_… (read-only: Contents)")
        self.folder = QLineEdit(st.get("folder", ""))
        self.folder.setPlaceholderText("a shared folder with strata_ions-*.whl files")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        frow = QHBoxLayout()
        frow.setContentsMargins(0, 0, 0, 0)
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)
        fw = QWidget()
        fw.setLayout(frow)
        self.wheel_settings = QWidget()
        form = QFormLayout(self.wheel_settings)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("GitHub token", self.token)
        form.addRow("Or a wheel folder", fw)
        tip = QLabel("This STRATA was installed from a wheel. It can update itself from GitHub releases (with a "
                     "read-only access token while the repository is private) or from a folder where new wheels "
                     "are put. See Help → Updating STRATA.", objectName="Muted")
        tip.setWordWrap(True)
        form.addRow(tip)
        self.wheel_settings.setVisible(updates.source_root() is None)

        self.check_btn = QPushButton("Check again")
        self.update_btn = QPushButton("Update now", objectName="Primary")
        self.update_btn.hide()
        box = QDialogButtonBox()
        box.addButton(self.check_btn, QDialogButtonBox.ButtonRole.ActionRole)
        box.addButton(self.update_btn, QDialogButtonBox.ButtonRole.AcceptRole)
        box.addButton(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        self.check_btn.clicked.connect(self.check)
        self.update_btn.clicked.connect(self.accept)

        lay = QVBoxLayout(self)
        lay.addWidget(self.status)
        lay.addWidget(self.notes, 1)
        lay.addWidget(self.where)
        lay.addStretch(0)
        lay.addWidget(self.auto)
        lay.addWidget(self.wheel_settings)
        lay.addWidget(box)
        worker.checked.connect(self._checked)
        self.check()

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with STRATA wheels", self.folder.text())
        if d:
            self.folder.setText(d)

    def _save(self):
        updates.save_settings(auto_check=self.auto.isChecked(), token=self.token.text().strip() or None,
                              folder=self.folder.text().strip() or None)

    def check(self):
        self._save()
        self.status.setText("Checking for updates…")
        self.update_btn.hide()
        self.check_btn.setEnabled(False)
        self.worker.check(interactive=True)

    def _checked(self, info):
        self.info = info
        self.check_btn.setEnabled(True)
        self.status.setText(info.headline())
        self.where.setText(f"Checked: {info.where}" if info.where else "")
        self.notes.setVisible(bool(info.available and (info.notes or info.blocked)))
        text = info.notes or ""
        if info.blocked:
            text = f"**This update cannot be installed automatically:** {info.blocked}\n\n" + text
        self.notes.setMarkdown(text)
        self.update_btn.setVisible(bool(info.available and not info.blocked))

    def done(self, r):  # noqa: D401 - Qt override: keep the settings however the dialog closes
        self._save()
        try:
            self.worker.checked.disconnect(self._checked)
        except (RuntimeError, TypeError):
            pass
        super().done(r)
