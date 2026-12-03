"""Help: the STRATA guide, shown inside the app when the docs folder is available."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout

DOCS_URL = "https://github.com/joshbird98/Claude-SRIM/blob/main/docs/index.md"


def docs_dir():
    """The help guide: inside the installed package, or the repository's docs folder (editable installs)."""
    here = Path(__file__).resolve()
    for p in (here.parents[1] / "docs", here.parents[3] / "docs"):
        if (p / "index.md").exists():
            return p
    return None


_ADMON = re.compile(r'^(\s*)!!!\s+(\w+)(?:\s+"([^"]*)")?\s*$')


def clean_markdown(text: str) -> str:
    """Turn MkDocs extras (admonitions) into plain Markdown that Qt can show."""
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines):
        m = _ADMON.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        indent, kind, title = m.groups()
        title = title or kind.capitalize()
        body = []
        i += 1
        while i < len(lines) and (lines[i].startswith(indent + "    ") or not lines[i].strip()):
            if not lines[i].strip() and i + 1 < len(lines) and not lines[i + 1].startswith(indent + "    "):
                break
            body.append(lines[i][len(indent) + 4:])
            i += 1
        out.append(f"> **{title}**")
        out.append(">")
        out += [f"> {b}" if b.strip() else ">" for b in body]
        out.append("")
    return "\n".join(out)


class HelpBrowser(QTextBrowser):
    def loadResource(self, rtype, url):  # noqa: N802
        if url.isLocalFile() and url.toLocalFile().lower().endswith(".md"):
            try:
                return clean_markdown(Path(url.toLocalFile()).read_text(encoding="utf-8"))
            except OSError:
                pass
        return super().loadResource(rtype, url)


class HelpDialog(QDialog):
    def __init__(self, parent=None, page="index.md"):
        super().__init__(parent)
        self.setWindowTitle("STRATA help")
        self.resize(900, 760)
        self.docs = docs_dir()
        self.view = HelpBrowser()
        self.view.setOpenExternalLinks(True)
        self.view.setOpenLinks(True)
        back = QPushButton("Back")
        back.clicked.connect(self.view.backward)
        home = QPushButton("Contents")
        home.clicked.connect(lambda: self.show_page("index.md"))
        online = QPushButton("Open online")
        online.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DOCS_URL)))
        row = QHBoxLayout()
        row.addWidget(back)
        row.addWidget(home)
        row.addStretch(1)
        row.addWidget(online)
        lay = QVBoxLayout(self)
        lay.addLayout(row)
        lay.addWidget(self.view, 1)
        self.show_page(page)

    def show_page(self, page):
        if self.docs is not None:
            self.view.setSource(QUrl.fromLocalFile(str(self.docs / page)))


def show_help(parent=None, page="index.md"):
    """Open the guide inside the app, or online when the docs folder is not installed."""
    if docs_dir() is None:
        QDesktopServices.openUrl(QUrl(DOCS_URL.replace("index.md", page)))
        return None
    dlg = HelpDialog(parent, page)
    dlg.show()
    return dlg
