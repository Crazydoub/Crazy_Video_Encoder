"""Thèmes clair et sombre : couleurs nommées par rôle, feuille de style, taille du texte."""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette

from . import icons

# Chaque couple texte/fond ci-dessous est contrôlé par tests/test_accessibility.py.
THEMES: dict[str, dict[str, str]] = {
    # Charte Crazy Video Converter : bleu électrique, cyan vif, orangés, bleu nuit.
    "light": {
        "bg": "#f2f4fa", "surface": "#ffffff", "field": "#ffffff", "sidebar": "#e7eafa",
        "line": "#d0d5ea", "control": "#6a7096", "text": "#191740", "muted": "#454a72",
        "primary": "#2c4db5", "primary_hover": "#223c91", "on_primary": "#ffffff", "soft": "#dde7fc",
        "action": "#c2410c", "action_end": "#be185d", "action_hover": "#9a3412", "on_action": "#ffffff",
        "warning": "#7c4300", "error": "#a81b12", "success": "#14603a", "disabled": "#8b90a8",
    },
    "dark": {
        "bg": "#100f2a", "surface": "#191740", "field": "#131235", "sidebar": "#151336",
        "line": "#322f6b", "control": "#7673ab", "text": "#eef0ff", "muted": "#b4b7dd",
        "primary": "#39c6e8", "primary_hover": "#74d9f1", "on_primary": "#0b1030", "soft": "#242b68",
        "action": "#fdad3f", "action_end": "#fa6c4a", "action_hover": "#fec374", "on_action": "#1f0c00",
        "warning": "#f6bd66", "error": "#ff9f96", "success": "#74e3a8", "disabled": "#65638f",
    },
}
MODES = (("system", "Comme Windows"), ("light", "Clair"), ("dark", "Sombre"))
TEXT_SCALES = (("Normale", 1.0), ("Grande", 1.15), ("Très grande", 1.3))
BASE_POINT_SIZE = 9.5


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.mode = "system"
        self.scale = 1.0
        self.name = "dark"
        self._watching = False

    @property
    def colors(self) -> dict[str, str]:
        return THEMES[self.name]

    def _system(self) -> str:
        return "light" if QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"

    def apply(self, app, mode: str | None = None, scale: float | None = None) -> None:
        if not self._watching:
            QGuiApplication.styleHints().colorSchemeChanged.connect(
                lambda _: self.mode == "system" and self.apply(app))
            self._watching = True
        self.mode = mode or self.mode
        self.scale = scale or self.scale
        self.name = self._system() if self.mode == "system" else self.mode
        c = self.colors
        # Chaque appel global repolit toute l'interface : on ne refait que ce qui change.
        if app.property("themeApplied") == f"{self.name}:{self.scale}":
            self.changed.emit()
            return
        app.setProperty("themeApplied", f"{self.name}:{self.scale}")
        if app.style().name().lower() != "fusion" and not app.styleSheet():
            app.setStyle("Fusion")
        app.setStyleSheet("")        # palette et police s'appliquent sans repolissage coûteux
        font = QFont("Segoe UI")
        font.setPointSizeF(BASE_POINT_SIZE * self.scale)
        app.setFont(font)
        palette = QPalette()
        for role, key in ((QPalette.Window, "bg"), (QPalette.WindowText, "text"), (QPalette.Base, "field"),
                          (QPalette.AlternateBase, "surface"), (QPalette.Text, "text"),
                          (QPalette.Button, "surface"), (QPalette.ButtonText, "text"),
                          (QPalette.Highlight, "primary"), (QPalette.HighlightedText, "on_primary"),
                          (QPalette.ToolTipBase, "surface"), (QPalette.ToolTipText, "text"),
                          (QPalette.PlaceholderText, "muted"), (QPalette.Accent, "primary")):
            palette.setColor(role, QColor(c[key]))
        for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
            palette.setColor(QPalette.Disabled, role, QColor(c["disabled"]))
        app.setPalette(palette)
        app.setStyleSheet(stylesheet(c, self.scale) + indicators(self.name, c))
        icons.refresh(app, c)
        self.changed.emit()


def stylesheet(c: dict[str, str], scale: float) -> str:
    pt = lambda size: f"{size * scale:.1f}pt"
    return f"""
QWidget {{ font-size: {pt(BASE_POINT_SIZE)}; color: {c['text']}; }}
QMainWindow, QDialog, QStackedWidget, QWidget#page {{ background: {c['bg']}; }}
QWidget#sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['line']}; }}
QFrame#panel {{ background: {c['surface']}; border: 1px solid {c['line']}; border-radius: 10px; }}
QWidget#plain, QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: 0; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-family: Bahnschrift; font-size: {pt(12.5)}; font-weight: 700; }}
QLabel#heading {{ font-size: {pt(10)}; font-weight: 700; }}
QLabel#title {{ font-family: Bahnschrift; font-size: {pt(12)}; font-weight: 700; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#fact {{ color: {c['muted']}; border: 1px solid {c['line']}; border-radius: 6px; padding: 2px 8px; }}
QLabel#estimate {{ font-weight: 700; }}
QLabel#warning {{ color: {c['warning']}; }}
QLabel#monitor {{ background: #05090a; color: #a3b8be; border-radius: 6px; }}

QPushButton {{ background: {c['surface']}; border: 2px solid {c['line']}; border-radius: 6px;
    padding: 2px 10px; min-height: 18px; }}
QPushButton:hover {{ border-color: {c['control']}; background: {c['soft']}; }}
QPushButton:pressed {{ background: {c['line']}; }}
QPushButton:focus {{ border-color: {c['primary']}; }}
QPushButton:disabled {{ color: {c['disabled']}; background: {c['surface']}; border-color: {c['line']}; }}
QPushButton#primary {{ background: {c['primary']}; border-color: {c['primary']}; color: {c['on_primary']};
    font-weight: 700; }}
QPushButton#primary:hover {{ background: {c['primary_hover']}; }}
QPushButton#mode:checked {{ background: {c['primary']}; border-color: {c['primary']};
    color: {c['on_primary']}; font-weight: 700; }}
QPushButton#mode:focus {{ border-color: {c['text']}; }}
QPushButton#action {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {c['action']}, stop:1 {c['action_end']}); border-color: transparent; color: {c['on_action']};
    font-weight: 700; padding: 4px 14px; }}
QPushButton#action:hover {{ background: {c['action_hover']}; }}
QPushButton#primary:focus, QPushButton#action:focus {{ border-color: {c['text']}; }}
QPushButton#primary:disabled, QPushButton#action:disabled {{ background: {c['line']};
    border-color: {c['line']}; color: {c['muted']}; }}
QPushButton#icon {{ padding: 1px 4px; min-width: 20px; }}
QPushButton#nav {{ text-align: left; background: transparent; border-color: transparent; padding: 5px 8px; }}
QPushButton#nav:hover {{ background: {c['soft']}; }}
QPushButton#nav:focus {{ border-color: {c['primary']}; }}
QPushButton#nav:checked {{ background: {c['primary']}; color: {c['on_primary']}; font-weight: 700; }}
QPushButton#nav:checked:focus {{ border-color: {c['text']}; }}
QToolButton#section {{ border: 2px solid transparent; border-radius: 6px; background: transparent;
    padding: 4px; font-weight: 700; }}
QToolButton#section:focus {{ border-color: {c['primary']}; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: {c['field']}; border: 2px solid {c['line']};
    border-radius: 6px; padding: 1px 8px; min-height: 20px; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {c['control']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {c['primary']}; }}
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled {{ color: {c['disabled']}; }}
QComboBox QAbstractItemView {{ background: {c['field']}; border: 1px solid {c['control']};
    selection-background-color: {c['soft']}; selection-color: {c['text']}; }}
QCheckBox, QRadioButton {{ spacing: 8px; padding: 3px; border-radius: 6px; background: transparent; }}
QCheckBox:focus, QRadioButton:focus {{ background: {c['soft']}; }}

QListWidget, QTableWidget, QPlainTextEdit {{ background: {c['field']}; border: 2px solid {c['line']};
    border-radius: 8px; }}
QListWidget:focus, QTableWidget:focus, QPlainTextEdit:focus {{ border-color: {c['primary']}; }}
QListWidget::item {{ padding: 4px 6px; border-bottom: 1px solid {c['line']}; }}
QListWidget::item:selected, QTableWidget::item:selected {{ background: {c['soft']}; color: {c['text']}; }}
QTableWidget::item {{ padding: 2px 6px; border-bottom: 1px solid {c['line']}; }}
QHeaderView::section {{ background: {c['surface']}; color: {c['muted']}; border: 0;
    border-bottom: 1px solid {c['line']}; padding: 3px 6px; font-weight: 600; }}
QTabWidget::pane {{ border: 1px solid {c['line']}; border-radius: 8px; background: {c['surface']}; top: -1px; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; padding: 4px 12px; border: 2px solid transparent;
    border-bottom: 3px solid transparent; }}
QTabBar::tab:hover {{ color: {c['text']}; background: {c['soft']}; }}
QTabBar::tab:selected {{ color: {c['text']}; font-weight: 700; border-bottom-color: {c['primary']}; }}
QTabBar::tab:focus {{ border-color: {c['primary']}; }}
QProgressBar {{ background: {c['field']}; border: 1px solid {c['line']}; border-radius: 6px;
    text-align: center; min-height: 18px; }}
QProgressBar::chunk {{ background: {c['soft']}; border-right: 3px solid {c['primary']}; border-radius: 4px; }}
QSlider {{ background: transparent; min-height: 20px; border: 2px solid transparent; border-radius: 6px; }}
QSlider:focus {{ border-color: {c['primary']}; }}
QSlider::groove:horizontal {{ height: 8px; background: {c['line']}; border-radius: 4px; }}
QSlider::sub-page:horizontal {{ background: {c['primary']}; border-radius: 4px; }}
QSlider::handle:horizontal {{ background: {c['surface']}; border: 3px solid {c['primary']}; width: 12px;
    margin: -6px 0; border-radius: 9px; }}
QSplitter::handle {{ background: transparent; width: 12px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {c['control']}; border-radius: 4px; min-height: 28px; min-width: 28px;
    margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QFrame#helpbar {{ background: {c['surface']}; border-top: 2px solid {c['primary']}; }}
QLabel#helpTitle {{ font-weight: 700; }}
QLabel#shortcut {{ background: {c['field']}; border: 1px solid {c['control']}; border-radius: 5px;
    padding: 1px 8px; }}
"""


def indicators(theme: str, c: dict[str, str]) -> str:
    """Cases, boutons radio et flèches dessinés pour rester visibles dans les deux thèmes."""
    folder = Path(tempfile.gettempdir()) / "transcodestudio_theme"
    folder.mkdir(exist_ok=True)

    def image(name: str, body: str) -> str:
        path = folder / f"{theme}_{name}.svg"
        path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 18 18" '
                        f'fill="none" stroke-width="2">{body}</svg>', encoding="utf-8")
        return f'url("{path.as_posix()}")'

    box = lambda fill, line: f'<rect x="1" y="1" width="16" height="16" rx="4" fill="{fill}" stroke="{line}"/>'
    ring = lambda fill, line: f'<circle cx="9" cy="9" r="8" fill="{fill}" stroke="{line}"/>'
    tick = f'<path d="m4.5 9.5 3 3 6-7" stroke="{c['on_primary']}" stroke-linecap="round" stroke-linejoin="round"/>'
    dot = f'<circle cx="9" cy="9" r="4" fill="{c['primary']}"/>'
    arrow = lambda path, color: f'<path d="{path}" stroke="{color}" stroke-linecap="round" stroke-linejoin="round"/>'
    down, up = "m4 7 5 5 5-5", "m4 11 5-5 5 5"
    return f"""
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator:unchecked {{ image: {image('box', box(c['field'], c['control']))}; }}
QCheckBox::indicator:checked {{ image: {image('box_on', box(c['primary'], c['primary']) + tick)}; }}
QCheckBox::indicator:disabled {{ image: {image('box_off', box(c['surface'], c['line']))}; }}
QRadioButton::indicator:unchecked {{ image: {image('radio', ring(c['field'], c['control']))}; }}
QRadioButton::indicator:checked {{ image: {image('radio_on', ring(c['field'], c['primary']) + dot)}; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 22px; border: 0; }}
QComboBox::down-arrow {{ image: {image('down', arrow(down, c['text']))}; width: 14px; height: 14px; }}
QComboBox::down-arrow:disabled {{ image: {image('down_off', arrow(down, c['disabled']))}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    border: 0; background: transparent; width: 20px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: {image('up', arrow(up, c['text']))}; width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: {image('down_s', arrow(down, c['text']))};
    width: 10px; height: 10px; }}
"""


manager = ThemeManager()
