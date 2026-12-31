"""Fenêtre principale."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPixmap, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QStackedWidget,
                               QVBoxLayout, QWidget)

from . import __version__, engine
from .command import VIDEO_ENCODERS, Settings
from .convert_page import ConvertPage
from .helpbar import HelpBar, describe
from .icons import set_icon
from .queue_page import QueuePage
from .runner import WAITING, QueueRunner
from .theme import MODES, TEXT_SCALES, manager
from .tools_page import ToolsPage
from .widgets import Card, Combo, button, muted, run_async

ASSETS = Path(__file__).resolve().parent / "assets"
CONFIG_PATH = Path.home() / ".transcodestudio.json"


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


PAGES = (
    ("Convertir", "convert", "Choisir les fichiers, leurs pistes et les réglages de conversion."),
    ("File d'attente", "queue", "Suivre, réordonner et annuler les conversions."),
    ("Outils", "tools", "Découper, assembler, comparer et vérifier des vidéos."),
    ("Réglages", "settings", "Apparence, taille du texte et moteur FFmpeg."),
)

SHORTCUTS = (
    ("Ctrl + 1 à 4", "Changer de page"), ("Ctrl + O", "Ajouter des fichiers"),
    ("Ctrl + Maj + O", "Ajouter un dossier"), ("Ctrl + Entrée", "Convertir maintenant"),
    ("Ctrl + M", "Mettre en file"), ("Ctrl + Maj + M", "Tout mettre en file"), ("Ctrl + L", "Lancer la file"),
    ("Ctrl + P", "Écouter / pause"), ("Alt + ← / →", "Reculer / avancer de 10 s"),
    ("Ctrl + T", "Basculer clair / sombre"), ("Tab / Maj + Tab", "Passer d'une fonction à l'autre"),
)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Crazy Videos Converter {__version__}")
        self.setWindowIcon(QIcon(str(ASSETS / "icon.png")))
        self.config = load_config()
        engine.custom_paths.update(ffmpeg=self.config.get("ffmpeg", ""), ffprobe=self.config.get("ffprobe", ""))
        self.runner = QueueRunner(self)
        self.engine_ready = False
        manager.apply(QApplication.instance(), self.config.get("theme", "system"),
                      self.config.get("text_scale", 1.0))

        central = QWidget()
        central.setObjectName("page")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        shell = QHBoxLayout()
        shell.setSpacing(0)
        outer.addLayout(shell, 1)
        self.helpbar = HelpBar()
        outer.addWidget(self.helpbar)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(Qt.WA_StyledBackground, True)
        sidebar.setFixedWidth(int(156 * min(manager.scale, 1.15)))
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(10, 16, 10, 12)
        logo = QLabel()
        picture = QPixmap(str(ASSETS / "logo.png")).scaled(112, 112, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        picture.setDevicePixelRatio(2.0)
        logo.setPixmap(picture)
        logo.setAccessibleName("Logo Crazy Videos Converter")
        logo.setAlignment(Qt.AlignCenter)
        side.addWidget(logo)
        brand = QLabel("Crazy Videos\nConverter")
        brand.setObjectName("brand")
        brand.setAlignment(Qt.AlignCenter)
        side.addWidget(brand)
        side.addSpacing(14)
        shell.addWidget(sidebar)

        self.pages = QStackedWidget()
        holder = QVBoxLayout()
        holder.setContentsMargins(12, 12, 12, 12)
        holder.addWidget(self.pages)
        shell.addLayout(holder, 1)

        self.convert = ConvertPage(self.runner, self.config)
        self.queue = QueuePage(self.runner, self.config)
        self.tools = ToolsPage(self.runner)
        self.nav: list[QPushButton] = []
        for index, (page, (label, icon, help)) in enumerate(
                zip((self.convert, self.queue, self.tools, self._settings_page()), PAGES)):
            self.pages.addWidget(page)
            item = button(label, icon, lambda i=index: self.navigate(i), "nav",
                          (label, help, f"Ctrl + {index + 1}"))
            item.setCheckable(True)
            side.addWidget(item)
            self.nav.append(item)
        side.addStretch(1)
        self.status = muted("Détection des codecs…")
        describe(self.status, "État du moteur", "Indique si FFmpeg est prêt et si la carte graphique est utilisée.")
        side.addWidget(self.status)
        self.theme_button = button("", "sun", self.toggle_theme, help=(
            "Mode clair ou sombre", "Bascule l'apparence de l'application.", "Ctrl + T"))
        side.addWidget(self.theme_button)
        manager.changed.connect(self._theme_changed)

        self.convert.queued.connect(self._queued)
        self.runner.changed.connect(self._update_badge)
        self.runner.reset.connect(self._update_badge)
        self._shortcuts()
        self.navigate(0)
        self._theme_changed()

        if "settings" in self.config:
            self.convert.panel.restore(Settings.from_dict(self.config["settings"]), self.config.get("easy", {}),
                                       self.config.get("explain", True))
        self.resize(1440, 900)
        self.setMinimumSize(1100, 720)
        if self.config.get("geometry"):
            self.restoreGeometry(QByteArray.fromBase64(self.config["geometry"].encode()))
        self.detect_engine()

    def _shortcuts(self):
        def on_convert(action):
            return lambda: self.pages.currentIndex() == 0 and action()

        def player():
            return (self.tools if self.pages.currentIndex() == 2 else self.convert).player

        keys = [("Ctrl+O", on_convert(self.convert.pick_files)),
                ("Ctrl+Shift+O", on_convert(self.convert.pick_folder)),
                ("Ctrl+Return", on_convert(self.convert.encode_now.click)),
                ("Ctrl+M", on_convert(self.convert.queue_one.click)),
                ("Ctrl+Shift+M", on_convert(self.convert.queue_all.click)),
                ("Ctrl+L", self.queue.start.click), ("Ctrl+T", self.toggle_theme),
                ("Ctrl+P", lambda: player().button.click()), ("Alt+Left", lambda: player().back.click()),
                ("Alt+Right", lambda: player().forward.click())]
        keys += [(f"Ctrl+{i + 1}", lambda i=i: self.navigate(i)) for i in range(len(PAGES))]
        for sequence, action in keys:
            QShortcut(QKeySequence(sequence), self, action)

    def navigate(self, index: int):
        if index != self.pages.currentIndex():
            self.convert.player.pause()
            self.tools.player.pause()
        self.pages.setCurrentIndex(index)
        for i, item in enumerate(self.nav):
            item.setChecked(i == index)
            set_icon(item, PAGES[i][1])

    def toggle_theme(self):
        self.set_appearance("light" if manager.name == "dark" else "dark")

    def set_appearance(self, mode: str | None = None, scale: float | None = None):
        manager.apply(QApplication.instance(), mode, scale)
        self.config.update(theme=manager.mode, text_scale=manager.scale)

    def _theme_changed(self):
        dark = manager.name == "dark"
        self.theme_button.setText("Mode clair" if dark else "Mode sombre")
        set_icon(self.theme_button, "sun" if dark else "moon")
        if hasattr(self, "theme_combo"):
            self.theme_combo.blockSignals(True)
            self.theme_combo.select(manager.mode)
            self.theme_combo.blockSignals(False)

    def _queued(self, count: int, now: bool):
        self.convert.player.pause()
        if now:
            self.navigate(1)
        else:
            self.helpbar.title.setText("Ajouté à la file")
            self.helpbar.text.setText(f"{count} conversion(s) en attente. Ouvre la file d'attente (Ctrl + 2) "
                                      "puis « Lancer la file ».")
            self.helpbar.shortcut.hide()

    def _update_badge(self, *_):
        pending = sum(j.status == WAITING for j in self.runner.jobs)
        self.nav[1].setText(f"File d'attente ({pending})" if pending else "File d'attente")

    # ── Réglages ────────────────────────────────────────────────────────────
    def _settings_page(self) -> QWidget:
        body = QWidget()
        body.setObjectName("plain")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)

        card = Card("Apparence")
        form = QFormLayout()
        self.theme_combo = Combo([(label, mode) for mode, label in MODES])
        self.theme_combo.select(manager.mode)
        describe(self.theme_combo, "Thème",
                 "Clair, sombre, ou le même mode que Windows (suit ses changements automatiquement).")
        self.theme_combo.currentIndexChanged.connect(
            lambda _: self.set_appearance(self.theme_combo.currentData()))
        self.scale_combo = Combo(list(TEXT_SCALES))
        self.scale_combo.select(manager.scale)
        describe(self.scale_combo, "Taille du texte", "Agrandit tous les textes de l'application.")
        self.scale_combo.currentIndexChanged.connect(
            lambda _: self.set_appearance(scale=self.scale_combo.currentData()))
        form.addRow("Thème", self.theme_combo)
        form.addRow("Taille du texte", self.scale_combo)
        card.body.addLayout(form)
        layout.addWidget(card)

        card = Card("Moteur FFmpeg")
        form = QFormLayout()
        self.path_edits: dict[str, QLineEdit] = {}
        for name in ("ffmpeg", "ffprobe"):
            row = QHBoxLayout()
            edit = QLineEdit(self.config.get(name, ""))
            edit.setPlaceholderText("Détecté automatiquement")
            describe(edit, f"Emplacement de {name}",
                     "Laisse vide, sauf si FFmpeg n'est pas détecté ou pour utiliser une version précise.")
            row.addWidget(edit, 1)
            row.addWidget(button("Choisir", "folder", lambda e=edit: self._pick_binary(e), help=(
                f"Choisir {name}", "Sélectionne le fichier exécutable.")))
            form.addRow(name, row)
            self.path_edits[name] = edit
        card.body.addLayout(form)
        row = QHBoxLayout()
        row.addWidget(button("Appliquer et détecter", "retry", self._apply_paths, "primary", (
            "Appliquer et détecter", "Enregistre les emplacements et teste à nouveau les codecs.")))
        row.addStretch(1)
        card.body.addLayout(row)
        layout.addWidget(card)

        card = Card("Codecs disponibles sur cet ordinateur")
        self.capabilities = QPlainTextEdit()
        self.capabilities.setReadOnly(True)
        self.capabilities.setMinimumHeight(170)
        describe(self.capabilities, "Codecs disponibles",
                 "Les codecs graphiques sont testés : seuls ceux qui fonctionnent réellement sont proposés.")
        card.body.addWidget(self.capabilities)
        layout.addWidget(card)

        card = Card("Raccourcis clavier")
        grid = QGridLayout()
        half = (len(SHORTCUTS) + 1) // 2
        for i, (keys, action) in enumerate(SHORTCUTS):
            label = QLabel(keys)
            label.setObjectName("shortcut")
            grid.addWidget(label, i % half, 2 * (i // half), Qt.AlignLeft)
            grid.addWidget(QLabel(action), i % half, 2 * (i // half) + 1)
        grid.setColumnStretch(3, 1)
        grid.setHorizontalSpacing(16)
        card.body.addLayout(grid)
        layout.addWidget(card)
        layout.addStretch(1)

        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setWidget(body)
        return page

    def _pick_binary(self, edit: QLineEdit):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir l'exécutable")
        if path:
            edit.setText(path)

    def _apply_paths(self):
        for name, edit in self.path_edits.items():
            self.config[name] = engine.custom_paths[name] = edit.text().strip()
        self.save_config()
        self.detect_engine()

    def detect_engine(self):
        ffmpeg, ffprobe = engine.find_binary("ffmpeg"), engine.find_binary("ffprobe")
        if not ffmpeg or not ffprobe:
            self.status.setText("FFmpeg / FFprobe introuvable")
            self.capabilities.setPlainText("Installe FFmpeg (Windows : « winget install Gyan.FFmpeg ») "
                                           "ou indique les chemins ci-dessus.")
            self.convert.refresh_summary()
            return
        self.engine_ready = False
        self.status.setText("Détection des codecs…")

        def done(result, error):
            if error:
                self.status.setText("Détection impossible")
                self.capabilities.setPlainText(str(error))
                return
            encoders, tonemap = result
            self.convert.panel.set_available(encoders)
            usable = [v.label for k, v in VIDEO_ENCODERS.items() if k in encoders]
            gpu = [k for k in VIDEO_ENCODERS if k in encoders and k.endswith(engine.HARDWARE_SUFFIXES)]
            self.status.setText("FFmpeg prêt" + (", carte graphique utilisable" if gpu else ", processeur seul"))
            self.engine_ready = True
            self.convert.panel.tonemap.setEnabled(tonemap)
            self.capabilities.setPlainText(
                f"FFmpeg : {ffmpeg}\nFFprobe : {ffprobe}\n"
                f"Conversion HDR → SDR : {'disponible' if tonemap else 'indisponible (filtre zscale absent)'}\n\n"
                "Encodeurs vidéo utilisables :\n" + "\n".join("  • " + name for name in usable))
            self.convert.refresh_summary()

        run_async(lambda: (engine.detect_encoders(), engine.has_filter("zscale")), done)

    def save_config(self):
        panel = self.convert.panel
        self.config.update(settings=panel._expert_settings().to_dict(), easy=panel.easy.state(),
                           explain=panel.explain.isChecked(), output=self.convert.output.text(),
                           same_folder=self.convert.same_folder.isChecked(),
                           geometry=bytes(self.saveGeometry().toBase64()).decode())
        try:
            CONFIG_PATH.write_text(json.dumps(self.config, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def closeEvent(self, event):
        if self.runner.busy:
            answer = QMessageBox.question(self, "Quitter", "Un encodage est en cours. Quitter et l'annuler ?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        self.convert.stop_measure()
        self.convert.player.stop()
        self.tools.player.stop()
        self.runner.shutdown()
        self.save_config()
        event.accept()
