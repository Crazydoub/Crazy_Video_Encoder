"""Contrastes (WCAG 2.2 AA), aide contextuelle, clavier et thèmes."""
import pytest

from test_interface import app, window  # noqa: F401  (fixtures)

QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from transcodestudio.theme import THEMES, manager  # noqa: E402


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", list(THEMES))
def test_contrast(theme):
    c = THEMES[theme]
    for text in ("text", "muted", "warning", "error", "success"):
        for background in ("bg", "surface", "field"):
            assert ratio(c[text], c[background]) >= 4.5, (text, background)
    for text, background in (("text", "soft"), ("text", "sidebar"), ("muted", "sidebar"),
                             ("on_primary", "primary"), ("on_primary", "primary_hover"),
                             ("on_action", "action"), ("on_action", "action_end"),
                             ("on_action", "action_hover")):
        assert ratio(c[text], c[background]) >= 4.5, (text, background)
    # Éléments graphiques et contour de focus : 3:1.
    for part in ("primary", "control"):
        for background in ("bg", "surface", "field"):
            assert ratio(c[part], c[background]) >= 3, (part, background)


def test_every_control_has_help_and_a_name(app, window):
    kinds = (QtWidgets.QAbstractButton, QtWidgets.QComboBox, QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox,
             QtWidgets.QSlider)
    missing = []
    for widget in window.findChildren(QtWidgets.QWidget):
        if not isinstance(widget, kinds) or widget.objectName().startswith("qt_"):
            continue
        # Champs internes des listes et compteurs : couverts par leur parent.
        if isinstance(widget.parentWidget(), (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox,
                                              QtWidgets.QTableWidget, QtWidgets.QTabBar)):
            continue
        if window.helpbar._described(widget) is None:
            missing.append((type(widget).__name__, getattr(widget, "text", lambda: "")()))
    assert not missing


def test_help_bar_follows_keyboard_focus(app, window):
    window.activateWindow()
    window.convert.encode_now.setEnabled(True)
    window.convert.encode_now.setFocus()
    app.processEvents()
    if not window.convert.encode_now.hasFocus():
        pytest.skip("pas de focus sans écran")
    assert window.helpbar.title.text() == "Convertir maintenant"
    assert window.helpbar.shortcut.text() == "Ctrl + Entrée"


def test_theme_switch_and_text_size(app, window):
    window.set_appearance("light")
    assert manager.name == "light" and window.theme_button.text() == "Mode sombre"
    window.toggle_theme()
    assert manager.name == "dark" and window.theme_button.text() == "Mode clair"
    window.set_appearance(scale=1.3)
    assert window.config["text_scale"] == 1.3
    window.set_appearance("system", 1.0)


@pytest.mark.parametrize("size", [(1440, 900), (1100, 720)])
def test_preview_stays_visible(app, window, sample, size):
    page = window.convert
    page.add_paths([str(sample)])
    from test_interface import wait
    wait(app, lambda: page.files)
    window.resize(*size)
    for _ in range(20):
        app.processEvents()
    bottom = page.player.button.mapTo(window, page.player.button.rect().bottomLeft()).y()
    bar_top = page.encode_now.mapTo(window, page.encode_now.rect().topLeft()).y()
    assert page.player.isVisible() and bottom < bar_top
