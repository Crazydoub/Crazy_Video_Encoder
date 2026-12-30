"""Page « Outils »."""
from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLabel,
                               QListWidget, QMessageBox, QPlainTextEdit, QScrollArea, QSpinBox, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from . import tools
from .convert_page import format_position, make_table
from .engine import find_binary, probe, run
from .helpbar import describe
from .player import Player
from .runner import Job, QueueRunner, partial_path, unique_output
from .widgets import Card, Combo, button, muted, run_async


class ToolsPage(QWidget):
    def __init__(self, runner: QueueRunner):
        super().__init__()
        self.setObjectName("page")
        self.runner = runner
        self.media = None
        self.segments: list[tuple[float, float]] = []
        self.mark = [0.0, 0.0]
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        tabs = QTabWidget()
        root.addWidget(tabs)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._cut_tab())
        tabs.addTab(scroll, "Découper")
        tabs.addTab(self._join_tab(), "Assembler")
        tabs.addTab(self._analysis_tab(), "Analyser")
        describe(tabs.tabBar(), "Outils", "Découper un fichier, en assembler plusieurs, ou contrôler une vidéo.")

    # ── Découpe ─────────────────────────────────────────────────────────────
    def _cut_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("plain")
        layout = QVBoxLayout(page)
        row = QHBoxLayout()
        row.addWidget(button("Ouvrir une vidéo", "folder", self.open_media, "primary", (
            "Ouvrir une vidéo à découper", "Charge le fichier dans le lecteur de repérage.")))
        self.source_label = muted("Aucun fichier.")
        row.addWidget(self.source_label, 1)
        layout.addLayout(row)
        self.player = Player("Repérage (image et son)")
        layout.addWidget(self.player)

        row = QHBoxLayout()
        row.addWidget(button("Début au curseur", "mark-in", lambda: self._mark(0), help=(
            "Début au curseur", "Marque la position actuelle comme début du segment.")))
        row.addWidget(button("Fin au curseur", "mark-out", lambda: self._mark(1), help=(
            "Fin au curseur", "Marque la position actuelle comme fin du segment.")))
        self.mark_label = QLabel()
        row.addWidget(self.mark_label)
        row.addWidget(button("Ajouter le segment", "list-plus", self.add_segment, help=(
            "Ajouter le segment", "Ajoute la plage début–fin à la liste des morceaux à extraire.")))
        row.addStretch(1)
        layout.addLayout(row)
        row = QHBoxLayout()
        label = QLabel("Sensibilité de détection")
        row.addWidget(label)
        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0.05, 0.95)
        self.threshold.setSingleStep(0.05)
        self.threshold.setValue(0.35)
        describe(self.threshold, "Sensibilité de détection",
                 "Valeur basse : beaucoup de coupes détectées. Valeur haute : seulement les changements nets.")
        row.addWidget(self.threshold)
        self.scene_button = button("Détecter les scènes", "scan", self.detect_scenes, help=(
            "Détecter les scènes",
            "Analyse la vidéo et propose un segment par changement de plan. Peut prendre plusieurs minutes."))
        row.addWidget(self.scene_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.segment_table = make_table(["#", "Début", "Fin", "Durée"], 3)
        self.segment_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        describe(self.segment_table, "Segments", "Les morceaux qui seront exportés, un fichier par ligne.")
        self.segment_table.setMinimumHeight(110)
        layout.addWidget(self.segment_table, 1)

        row = QHBoxLayout()
        row.addWidget(button("Retirer", "remove", self.remove_segments, help=(
            "Retirer le segment", "Enlève les segments sélectionnés.")))
        row.addWidget(button("Vider", "trash", lambda: self._set_segments([]), help=(
            "Vider les segments", "Efface toute la liste.")))
        row.addStretch(1)
        self.cut_mode = Combo([("Rapide, sans perte", False), ("Précis, réencodé", True)])
        describe(self.cut_mode, "Mode de découpe",
                 "Rapide : copie sans réencodage, la coupe se cale sur l'image clé la plus proche. Précis : "
                 "réencode en H.264 pour couper à l'image exacte.")
        self.cut_mode.setMinimumContentsLength(18)
        row.addWidget(self.cut_mode)
        row.addWidget(button("Exporter les segments", "export", self.export_segments, "primary", (
            "Exporter les segments", "Choisis un dossier : chaque segment est créé via la file d'attente.")))
        layout.addLayout(row)
        self._show_mark()
        return page

    def open_media(self):
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir une vidéo")
        if path:
            self.load_media(path)

    def load_media(self, path: str):
        def done(media, error):
            if error:
                QMessageBox.warning(self, "Ouverture", str(error))
                return
            self.media = media
            self.source_label.setText(media.path)
            self.player.load(media)
            self.mark = [0.0, media.duration]
            self._set_segments([])
            self._show_mark()

        run_async(lambda: probe(path), done)

    def _mark(self, side: int):
        if self.media:
            self.mark[side] = self.player.position
            self._show_mark()

    def _show_mark(self):
        self.mark_label.setText(f"{format_position(self.mark[0])}  →  {format_position(self.mark[1])}")

    def add_segment(self):
        if not self.media or self.mark[1] <= self.mark[0]:
            QMessageBox.information(self, "Segment", "Ouvre une vidéo et choisis une fin après le début.")
            return
        self._set_segments(self.segments + [(self.mark[0], self.mark[1])])

    def _set_segments(self, segments):
        self.segments = list(segments)
        self.segment_table.setRowCount(len(self.segments))
        for row, (a, b) in enumerate(self.segments):
            for column, value in enumerate((str(row + 1), format_position(a), format_position(b),
                                            format_position(b - a))):
                self.segment_table.setItem(row, column, QTableWidgetItem(value))

    def remove_segments(self):
        rows = {i.row() for i in self.segment_table.selectedIndexes()}
        self._set_segments([s for i, s in enumerate(self.segments) if i not in rows])

    def detect_scenes(self):
        if not self.media or not self.media.video:
            QMessageBox.information(self, "Scènes", "Ouvre d'abord une vidéo.")
            return
        media, threshold = self.media, self.threshold.value()
        self.scene_button.setEnabled(False)
        self.scene_button.setText("Analyse en cours…")

        def done(segments, error):
            self.scene_button.setEnabled(True)
            self.scene_button.setText("Détecter les scènes")
            if error:
                QMessageBox.warning(self, "Scènes", str(error))
            elif self.media is media:
                self._set_segments(segments)

        run_async(lambda: tools.detect_scenes(media, threshold), done)

    def export_segments(self):
        if not self.media or not self.segments:
            QMessageBox.information(self, "Découpe", "Ajoute au moins un segment.")
            return
        folder = QFileDialog.getExistingDirectory(self, "Dossier de sortie", str(Path(self.media.path).parent))
        if not folder:
            return
        taken = self.runner.reserved_outputs()
        try:
            for i, (a, b) in enumerate(self.segments, 1):
                output = unique_output(Path(folder), f"{Path(self.media.path).stem}_segment_{i:02d}", "mkv", taken)
                taken.add(os.path.normcase(output))
                command = tools.segment_command(self.media, a, b, partial_path(output), self.cut_mode.currentData())
                self.runner.add(Job(f"{self.media.name} [{i}]", output, command, b - a, immediate=True))
        except (ValueError, RuntimeError) as error:
            QMessageBox.warning(self, "Découpe", str(error))
            return
        self.runner._pump()
        QMessageBox.information(self, "Découpe", "Segments ajoutés : suis leur progression dans la file d'attente.")

    # ── Assemblage ──────────────────────────────────────────────────────────
    def _join_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(muted("Met bout à bout, sans réencodage, des fichiers de mêmes codecs et dimensions. "
                               "Glisse les lignes pour changer l'ordre."))
        self.join_list = QListWidget()
        self.join_list.setDragDropMode(QAbstractItemView.InternalMove)
        self.join_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        describe(self.join_list, "Fichiers à assembler", "Ils sont mis bout à bout de haut en bas.")
        layout.addWidget(self.join_list, 1)
        row = QHBoxLayout()
        row.addWidget(button("Ajouter des fichiers", "file-plus", self._join_add, help=(
            "Ajouter des fichiers", "Choisis les vidéos à assembler, de mêmes codecs et dimensions.")))
        row.addWidget(button("Retirer", "remove", lambda: [self.join_list.takeItem(self.join_list.row(i))
                                                           for i in self.join_list.selectedItems()], help=(
            "Retirer", "Enlève les fichiers sélectionnés de la liste d'assemblage.")))
        row.addStretch(1)
        row.addWidget(button("Assembler", "join", self.join, "primary", (
            "Assembler les vidéos", "Crée un seul fichier MKV sans réencoder.")))
        layout.addLayout(row)
        return page

    def _join_add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Fichiers à assembler")
        self.join_list.addItems(paths)

    def join(self):
        paths = [self.join_list.item(i).text() for i in range(self.join_list.count())]
        if len(paths) < 2:
            QMessageBox.information(self, "Assemblage", "Ajoute au moins deux fichiers.")
            return
        first = Path(paths[0])
        out, _ = QFileDialog.getSaveFileName(self, "Fichier assemblé",
                                             str(first.with_name(first.stem + "_assemblé.mkv")), "Matroska (*.mkv)")
        if not out:
            return
        out = str(Path(out).with_suffix(".mkv"))
        if Path(out).resolve() in [Path(p).resolve() for p in paths]:
            QMessageBox.warning(self, "Assemblage", "La sortie ne peut pas être l'un des fichiers source.")
            return
        output = unique_output(Path(out).parent, Path(out).stem, "mkv", self.runner.reserved_outputs())

        def done(result, error):
            if error:
                QMessageBox.warning(self, "Assemblage", str(error))
                return
            command, manifest, duration = result
            self.runner.run_now(Job(Path(output).stem, output, command, duration, cleanup=[manifest]))
            QMessageBox.information(self, "Assemblage", "Ajouté à la file d'attente.")

        run_async(lambda: tools.join_command(paths, partial_path(output)), done)

    # ── Analyse ─────────────────────────────────────────────────────────────
    def _analysis_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        card = Card()
        row = QHBoxLayout()
        self.analysis_buttons = [
            button("Inspecter un fichier", "info", self.media_info, help=(
                "Inspecter un fichier", "Affiche toutes les informations techniques : pistes, codecs, chapitres.")),
            button("Vérifier l'intégrité", "shield", self.integrity, help=(
                "Vérifier l'intégrité", "Décode tout le fichier pour repérer les erreurs ou la corruption.")),
            button("Comparer la qualité", "compare", self.compare, help=(
                "Comparer la qualité",
                "Mesure la fidélité d'un encodage par rapport à l'original (SSIM et PSNR).")),
            button("Créer des vignettes", "image", self.thumbnails, help=(
                "Créer des vignettes", "Enregistre une image à intervalle régulier dans un dossier.")),
        ]
        for widget in self.analysis_buttons:
            row.addWidget(widget)
        row.addStretch(1)
        card.body.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Intervalle des vignettes"))
        self.interval = QSpinBox()
        self.interval.setRange(1, 600)
        self.interval.setValue(10)
        self.interval.setPrefix("toutes les ")
        self.interval.setSuffix(" s")
        describe(self.interval, "Intervalle des vignettes", "Une image est enregistrée toutes les N secondes.")
        row.addWidget(self.interval)
        row.addStretch(1)
        card.body.addLayout(row)
        layout.addWidget(card)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("Les résultats s'affichent ici.")
        describe(self.report, "Résultats", "Le compte rendu de l'analyse ; tu peux le copier.")
        layout.addWidget(self.report, 1)
        return page

    def _analyse(self, title: str, function):
        if not find_binary("ffmpeg"):
            QMessageBox.warning(self, title, "FFmpeg introuvable.")
            return
        for widget in self.analysis_buttons:
            widget.setEnabled(False)
        self.report.setPlainText(f"{title} en cours…")

        def done(result, error):
            for widget in self.analysis_buttons:
                widget.setEnabled(True)
            self.report.setPlainText(f"{title} — échec :\n{error}" if error else result)

        run_async(function, done)

    def _pick(self, title: str) -> str:
        return QFileDialog.getOpenFileName(self, title)[0]

    def media_info(self):
        path = self._pick("Fichier à inspecter")
        if path:
            command = [find_binary("ffprobe") or "ffprobe", "-v", "error", "-show_format", "-show_streams",
                       "-show_chapters", "-of", "json", path]
            self._analyse("Inspection", lambda: json.dumps(json.loads(run(command).stdout), indent=2,
                                                           ensure_ascii=False))

    def integrity(self):
        path = self._pick("Fichier à vérifier")
        if path:
            self._analyse("Vérification", lambda: tools.verify_integrity(path))

    def compare(self):
        source = self._pick("Vidéo source (référence)")
        encoded = self._pick("Vidéo encodée à comparer") if source else ""
        if encoded:
            self._analyse("Comparaison SSIM / PSNR", lambda: tools.compare_quality(source, encoded))

    def thumbnails(self):
        path = self._pick("Vidéo")
        folder = QFileDialog.getExistingDirectory(self, "Dossier des vignettes") if path else ""
        if folder:
            every = self.interval.value()
            self._analyse("Vignettes", lambda: tools.make_thumbnails(probe(path), folder, every))
