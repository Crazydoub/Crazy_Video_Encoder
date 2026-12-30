"""Barre d'aide en bas de fenêtre : décrit la fonction survolée ou sélectionnée au clavier."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import icons
from .theme import manager


def describe(widget: QWidget, title: str, text, shortcut: str = "") -> QWidget:
    """Attache une aide à un contrôle. `text` peut être une fonction (aide qui suit le choix courant)."""
    widget._help = (title, text, shortcut)
    widget.setAccessibleName(title)
    widget.setAccessibleDescription(text() if callable(text) else text)
    return widget


class HelpBar(QFrame):
    DEFAULT = ("Aide", "Survole une fonction avec la souris, ou parcours-les avec la touche Tab : "
                       "son explication détaillée s'affiche ici.", "")

    def __init__(self):
        super().__init__()
        self.setObjectName("helpbar")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(12)
        self.mark = QLabel()
        row.addWidget(self.mark, 0, Qt.AlignTop)
        column = QVBoxLayout()
        column.setSpacing(2)
        header = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("helpTitle")
        self.shortcut = QLabel()
        self.shortcut.setObjectName("shortcut")
        header.addWidget(self.title)
        header.addWidget(self.shortcut)
        header.addStretch(1)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        column.addLayout(header)
        column.addWidget(self.text, 1)
        row.addLayout(column, 1)
        self._source: QWidget | None = None
        QApplication.instance().installEventFilter(self)
        manager.changed.connect(self._restyle)
        self._restyle()
        self.show_help(None)

    def _restyle(self):
        self.mark.setPixmap(icons.pixmap("info", manager.colors["primary"], 22))
        # Hauteur fixe (titre + deux lignes) : l'interface ne saute pas d'une aide à l'autre.
        self.setFixedHeight(int(self.fontMetrics().lineSpacing() * manager.scale * 3 + 34))

    def show_help(self, source: QWidget | None) -> None:
        self._source = source
        title, text, shortcut = source._help if source is not None else self.DEFAULT
        self.title.setText(title)
        self.text.setText(text() if callable(text) else text)
        self.shortcut.setText(shortcut)
        self.shortcut.setVisible(bool(shortcut))

    def _described(self, widget) -> QWidget | None:
        while isinstance(widget, QWidget):
            if hasattr(widget, "_help"):
                return widget
            widget = widget.parentWidget()
        return None

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Enter, QEvent.FocusIn) and isinstance(obj, QWidget) and obj.window() is self.window():
            found = self._described(obj)
            if found is not None:
                self.show_help(found)
        elif kind == QEvent.Leave and obj is self._source:
            # La souris est partie : on revient à l'aide du contrôle qui a le clavier.
            self.show_help(self._described(QApplication.focusWidget()))
        return False
