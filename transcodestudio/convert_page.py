"""Page « Convertir » : fichiers, pistes audio, sous-titres, préécoute, réglages."""
from __future__ import annotations

import os
import tempfile
import threading
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QRadioButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .command import (CONTAINERS, Selection, build_command, check, estimate_size, needs_two_passes, output_duration,
                      pass_files, two_pass)
from .engine import MediaFile, Stream, find_binary, human_size, human_time, probe, run
from . import icons
from .helpbar import describe
from .measure import Cancelled, measure
from .player import Player
from .theme import manager
from .runner import Job, QueueRunner, partial_path, unique_output
from .settings_panel import SettingsPanel
from .widgets import Card, Combo, button, muted, run_async

MEDIA_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv",
    ".vob", ".ogv", ".3gp", ".asf", ".divx", ".mxf", ".rmvb", ".rm", ".f4v", ".y4m", ".gif", ".dv", ".m2v",
    ".mp3", ".flac", ".wav", ".aac", ".m4a", ".ogg", ".opus", ".wma", ".ac3", ".eac3", ".dts", ".mka",
    ".aiff", ".alac", ".ape", ".wv", ".amr", ".mp2", ".thd", ".caf",
}
SUBTITLE_EXTENSIONS = {".srt", ".ass", ".ssa", ".vtt"}
LANGUAGES = {"fre": "Français", "fra": "Français", "fr": "Français", "eng": "Anglais", "en": "Anglais",
             "jpn": "Japonais", "ger": "Allemand", "deu": "Allemand", "spa": "Espagnol", "ita": "Italien",
             "por": "Portugais", "rus": "Russe", "chi": "Chinois", "zho": "Chinois", "kor": "Coréen",
             "ara": "Arabe", "dut": "Néerlandais", "nld": "Néerlandais", "pol": "Polonais", "und": "—"}


def language_name(code: str) -> str:
    return LANGUAGES.get(code.lower(), code)


def expand_paths(paths: list[str]) -> list[str]:
    """Développe les dossiers en fichiers multimédias."""
    found: list[str] = []
    for path in map(Path, paths):
        if path.is_dir():
            found += sorted(str(p) for p in path.rglob("*")
                            if p.is_file() and p.suffix.lower() in MEDIA_EXTENSIONS)
        elif path.is_file():
            found.append(str(path))
    return found


def make_table(headers: list[str], stretch: int) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setShowGrid(False)
    table.setTabKeyNavigation(False)      # Tab sort du tableau au lieu de parcourir les cellules
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(int(34 * manager.scale))
    header = table.horizontalHeader()
    for column in range(len(headers)):
        header.setSectionResizeMode(column, QHeaderView.Stretch if column == stretch
                                    else QHeaderView.ResizeToContents)
    return table


def cell(widget: QWidget) -> QWidget:
    holder = QWidget()
    holder.setObjectName("plain")
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(6, 0, 6, 0)
    layout.addWidget(widget, 0, Qt.AlignCenter)
    return holder


class Relay(QObject):
    """Transmet l'avancement du fil de mesure vers l'interface."""
    progress = Signal(int, int, object)


class ConvertPage(QWidget):
    queued = Signal(int, bool)      # nombre de travaux, lancement immédiat

    def __init__(self, runner: QueueRunner, config: dict):
        super().__init__()
        self.setObjectName("page")
        self.runner = runner
        self.config = config
        self.files: list[tuple[MediaFile, Selection]] = []
        self._loading_paths: set[str] = set()
        self._measures: dict[str, object] = {}      # clé des réglages → mesure
        self._measuring: tuple[str, threading.Event] | None = None
        self._no_measure: dict[str, str] = {}       # clé → raison de ne pas relancer
        self.auto_measure = True
        self._measure_timer = QTimer(self)          # attend la fin des réglages avant de mesurer
        self._measure_timer.setSingleShot(True)
        self._measure_timer.setInterval(600)
        self._measure_timer.timeout.connect(self._auto_measure)
        runner.idle.connect(lambda: self.refresh_summary())
        self._relay = Relay()
        self._relay.progress.connect(self._measure_progress)
        self.setAcceptDrops(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)       # respiration entre les trois colonnes
        root.addWidget(splitter, 1)
        splitter.addWidget(self._files_column())
        splitter.addWidget(self._tracks_column())
        self.panel = SettingsPanel()
        self.panel.setMinimumWidth(360)
        self.panel.set_mode(config.get("mode", "easy"))
        self.panel.mode_changed.connect(lambda mode: config.__setitem__("mode", mode))
        self.panel.changed.connect(self.refresh_summary)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([230, 620, 380])
        self.splitter = splitter
        self._compact = False
        root.addWidget(self._action_bar(config))
        self.show_file(-1)

    def _files_column(self) -> QWidget:
        card = Card("Fichiers à convertir")
        card.body.addWidget(button("Ajouter des fichiers", "file-plus", self.pick_files, "primary", (
            "Ajouter des fichiers",
            "Choisit des vidéos ou des fichiers audio. Tu peux aussi les glisser dans la fenêtre.", "Ctrl + O")))
        card.body.addWidget(button("Ajouter un dossier", "folder-plus", self.pick_folder, help=(
            "Ajouter un dossier",
            "Ajoute tous les médias d'un dossier et de ses sous-dossiers, par exemple une saison entière.",
            "Ctrl + Maj + O")))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setTextElideMode(Qt.ElideMiddle)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentRowChanged.connect(self.show_file)
        describe(self.list, "Liste des fichiers",
                 "Choisis un fichier pour voir ses pistes. Chaque fichier garde sa propre sélection. "
                 "Maj ou Ctrl pour en sélectionner plusieurs.", "Suppr : retirer")
        card.body.addWidget(self.list, 1)
        self.drop_hint = muted("Tu peux glisser des fichiers ou des dossiers ici.")
        self.drop_hint.setAlignment(Qt.AlignCenter)
        card.body.addWidget(self.drop_hint)
        card.body.addWidget(button("Retirer", "remove", self.remove_selected, help=(
            "Retirer de la liste",
            "Enlève les fichiers sélectionnés de la liste. Les fichiers restent sur le disque.", "Suppr")))
        card.body.addWidget(button("Vider la liste", "trash", self.clear, help=(
            "Vider la liste", "Enlève tous les fichiers de la liste, sans rien supprimer du disque.")))
        self.files_card = card
        shortcut = QShortcut(QKeySequence.Delete, self.list, self.remove_selected)
        shortcut.setContext(Qt.WidgetShortcut)
        return card

    def _tracks_column(self) -> QWidget:
        self.stack = QStackedWidget()

        # Aucun fichier : on invite à en ajouter.
        empty = Card()
        empty.body.addStretch(1)
        self.empty_icon = QLabel()
        self.empty_icon.setAlignment(Qt.AlignCenter)
        empty.body.addWidget(self.empty_icon)
        title = QLabel("Dépose tes vidéos ou tes musiques ici")
        title.setObjectName("title")
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        empty.body.addWidget(title)
        hint = muted("Tu choisiras ensuite les pistes audio et les sous-titres à garder.")
        hint.setAlignment(Qt.AlignCenter)
        empty.body.addWidget(hint)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Parcourir mes fichiers", "file-plus", self.pick_files, "primary", (
            "Ajouter des fichiers", "Ouvre le sélecteur de fichiers.", "Ctrl + O")))
        row.addStretch(1)
        empty.body.addLayout(row)
        empty.body.addStretch(1)
        self.stack.addWidget(empty)
        manager.changed.connect(self._theme_changed)
        self._theme_changed()

        content = QWidget()
        content.setObjectName("plain")
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)

        self.info_title = QLabel()
        self.info_title.setObjectName("title")
        self.info_title.setWordWrap(True)
        column.addWidget(self.info_title)
        self.facts = QHBoxLayout()
        self.facts.setSpacing(6)
        column.addLayout(self.facts)

        self.track_tabs = QTabWidget()
        self.track_tabs.setDocumentMode(False)
        describe(self.track_tabs.tabBar(), "Pistes du fichier",
                 "Bascule entre les pistes audio (avec la préécoute) et les sous-titres.")
        column.addWidget(self.track_tabs, 1)

        # Onglet audio
        page = QWidget()
        page.setObjectName("plain")
        audio = QVBoxLayout(page)
        self.audio_table = make_table(["Garder", "Langue", "Détails", "Principale", "Écouter"], 2)
        self.audio_table.setMinimumHeight(110)
        self.audio_table.currentCellChanged.connect(self._audio_row_changed)
        describe(self.audio_table, "Pistes audio",
                 "Coche les pistes à inclure dans le fichier converti. La piste principale est celle que le "
                 "lecteur jouera par défaut.")
        audio.addWidget(self.audio_table, 1)
        self.apply_all = button("Appliquer ces choix à tous les fichiers", "copy", self.apply_tracks_to_all, help=(
            "Appliquer à tous les fichiers",
            "Reproduit la sélection audio et sous-titres sur toute la liste, en se basant sur les langues. "
            "Idéal pour les épisodes d'une série."))
        row = QHBoxLayout()
        row.addWidget(self.apply_all)
        row.addStretch(1)
        audio.addLayout(row)
        self.track_tabs.addTab(page, "Audio")

        # Onglet sous-titres
        page = QWidget()
        page.setObjectName("plain")
        subs = QVBoxLayout(page)
        self.subs_table = make_table(["Langue", "Détails", "Que faire ?"], 1)
        describe(self.subs_table, "Sous-titres",
                 "Pour chaque piste : l'inclure (activable dans le lecteur), l'exclure, ou l'incruster "
                 "définitivement dans l'image (une seule).")
        subs.addWidget(self.subs_table, 1)
        row = QHBoxLayout()
        row.addWidget(button("Importer des sous-titres", "import", self.add_external_subtitle, help=(
            "Importer des sous-titres", "Ajoute un fichier SRT, ASS ou VTT à ce fichier vidéo.")))
        row.addWidget(button("Exporter la piste", "export", self.extract_subtitle, help=(
            "Exporter la piste sélectionnée",
            "Enregistre la piste de sous-titres choisie dans un fichier séparé.")))
        row.addStretch(1)
        subs.addLayout(row)
        self.track_tabs.addTab(page, "Sous-titres")

        # Extrait
        page = QWidget()
        page.setObjectName("plain")
        trim = QVBoxLayout(page)
        trim.addWidget(muted("Pour ne convertir qu'une partie : place le curseur de la préécoute, "
                             "puis fixe le début et la fin."))
        grid = QGridLayout()
        self.start_edit, self.end_edit = QLineEdit(), QLineEdit()
        for line, (label, edit, hint, icon, title, text) in enumerate((
                ("De", self.start_edit, "début", "mark-in", "Début au curseur",
                 "Reprend la position de la préécoute comme début de l'extrait."),
                ("À", self.end_edit, "fin", "mark-out", "Fin au curseur",
                 "Reprend la position de la préécoute comme fin de l'extrait."))):
            name = QLabel(label)
            name.setBuddy(edit)
            edit.setPlaceholderText(hint)
            edit.editingFinished.connect(self._trim_changed)
            describe(edit, f"{'Début' if line == 0 else 'Fin'} de l'extrait",
                     "Formats acceptés : 90 (secondes), 1:30 ou 0:01:30.500. Vide : "
                     + ("depuis le début." if line == 0 else "jusqu'à la fin."))
            grid.addWidget(name, line, 0)
            grid.addWidget(edit, line, 1)
            grid.addWidget(button(title, icon, lambda e=edit: self._mark(e), help=(title, text)), line, 2)
        grid.setColumnStretch(1, 1)
        trim.addLayout(grid)
        trim.addStretch(1)
        self.track_tabs.addTab(page, "Extrait")

        self.player = Player("Préécoute")
        column.addWidget(self.player)
        # Pendant qu'on règle la sortie (fenêtre étroite), la préécoute laisse sa place.
        self.track_tabs.currentChanged.connect(
            lambda _: self.player.setVisible(self.track_tabs.currentWidget() is not getattr(self, "panel", None)))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        self.stack.addWidget(scroll)
        self.stack.setMinimumWidth(440)
        return self.stack

    def _theme_changed(self):
        self.empty_icon.setPixmap(icons.pixmap("film", manager.colors["primary"], 72))
        self.files_card.setMinimumWidth(int(210 * manager.scale))
        if hasattr(self, "audio_table"):
            for table in (self.audio_table, self.subs_table):
                table.verticalHeader().setDefaultSectionSize(int(34 * manager.scale))
        if hasattr(self, "splitter"):
            self._adapt()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt()

    def _adapt(self):
        """Fenêtre étroite ou grand texte : les réglages passent dans un onglet au lieu d'être rognés."""
        compact = self.width() < 1150 * manager.scale
        if compact == self._compact:
            return
        self._compact = self.panel.in_tab = compact
        if compact:
            self.panel.setMinimumWidth(0)
            # La hauteur du panneau ne doit pas repousser la préécoute hors de l'écran.
            self.panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
            self.track_tabs.addTab(self.panel, "Réglages de sortie")
        else:
            self.track_tabs.removeTab(self.track_tabs.indexOf(self.panel))
            self.panel.setMinimumWidth(360)
            self.panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.splitter.addWidget(self.panel)
            self.panel.show()
            self.splitter.setSizes([230, 620, 380])

    def _action_bar(self, config: dict) -> QWidget:
        bar = Card()
        row = QHBoxLayout()
        label = QLabel("Dossier de destination")
        self.output = QLineEdit(config.get("output") or str(Path.home() / "Videos" / "converted"))
        label.setBuddy(self.output)
        describe(self.output, "Dossier de destination",
                 "Les fichiers convertis sont créés ici. Aucun fichier existant n'est écrasé.")
        row.addWidget(label)
        row.addWidget(self.output, 1)
        row.addWidget(button("Choisir", "folder", self.pick_output, help=(
            "Choisir le dossier de destination", "Ouvre le sélecteur de dossier.")))
        self.same_folder = QCheckBox("À côté de l'original")
        describe(self.same_folder, "À côté de l'original",
                 "Crée chaque fichier converti dans le même dossier que sa source.")
        self.same_folder.setChecked(config.get("same_folder", False))
        self.same_folder.toggled.connect(lambda on: self.output.setEnabled(not on))
        self.output.setEnabled(not self.same_folder.isChecked())
        row.addWidget(self.same_folder)
        bar.body.addLayout(row)

        row = QHBoxLayout()
        summary = QVBoxLayout()
        self.estimate = QLabel()
        self.estimate.setObjectName("estimate")
        self.estimate.setWordWrap(True)
        describe(self.estimate, "Estimation",
                 "Taille attendue du fichier converti. « Mesurer précisément » encode de courts extraits avec tes "
                 "réglages pour donner un chiffre fiable.")
        self.warnings = QLabel()
        self.warnings.setObjectName("warning")
        self.warnings.setWordWrap(True)
        summary.addWidget(self.estimate)
        summary.addWidget(self.warnings)
        row.addLayout(summary, 1)
        self.measure_button = button("Mesurer précisément", "scan", self.toggle_measure, help=(
            "Mesurer précisément la taille",
            "Encode une dizaine d'extraits répartis dans la vidéo avec exactement tes réglages, puis calcule la "
            "taille du fichier entier. De quelques secondes à quelques minutes selon le codec."))
        row.addWidget(self.measure_button, 0, Qt.AlignBottom)
        self.queue_one = button("Mettre en file", "list-plus", lambda: self.enqueue(self._selected_rows()), help=(
            "Mettre en file", "Ajoute les fichiers sélectionnés à la file d'attente, sans démarrer.", "Ctrl + M"))
        self.queue_all = button("Tout mettre en file", "queue",
                                lambda: self.enqueue(range(len(self.files))), help=(
                                    "Tout mettre en file",
                                    "Ajoute tous les fichiers de la liste à la file d'attente.",
                                    "Ctrl + Maj + M"))
        self.encode_now = button("Convertir maintenant", "bolt",
                                 lambda: self.enqueue([self.list.currentRow()], now=True), "action", (
                                     "Convertir maintenant",
                                     "Lance tout de suite la conversion du fichier affiché avec les réglages "
                                     "de droite.", "Ctrl + Entrée"))
        for widget in (self.queue_one, self.queue_all, self.encode_now):
            row.addWidget(widget, 0, Qt.AlignBottom)
        bar.body.addLayout(row)
        return bar

    # ── Fichiers ────────────────────────────────────────────────────────────
    def pick_files(self):
        patterns = " ".join(f"*{e}" for e in sorted(MEDIA_EXTENSIONS))
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des médias", self.config.get("last_dir", ""),
                                                f"Médias ({patterns});;Tous les fichiers (*)")
        if paths:
            self.config["last_dir"] = str(Path(paths[0]).parent)
            self.add_paths(paths)

    def pick_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Ajouter un dossier", self.config.get("last_dir", ""))
        if folder:
            self.config["last_dir"] = folder
            self.add_paths([folder])

    def add_paths(self, paths: list[str]):
        known = {os.path.normcase(m.path) for m, _ in self.files} | self._loading_paths
        new = [p for p in expand_paths(paths) if os.path.normcase(p) not in known]
        if not new:
            return
        self._loading_paths |= {os.path.normcase(p) for p in new}
        self.drop_hint.setText(f"Analyse de {len(new)} fichier(s)…")
        self.drop_hint.show()

        def work():
            results, errors = [], []
            for path in new:
                try:
                    results.append(probe(path))
                except Exception as error:
                    errors.append(f"{Path(path).name} : {error}")
            return results, errors

        def done(result, error):
            self._loading_paths -= {os.path.normcase(p) for p in new}
            results, errors = result if result else ([], [str(error)])
            first = len(self.files)
            for media in results:
                self.files.append((media, Selection.everything(media)))
                length = human_time(media.duration)
                item = QListWidgetItem(f"{media.name}\n{length}, {human_size(media.size)}")
                item.setToolTip(media.path)
                self.list.addItem(item)
            self.drop_hint.setText("Tu peux glisser des fichiers ou des dossiers ici.")
            self.drop_hint.setVisible(not self.files)
            if results and self.list.currentRow() < 0:
                self.list.setCurrentRow(first)
            self.refresh_summary()
            if errors:
                QMessageBox.warning(self, "Fichiers ignorés", "\n".join(errors[:12]))

        run_async(work, done)

    def remove_selected(self):
        rows = sorted({self.list.row(i) for i in self.list.selectedItems()}, reverse=True)
        self.list.blockSignals(True)
        for row in rows:
            self.files.pop(row)
            self.list.takeItem(row)
        self.list.blockSignals(False)
        self.drop_hint.setVisible(not self.files)
        self.show_file(self.list.currentRow())

    def clear(self):
        self.list.blockSignals(True)
        self.list.clear()
        self.list.blockSignals(False)
        self.files.clear()
        self.drop_hint.show()
        self.show_file(-1)

    def current(self) -> tuple[MediaFile, Selection] | None:
        row = self.list.currentRow()
        return self.files[row] if 0 <= row < len(self.files) else None

    def _selected_rows(self) -> list[int]:
        rows = sorted({self.list.row(i) for i in self.list.selectedItems()})
        return rows or [self.list.currentRow()]

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        subs = [p for p in paths if Path(p).suffix.lower() in SUBTITLE_EXTENSIONS]
        if subs and self.current():
            self._attach_subtitles(subs)
        self.add_paths([p for p in paths if p not in subs])
        event.acceptProposedAction()

    # ── Pistes ──────────────────────────────────────────────────────────────
    def show_file(self, row: int):
        entry = self.files[row] if 0 <= row < len(self.files) else None
        self.audio_table.blockSignals(True)
        self.audio_table.setRowCount(0)
        self.subs_table.setRowCount(0)
        self.audio_table.blockSignals(False)
        self.stack.setCurrentIndex(1 if entry else 0)
        if not entry:
            self.start_edit.clear()
            self.end_edit.clear()
            self.player.load(None)
            self.refresh_summary()
            return
        media, sel = entry
        self.info_title.setText(media.name)
        self._show_facts(media)
        self._fill_audio(media, sel)
        self._fill_subtitles(media, sel)
        self.track_tabs.setTabText(0, f"Audio ({len(media.audio)})")
        self.track_tabs.setTabText(1, f"Sous-titres ({len(media.subtitles)})")
        self.start_edit.setText(format_position(sel.start) if sel.start else "")
        self.end_edit.setText(format_position(sel.end) if sel.end else "")
        self.player.load(media)
        if media.audio:
            self.audio_table.blockSignals(True)
            self.audio_table.selectRow(0)
            self.audio_table.blockSignals(False)
        self.refresh_summary()

    def _show_facts(self, media: MediaFile):
        while self.facts.count():
            item = self.facts.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        video = media.video
        facts = [("Durée", human_time(media.duration)), ("Taille", human_size(media.size))]
        if video:
            facts += [("Image", f"{video.width}×{video.height}"), ("Codec", video.codec.upper())]
            if video.is_hdr:
                facts.append(("Couleur", "HDR"))
        for name, value in facts:
            label = QLabel(f"{name} {value}")
            label.setObjectName("fact")
            self.facts.addWidget(label)
        self.facts.addStretch(1)

    @staticmethod
    def _describe_audio(stream: Stream) -> str:
        layout = stream.layout or f"{stream.channels} canaux"
        parts = [stream.codec.upper(), layout]
        if stream.bit_rate:
            parts.append(f"{stream.bit_rate / 1000:.0f} kb/s")
        if stream.title:
            parts.append(stream.title)
        return ", ".join(parts)

    def _fill_audio(self, media: MediaFile, sel: Selection):
        group = QButtonGroup(self.audio_table)
        for row, stream in enumerate(media.audio):
            language = language_name(stream.language)
            name = f"{language if language != '—' else 'langue inconnue'} (piste {stream.index})"
            self.audio_table.insertRow(row)
            check_box = QCheckBox()
            check_box.setChecked(stream.index in sel.audio)
            check_box.toggled.connect(lambda on, i=stream.index: self._toggle_audio(i, on))
            describe(check_box, f"Garder la piste {name}",
                     "Coché : la piste est incluse dans le fichier converti. Barre d'espace pour cocher.")
            self.audio_table.setCellWidget(row, 0, cell(check_box))
            self.audio_table.setItem(row, 1, QTableWidgetItem(language))
            details = QTableWidgetItem(self._describe_audio(stream))
            details.setToolTip(details.text())
            self.audio_table.setItem(row, 2, details)
            radio = QRadioButton()
            radio.setChecked(stream.index == sel.default_audio)
            radio.toggled.connect(lambda on, i=stream.index: on and setattr(sel, "default_audio", i))
            describe(radio, f"Piste principale : {name}",
                     "Cette piste sera jouée par défaut à l'ouverture du fichier converti.")
            group.addButton(radio)
            self.audio_table.setCellWidget(row, 3, cell(radio))
            listen = button("", "play", lambda r=row, i=stream.index: self._listen(r, i), "icon", (
                f"Écouter la piste {name}", "Lance la préécoute de cette piste à la position du curseur."))
            self.audio_table.setCellWidget(row, 4, cell(listen))

    def _audio_row_changed(self, row, _column, previous, _previous_column):
        entry = self.current()
        if entry and row != previous and 0 <= row < len(entry[0].audio):
            self.player.load(entry[0], entry[0].audio[row].index, autoplay=self.player.playing)

    def _listen(self, row: int, index: int):
        entry = self.current()
        if not entry:
            return
        self.audio_table.blockSignals(True)
        self.audio_table.selectRow(row)
        self.audio_table.blockSignals(False)
        self.player.load(entry[0], index, autoplay=True)

    def _toggle_audio(self, index: int, on: bool):
        media, sel = self.current()
        chosen = set(sel.audio) | {index} if on else set(sel.audio) - {index}
        sel.audio = [s.index for s in media.audio if s.index in chosen]
        self.refresh_summary()

    def _fill_subtitles(self, media: MediaFile, sel: Selection):
        row = 0
        for stream in media.subtitles:
            self.subs_table.insertRow(row)
            self.subs_table.setItem(row, 0, QTableWidgetItem(language_name(stream.language)))
            kind = "texte" if stream.is_text_subtitle else "image"
            flags = ", forcé" if stream.forced else ""
            title = f", {stream.title}" if stream.title else ""
            self.subs_table.setItem(row, 1, QTableWidgetItem(f"Piste {stream.index}, {stream.codec} ({kind}){flags}{title}"))
            action = Combo([("Inclure", "keep"), ("Exclure", "off"), ("Incruster dans l'image", "burn")])
            action.select(sel.subtitles.get(stream.index, "off"))
            describe(action, f"Sous-titre {language_name(stream.language)} (piste {stream.index})",
                     "Inclure : activable dans le lecteur. Exclure : absent du fichier. Incruster : dessiné "
                     "dans l'image, impossible à désactiver ensuite.")
            action.currentIndexChanged.connect(
                lambda _, a=action, i=stream.index: self._set_subtitle(i, a.currentData()))
            self.subs_table.setCellWidget(row, 2, action)
            row += 1
        for path in sel.external_subs + ([sel.burn_external] if sel.burn_external else []):
            self.subs_table.insertRow(row)
            self.subs_table.setItem(row, 0, QTableWidgetItem("Externe"))
            item = QTableWidgetItem(Path(path).name)
            item.setToolTip(path)
            self.subs_table.setItem(row, 1, item)
            action = Combo([("Inclure", "keep"), ("Retirer", "off"), ("Incruster dans l'image", "burn")])
            action.select("burn" if path == sel.burn_external else "keep")
            describe(action, f"Sous-titres importés : {Path(path).name}",
                     "Inclure comme piste, incruster dans l'image ou retirer.")
            action.currentIndexChanged.connect(lambda _, a=action, p=path: self._set_external(p, a.currentData()))
            self.subs_table.setCellWidget(row, 2, action)
            row += 1

    def _refill_subtitles(self):
        entry = self.current()
        if entry:
            self.subs_table.setRowCount(0)
            self._fill_subtitles(*entry)
            self.refresh_summary()

    def _single_burn(self, sel: Selection):
        """Une seule piste peut être incrustée : les autres repassent en exclues."""
        for index, mode in sel.subtitles.items():
            if mode == "burn":
                sel.subtitles[index] = "off"
        if sel.burn_external:
            sel.external_subs.append(sel.burn_external)
            sel.burn_external = ""

    def _set_subtitle(self, index: int, mode: str):
        _, sel = self.current()
        if mode == "burn":
            self._single_burn(sel)
        sel.subtitles[index] = mode
        self._refill_subtitles()

    def _set_external(self, path: str, mode: str):
        _, sel = self.current()
        if mode == "burn":
            self._single_burn(sel)
        if path in sel.external_subs:
            sel.external_subs.remove(path)
        if sel.burn_external == path:
            sel.burn_external = ""
        if mode == "keep":
            sel.external_subs.append(path)
        elif mode == "burn":
            sel.burn_external = path
        self._refill_subtitles()

    def add_external_subtitle(self):
        entry = self.current()
        if not entry:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Ajouter des sous-titres", str(Path(entry[0].path).parent),
                                                "Sous-titres (*.srt *.ass *.ssa *.vtt)")
        if paths:
            self._attach_subtitles(paths)

    def _attach_subtitles(self, paths: list[str]):
        _, sel = self.current()
        sel.external_subs += [p for p in paths if p not in sel.external_subs and p != sel.burn_external]
        self._refill_subtitles()

    def extract_subtitle(self):
        entry = self.current()
        row = self.subs_table.currentRow()
        if not entry or not 0 <= row < len(entry[0].subtitles):
            QMessageBox.information(self, "Extraction", "Sélectionne une piste intégrée dans la liste.")
            return
        media = entry[0]
        stream = media.subtitles[row]
        ext = {"ass": "ass", "ssa": "ass", "hdmv_pgs_subtitle": "sup", "webvtt": "vtt",
               "dvd_subtitle": "mks", "dvb_subtitle": "mks"}.get(stream.codec, "srt")
        suggestion = str(Path(media.path).with_suffix(f".{stream.language}.{ext}"))
        out, _ = QFileDialog.getSaveFileName(self, "Extraire les sous-titres", suggestion, f"*.{ext}")
        if not out:
            return
        codec = ["-c:s", "copy"] if ext in ("sup", "mks") else []
        command = [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", media.path,
                   "-map", f"0:{stream.index}", *codec, out]

        def done(result, error):
            if error or result.returncode:
                QMessageBox.warning(self, "Extraction", str(error or result.stderr[-1500:]))
            else:
                QMessageBox.information(self, "Extraction", f"Sous-titres enregistrés :\n{out}")

        run_async(lambda: run(command), done)

    def apply_tracks_to_all(self):
        entry = self.current()
        if not entry:
            return
        media, sel = entry
        audio_languages = [media.stream(i).language for i in sel.audio]
        default = media.stream(sel.default_audio).language if sel.default_audio in sel.audio else None
        sub_modes = {(media.stream(i).language, media.stream(i).forced): mode for i, mode in sel.subtitles.items()}
        missing = []
        for other, other_sel in self.files:
            if other is media:
                continue
            other_sel.audio = [s.index for s in other.audio if s.language in audio_languages]
            if audio_languages and other.audio and not other_sel.audio:
                missing.append(other.name)
                other_sel.audio = [other.audio[0].index]
            other_sel.default_audio = next((i for i in other_sel.audio if other.stream(i).language == default),
                                           other_sel.audio[0] if other_sel.audio else None)
            other_sel.subtitles = {s.index: sub_modes.get((s.language, s.forced), "off") for s in other.subtitles}
            burned = [i for i, m in other_sel.subtitles.items() if m == "burn"]
            for index in burned[1:]:
                other_sel.subtitles[index] = "off"
        message = f"Sélection appliquée à {max(0, len(self.files) - 1)} fichier(s)."
        if missing:
            message += "\n\nLangue absente, première piste audio conservée pour :\n" + "\n".join(missing[:10])
        QMessageBox.information(self, "Pistes", message)

    # ── Découpe ─────────────────────────────────────────────────────────────
    def _mark(self, edit: QLineEdit):
        if self.current():
            edit.setText(format_position(self.player.position))
            self._trim_changed()

    def _trim_changed(self):
        entry = self.current()
        if not entry:
            return
        sel = entry[1]
        for edit, name in ((self.start_edit, "start"), (self.end_edit, "end")):
            try:
                setattr(sel, name, parse_position(edit.text()))
            except ValueError:
                edit.setText(format_position(getattr(sel, name)) if getattr(sel, name) else "")
        self.refresh_summary()

    # ── Mise à la file ──────────────────────────────────────────────────────
    def refresh_summary(self):
        entry = self.current()
        self._measure_timer.stop()
        has_ffmpeg = bool(find_binary("ffmpeg"))
        for button in (self.queue_one, self.queue_all, self.encode_now):
            button.setEnabled(entry is not None and has_ffmpeg)
        self.apply_all.setEnabled(len(self.files) > 1)
        self.measure_button.setEnabled(entry is not None and has_ffmpeg)
        if entry:
            video = entry[0].video
            self.panel.easy.set_hdr(bool(video and video.is_hdr))
        if not entry:
            self.estimate.setText("Ajoute un fichier pour commencer.")
            self.warnings.setText("" if has_ffmpeg else "FFmpeg introuvable : indique son chemin dans Réglages.")
            self.warnings.setVisible(not has_ffmpeg)
            return
        media, sel = entry
        settings = self.panel.settings()
        errors, warnings = check(media, sel, settings)
        key = self._measure_key(media, sel, settings)
        if self._measuring and self._measuring[0] != key:
            self._measuring[1].set()                # les réglages ont changé : mesure périmée
        measured = self._measures.get(key)
        self.measure_button.setEnabled(has_ffmpeg and not errors)
        if errors:
            self.estimate.setText("Réglages incompatibles")
        elif measured:
            label = "Taille calculée" if measured.exact else "Taille mesurée"
            self.estimate.setText(f"{label} : {human_size(measured.size)} "
                                  f"(entre {human_size(measured.low)} et {human_size(measured.high)})")
        elif not (self._measuring and self._measuring[0] == key):
            size, reliable = estimate_size(media, sel, settings)
            if reliable:
                self.estimate.setText(f"Taille calculée : environ {human_size(size)} pour "
                                      f"{human_time(output_duration(media, sel))} de contenu")
            # Jamais de chiffre deviné : sans calcul sûr, on mesure.
            elif key in self._no_measure:
                self.estimate.setText(self._no_measure[key])
            elif self.runner.busy:
                self.estimate.setText("Taille : sera mesurée après la conversion en cours")
            elif not self.auto_measure:
                self.estimate.setText("Taille : clique sur « Mesurer précisément »")
            else:
                self.estimate.setText("Calcul de la taille…")
                if not self._measuring:
                    self._measure_timer.start()
        self.warnings.setText("\n".join(["Impossible : " + e for e in errors] + ["Attention : " + w for w in warnings]))
        self.warnings.setVisible(bool(errors or warnings))
        self.encode_now.setEnabled(has_ffmpeg and not errors)

    # ── Mesure de la taille ─────────────────────────────────────────────────
    @staticmethod
    def _measure_key(media, sel, settings) -> str:
        return repr((media.path, sel, settings))

    def toggle_measure(self):
        self._measure_timer.stop()
        if self._measuring:
            key, cancel = self._measuring
            self._no_measure[key] = "Mesure arrêtée"
            cancel.set()
            return
        self._start_measure(asked=True)

    def _auto_measure(self):
        if not self._measuring and not self.runner.busy:
            self._start_measure(asked=False)

    def _start_measure(self, asked: bool):
        entry = self.current()
        if not entry:
            return
        media, sel = entry
        settings = self.panel.settings()
        sel = Selection(list(sel.audio), sel.default_audio, dict(sel.subtitles), list(sel.external_subs),
                        sel.burn_external, sel.start, sel.end)
        if check(media, sel, settings)[0]:
            return
        key, cancel = self._measure_key(media, sel, settings), threading.Event()
        self._no_measure.pop(key, None)
        self._measuring = (key, cancel)
        self.measure_button.setText("Arrêter la mesure")
        self.estimate.setText("Calcul de la taille…")

        def done(result, error):
            self._measuring = None
            self.measure_button.setText("Mesurer précisément")
            if result:
                self._measures[key] = result
            elif error and not isinstance(error, Cancelled):
                self._no_measure[key] = "Taille impossible à mesurer pour ce fichier"
            self.refresh_summary()
            if asked and error and not isinstance(error, Cancelled):
                QMessageBox.warning(self, "Mesure impossible", str(error))

        run_async(lambda: measure(media, sel, settings, self._relay.progress.emit, cancel), done)

    def _measure_progress(self, done: int, total: int, partial):
        if not self._measuring or self._measuring[1].is_set():
            return
        # Pas de chiffre provisoire : sur un contenu variable, il peut être faux d'un quart.
        self.estimate.setText(f"Calcul de la taille… {done * 100 // total} %")

    def stop_measure(self):
        self.auto_measure = False
        self._measure_timer.stop()
        if self._measuring:
            self._measuring[1].set()

    def make_jobs(self, media: MediaFile, sel: Selection, taken: set[str]) -> list[Job]:
        settings = self.panel.settings()
        cont = CONTAINERS[settings.container]
        folder = (Path(media.path).parent if self.same_folder.isChecked()
                  else Path(self.output.text().strip() or ".").expanduser().resolve())
        # Les formats audio à piste unique produisent un fichier par piste cochée.
        if not cont.video and not cont.multi_audio and len(sel.audio) > 1:
            variants = [(Selection(audio=[i], default_audio=i, start=sel.start, end=sel.end),
                         f"_{media.stream(i).language}{n}") for n, i in enumerate(sel.audio, 1)]
        else:
            variants = [(sel, "")]
        jobs = []
        source = os.path.normcase(os.path.abspath(media.path))
        for variant, suffix in variants:
            stem = Path(media.path).stem + suffix
            if os.path.normcase(str(folder / f"{stem}.{cont.ext}")) == source:
                stem += "_encodé"
            output = unique_output(folder, stem, cont.ext, taken)
            taken.add(os.path.normcase(output))
            command = build_command(media, variant, settings, partial_path(output))
            job = Job(title=media.name, output=output, command=command, duration=output_duration(media, variant))
            if needs_two_passes(media, settings):
                stats = str(Path(tempfile.gettempdir()) / f"cvc_passe_{uuid.uuid4().hex[:8]}")
                job.analysis, job.command = two_pass(command, stats)
                job.cleanup += pass_files(stats)
            jobs.append(job)
        return jobs

    def enqueue(self, rows, now: bool = False):
        self._measure_timer.stop()
        if now and self._measuring:
            self._measuring[1].set()                # la conversion passe avant la mesure
        taken = self.runner.reserved_outputs()
        jobs, problems = [], []
        for row in rows:
            if not 0 <= row < len(self.files):
                continue
            media, sel = self.files[row]
            try:
                jobs += self.make_jobs(media, sel, taken)
            except (ValueError, RuntimeError, OSError) as error:
                problems.append(f"{media.name} : {error}")
        for job in jobs:
            self.runner.run_now(job) if now else self.runner.add(job)
        if problems:
            QMessageBox.warning(self, "Fichiers non ajoutés", "\n".join(problems[:12]))
        if jobs:
            self.queued.emit(len(jobs), now)

    def pick_output(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier de sortie", self.output.text())
        if folder:
            self.output.setText(str(Path(folder)))
            self.same_folder.setChecked(False)


def format_position(seconds: float) -> str:
    h, rem = divmod(round(seconds * 1000), 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:d}:{m:02d}:{s:02d}.{ms:03d}"


def parse_position(text: str) -> float:
    """Accepte « 90 », « 1:30 » ou « 0:01:30.500 ». Vide = 0."""
    text = text.strip().replace(",", ".")
    if not text:
        return 0.0
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(text)
    value = 0.0
    for part in parts:
        number = float(part)
        if number < 0:
            raise ValueError(text)
        value = value * 60 + number
    return value
