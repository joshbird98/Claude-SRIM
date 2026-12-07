"""Colours and styles for the STRATA desktop app, in light and dark versions.

The chart colours are the same validated palette as the HTML reports: categorical hues
in a fixed order for identity, a one-hue light-to-dark ramp for ordered sweeps, and
text that always uses the text colours (never a series colour).
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette


@dataclass(frozen=True)
class Theme:
    name: str
    window: str
    surface: str  # cards, tables and chart backgrounds (the validated chart surface)
    surface_alt: str
    text: str
    text2: str
    grid: str
    axis: str
    border: str
    accent: str
    accent_text: str
    selection: str
    warning: str
    critical: str
    good: str
    wash: str
    cat: tuple
    ord_lo: str
    ord_hi: str

    @property
    def dark(self) -> bool:
        return self.name == "dark"

    def cat_color(self, i: int) -> str:
        # fixed order; a ninth series never gets a generated hue (callers fold or facet)
        return self.cat[i % len(self.cat)]

    def ord_color(self, t: float) -> str:
        """Ordinal ramp, t from 0 (first value) to 1 (last value)."""
        t = min(max(t, 0.0), 1.0)
        a, b = QColor(self.ord_lo), QColor(self.ord_hi)
        mix = [round(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])]
        return QColor(*mix).name()


LIGHT = Theme(
    name="light", window="#f3f3f3", surface="#ffffff", surface_alt="#f7f7f7", text="#191919", text2="#666666",
    grid="#e7e7e7", axis="#c2c2c2", border="#d9d9d9", accent="#257de0", accent_text="#ffffff", selection="#d3e5fa",
    warning="#c98a00", critical="#d03b3b", good="#008a17", wash="#eef5fd",
    cat=("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"),
    ord_lo="#84b9f3", ord_hi="#0f4a96",
)

DARK = Theme(
    name="dark", window="#111111", surface="#191919", surface_alt="#202020", text="#efefef", text2="#9c9c9c",
    grid="#303030", axis="#474747", border="#333333", accent="#338ced", accent_text="#ffffff", selection="#1d3f66",
    warning="#fbb315", critical="#eb6263", good="#0aac23", wash="#16263a",
    cat=("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"),
    ord_lo="#1757ac", ord_hi="#9dc8f7",
)


def system_prefers_dark(app) -> bool:
    try:
        from PySide6.QtCore import Qt

        return app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:  # Qt older than 6.5
        return app.palette().color(QPalette.ColorRole.Window).lightness() < 128


def palette(t: Theme) -> QPalette:
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    c = QColor
    for group in (G.Active, G.Inactive):
        p.setColor(group, R.Window, c(t.window))
        p.setColor(group, R.WindowText, c(t.text))
        p.setColor(group, R.Base, c(t.surface if not t.dark else "#222222"))
        p.setColor(group, R.AlternateBase, c(t.surface_alt))
        p.setColor(group, R.ToolTipBase, c(t.surface))
        p.setColor(group, R.ToolTipText, c(t.text))
        p.setColor(group, R.PlaceholderText, c(t.text2))
        p.setColor(group, R.Text, c(t.text))
        p.setColor(group, R.Button, c(t.surface if not t.dark else "#262626"))
        p.setColor(group, R.ButtonText, c(t.text))
        p.setColor(group, R.BrightText, c(t.critical))
        p.setColor(group, R.Highlight, c(t.accent))
        p.setColor(group, R.HighlightedText, c(t.accent_text))
        p.setColor(group, R.Link, c(t.accent))
        p.setColor(group, R.Light, c(t.surface).lighter(115))
        p.setColor(group, R.Midlight, c(t.border).lighter(110))
        p.setColor(group, R.Mid, c(t.border))
        p.setColor(group, R.Dark, c(t.axis))
        p.setColor(group, R.Shadow, c("#000000"))
    dim = c(t.text2)
    dim.setAlpha(150)
    for role in (R.WindowText, R.Text, R.ButtonText, R.PlaceholderText):
        p.setColor(G.Disabled, role, dim)
    p.setColor(G.Disabled, R.Base, c(t.surface_alt))
    p.setColor(G.Disabled, R.Button, c(t.surface_alt))
    p.setColor(G.Disabled, R.Window, c(t.window))
    p.setColor(G.Disabled, R.Highlight, c(t.axis))
    return p


def stylesheet(t: Theme) -> str:
    return f"""
QMainWindow, QDialog {{ background: {t.window}; }}
QScrollArea#SetupScroll, QScrollArea#SetupScroll > QWidget > QWidget {{ background: {t.window}; }}
QGroupBox {{ font-weight: 600; border: 1px solid {t.border}; border-radius: 8px; margin-top: 16px;
  padding: 12px 8px 8px 8px; background: {t.surface}; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 10px; padding: 0 4px;
  color: {t.text}; }}
QFrame#Tile {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; }}
QLabel#TileLabel, QLabel#Muted, QLabel#ChartSub {{ color: {t.text2}; }}
QLabel#TileValue {{ font-size: 15pt; font-weight: 600; }}
QLabel#TileNote {{ color: {t.text2}; font-size: 8pt; }}
QLabel#ChartTitle {{ font-weight: 600; }}
QLabel#Error {{ color: {t.critical}; }}
QLabel#Warn {{ border-left: 3px solid {t.warning}; padding: 2px 8px; }}
QLabel#Heading {{ font-size: 12pt; font-weight: 600; }}
QToolBar {{ border: none; spacing: 2px; padding: 3px 6px; background: {t.window}; }}
QToolBar QToolButton {{ padding: 4px 8px; border-radius: 6px; }}
QToolBar QToolButton:hover {{ background: {t.surface}; }}
QToolButton#RunButton {{ background: {t.accent}; color: {t.accent_text}; font-weight: 600; padding: 4px 14px; }}
QToolButton#RunButton:hover {{ background: {QColor(t.accent).darker(110).name()}; }}
QToolButton#RunButton:disabled {{ background: {t.grid}; color: {t.text2}; }}
QTabWidget::pane {{ border: 1px solid {t.border}; border-radius: 6px; top: -1px; background: {t.surface}; }}
QTabBar::tab {{ padding: 6px 14px; border: 1px solid transparent; border-bottom: none; color: {t.text2};
  border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {t.surface}; color: {t.text}; border-color: {t.border}; }}
QTabBar::tab:hover:!selected {{ color: {t.text}; }}
QTableView {{ gridline-color: {t.grid}; selection-background-color: {t.selection}; selection-color: {t.text};
  alternate-background-color: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 4px; }}
QHeaderView::section {{ background: {t.surface_alt}; color: {t.text2}; border: none;
  border-bottom: 1px solid {t.border}; border-right: 1px solid {t.grid}; padding: 4px 6px; font-weight: 600; }}
QProgressBar {{ border: 1px solid {t.border}; border-radius: 4px; background: {t.surface_alt}; text-align: center;
  max-height: 14px; min-width: 160px; color: {t.text}; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QPlainTextEdit#Log {{ font-family: Consolas, "DejaVu Sans Mono", monospace; font-size: 9pt; }}
QToolButton#SectionHeader {{ border: none; font-weight: 600; padding: 2px 0; text-align: left; }}
QStatusBar {{ background: {t.window}; }}
QFrame#UpdateBar {{ background: {t.wash}; border: 1px solid {t.selection}; border-radius: 8px; }}
QFrame#UpdateBar QLabel {{ background: transparent; }}
QPushButton#Primary {{ background: {t.accent}; color: {t.accent_text}; font-weight: 600; border: none;
  border-radius: 6px; padding: 5px 14px; }}
QPushButton#Primary:hover {{ background: {QColor(t.accent).darker(110).name()}; }}
QPushButton#Primary:disabled {{ background: {t.grid}; color: {t.text2}; }}
QToolButton::menu-indicator {{ image: none; width: 0px; }}
QFrame#Card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#Card QLabel {{ background: transparent; }}
QLabel#Caption {{ color: {t.text2}; font-size: 7pt; font-weight: 700; }}
QLabel#Joiner {{ color: {t.text2}; font-size: 10pt; padding-top: 14px; }}
QToolButton#PickTile {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 10px; }}
QToolButton#PickTile:hover {{ border-color: {t.accent}; background: {t.wash}; }}
QToolButton#PickTile:pressed {{ background: {t.selection}; }}
QLabel#TileBig {{ font-size: 15pt; font-weight: 700; }}
QLabel#TileName {{ font-size: 13pt; font-weight: 700; }}
QLabel#TileSmall {{ color: {t.text2}; font-size: 8pt; }}
QLabel#TileError {{ color: {t.critical}; font-size: 8pt; }}
QLabel#TileArrow {{ color: {t.accent}; font-size: 11pt; }}
QDoubleSpinBox#BigSpin {{ font-size: 15pt; font-weight: 700; padding: 1px 6px; border: 1px solid {t.border};
  border-radius: 8px; background: {t.surface_alt}; }}
QDoubleSpinBox#BigSpin:focus, QDoubleSpinBox#BigSpin:hover {{ border-color: {t.accent}; }}
QFrame#Answer {{ background: {t.wash}; border: 1px solid {t.selection}; border-radius: 10px; }}
QFrame#Answer QLabel {{ background: transparent; }}
QLabel#AnswerBig {{ font-size: 13pt; font-weight: 700; }}
QPushButton#RunBig, QPushButton#StopBig {{ color: #ffffff; font-size: 12pt; font-weight: 700; border: none;
  border-radius: 10px; padding: 6px 18px; }}
QPushButton#RunBig {{ background: {t.accent}; }}
QPushButton#RunBig:hover {{ background: {QColor(t.accent).darker(110).name()}; }}
QPushButton#RunBig:disabled {{ background: {t.grid}; color: {t.text2}; }}
QPushButton#StopBig {{ background: {t.critical}; }}
QPushButton#StopBig:hover {{ background: {QColor(t.critical).darker(110).name()}; }}
QToolButton#Place {{ border: 1px solid {t.border}; color: {t.text}; padding: 3px 10px 3px 7px; border-radius: 7px;
  background: {t.surface}; }}
QToolButton#Place:hover {{ border-color: {t.accent}; color: {t.accent}; background: {t.wash}; }}
QToolButton#Place:checked {{ background: {t.wash}; color: {t.accent}; border-color: {t.accent}; }}
QToolButton#Flat {{ border: none; padding: 3px 8px; border-radius: 6px; color: {t.text2}; }}
QToolButton#Flat:hover {{ background: {t.surface}; color: {t.text}; }}
QTabBar#Pages::tab {{ background: transparent; border: none; padding: 5px 14px; margin: 3px 1px; border-radius: 13px;
  color: {t.text2}; font-weight: 600; }}
QTabBar#Pages::tab:selected {{ background: {t.wash}; color: {t.accent}; }}
QTabBar#Pages::tab:hover:!selected {{ color: {t.text}; background: {t.surface_alt}; }}
QFrame#Picker {{ background: {t.surface}; border: 1px solid {t.axis}; border-radius: 10px; }}
QFrame#Picker QLabel {{ background: transparent; }}
QLineEdit#PickerSearch {{ font-size: 11pt; padding: 4px 8px; border: 1px solid {t.border}; border-radius: 8px; }}
QLineEdit#PickerSearch:focus {{ border-color: {t.accent}; }}
QToolButton#Chip {{ border: 1px solid {t.border}; border-radius: 11px; padding: 2px 9px; background: {t.surface_alt}; }}
QToolButton#Chip:hover {{ border-color: {t.accent}; }}
QToolButton#Chip:checked {{ background: {t.accent}; color: {t.accent_text}; border-color: {t.accent}; }}
QPushButton#Link {{ border: none; color: {t.accent}; padding: 2px 0; text-align: left; background: transparent; }}
QPushButton#Link:hover {{ text-decoration: underline; }}
QListWidget#MaterialList {{ border: 1px solid {t.border}; border-radius: 6px; }}
QLineEdit[bad="true"] {{ color: {t.critical}; border-color: {t.critical}; }}
QScrollArea#Drawer, QScrollArea#Drawer > QWidget > QWidget {{ background: {t.window}; }}
QFrame#Stale {{ background: {t.wash}; border: 1px solid {t.selection}; border-left: 3px solid {t.warning};
  border-radius: 6px; }}
QFrame#Stale QLabel {{ background: transparent; }}
QTabWidget#ResultTabs QTabBar::tab {{ background: transparent; border: none; border-bottom: 3px solid transparent;
  padding: 7px 4px 5px 4px; margin: 0 14px 0 4px; color: {t.text2}; font-weight: 600; }}
QTabWidget#ResultTabs QTabBar::tab:selected {{ color: {t.accent}; border-bottom-color: {t.accent}; }}
QTabWidget#ResultTabs QTabBar::tab:hover:!selected {{ color: {t.text}; border-bottom-color: {t.axis}; }}
QTabWidget#ResultTabs::pane {{ border: none; border-top: 1px solid {t.border}; background: {t.surface}; }}
QFrame#Rail {{ background: {t.surface}; border: none; border-right: 1px solid {t.border}; }}
QToolButton#RailButton {{ border: none; border-radius: 10px; padding: 4px 2px 3px 2px; color: {t.text2};
  font-size: 8pt; font-weight: 600; }}
QToolButton#RailButton:hover {{ background: {t.surface_alt}; color: {t.text}; }}
QToolButton#RailButton:checked {{ background: {t.wash}; color: {t.accent}; }}
QToolButton#Action {{ border: 1px solid {t.border}; border-radius: 7px; padding: 3px 10px 3px 7px;
  background: {t.surface}; color: {t.text}; }}
QToolButton#Action:hover {{ border-color: {t.accent}; color: {t.accent}; background: {t.wash}; }}
QToolButton#Action:disabled {{ color: {t.text2}; border-color: {t.grid}; background: transparent; }}
QToolButton#Recording {{ color: {t.critical}; border: none; padding: 1px 6px; }}
"""
