"""Petits composants partagés."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QPushButton, QSlider, QStyle, QVBoxLayout

from .helpbar import describe
from .icons import set_icon


class _Signals(QObject):
    done = Signal(object, object)    # résultat, erreur


class _Task(QRunnable):
    def __init__(self, function):
        super().__init__()
        self.function = function
        self.signals = _Signals()

    def run(self):
        try:
            result, error = self.function(), None
        except Exception as exc:
            result, error = None, exc
        try:
            self.signals.done.emit(result, error)
        except RuntimeError:
            pass    # application en cours de fermeture


_alive: set = set()


def run_async(function, callback) -> None:
    """Exécute `function` hors du fil graphique, puis `callback(résultat, erreur)` dans celui-ci."""
    task = _Task(function)
    signals = task.signals
    _alive.add(signals)

    def finish(result, error):
        _alive.discard(signals)
        callback(result, error)

    signals.done.connect(finish, Qt.QueuedConnection)
    QThreadPool.globalInstance().start(task)


class Combo(QComboBox):
    """Liste déroulante insensible à la molette tant qu'elle n'a pas le focus."""

    def __init__(self, items=()):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        # Sans cela, le plus long libellé impose la largeur de toute la colonne.
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)
        for item in items:
            self.addItem(*item) if isinstance(item, tuple) else self.addItem(item)

    def wheelEvent(self, event):
        super().wheelEvent(event) if self.hasFocus() else event.ignore()

    def select(self, data) -> None:
        i = self.findData(data)
        if i >= 0:
            self.setCurrentIndex(i)


class SeekSlider(QSlider):
    """Curseur de lecture : un clic place directement la position."""
    seek = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.dragging = False

    def _value_at(self, event) -> int:
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(),
                                              int(event.position().x()) - 7, max(1, self.width() - 14))

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.dragging = True
            self.setValue(self._value_at(event))

    def mouseMoveEvent(self, event):
        if self.dragging:
            self.setValue(self._value_at(event))

    def mouseReleaseEvent(self, event):
        if self.dragging:
            self.dragging = False
            self.seek.emit(self.value())

    def keyReleaseEvent(self, event):
        super().keyReleaseEvent(event)
        if not event.isAutoRepeat():
            self.seek.emit(self.value())


class Card(QFrame):
    """Panneau avec titre."""

    def __init__(self, title: str = ""):
        super().__init__()
        self.setObjectName("panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(10, 8, 10, 10)
        self.body.setSpacing(6)
        self.title = QLabel(title)
        self.title.setObjectName("heading")
        self.title.setVisible(bool(title))
        self.body.addWidget(self.title)


def muted(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("muted")
    label.setWordWrap(True)
    return label


def button(label: str, icon: str, action=None, kind: str = "", help: tuple | None = None) -> QPushButton:
    """Bouton avec icône et aide. `help` = (titre, description[, raccourci])."""
    widget = QPushButton(label)
    widget.setObjectName(kind)
    widget.setCursor(Qt.PointingHandCursor)
    set_icon(widget, icon)
    if action:
        widget.clicked.connect(lambda _=False: action())
    if help:
        describe(widget, *help)
    return widget
