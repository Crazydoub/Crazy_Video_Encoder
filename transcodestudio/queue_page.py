"""Page « File d'attente »."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QIcon
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from . import icons
from .convert_page import make_table
from .helpbar import describe
from .theme import manager
from .engine import human_time
from .runner import CANCELLED, DONE, FAILED, RUNNING, WAITING, Job, QueueRunner
from .widgets import Card, Combo, button, muted

# Chaque état a son icône en plus de sa couleur : lisible sans distinguer les teintes.
STATES = {WAITING: ("clock", "muted"), RUNNING: ("convert", "primary"), DONE: ("done", "success"),
          FAILED: ("error", "error"), CANCELLED: ("cancelled", "warning")}


class QueuePage(QWidget):
    def __init__(self, runner: QueueRunner, config: dict):
        super().__init__()
        self.setObjectName("page")
        self.runner = runner
        self.config = config
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        card = Card()
        row = QHBoxLayout()
        self.start = button("Lancer la file", "play", runner.start, "primary", (
            "Lancer la file", "Convertit tous les fichiers en attente, dans l'ordre du tableau.", "Ctrl + L"))
        self.stop = button("Tout arrêter", "stop", runner.stop, help=(
            "Tout arrêter", "Interrompt les conversions en cours. Les fichiers inachevés sont supprimés."))
        row.addWidget(self.start)
        row.addWidget(self.stop)
        row.addStretch(1)
        label = QLabel("Conversions en même temps")
        row.addWidget(label)
        self.parallel = Combo([(str(n), n) for n in (1, 2, 3, 4)])
        label.setBuddy(self.parallel)
        describe(self.parallel, "Conversions en même temps",
                 "Plusieurs à la fois vont plus vite avec une carte graphique ou un processeur puissant. "
                 "En cas de doute, laisse 1.")
        self.parallel.select(config.get("parallel", 1))
        self.parallel.currentIndexChanged.connect(self._parallel_changed)
        runner.parallel = self.parallel.currentData()
        row.addWidget(self.parallel)
        card.body.addLayout(row)
        row = QHBoxLayout()
        for label, icon, action, title, text in (
                ("Annuler", "cancelled", self._cancel, "Annuler la sélection",
                 "Arrête ou retire de l'attente les conversions sélectionnées."),
                ("Recommencer", "retry", self._retry, "Recommencer",
                 "Remet en attente les conversions annulées ou en erreur."),
                ("Monter", "up", lambda: self._move(-1), "Monter dans la file",
                 "La conversion sélectionnée passera plus tôt."),
                ("Descendre", "down", lambda: self._move(1), "Descendre dans la file",
                 "La conversion sélectionnée passera plus tard."),
                ("Retirer", "remove", self._remove, "Retirer de la file",
                 "Enlève les lignes sélectionnées (sauf celles en cours)."),
                ("Effacer les finies", "trash", self._clear_done, "Effacer les conversions finies",
                 "Retire les lignes terminées ou annulées. Les fichiers créés sont conservés."),
                ("Ouvrir le dossier", "folder", self._open, "Ouvrir le dossier de sortie",
                 "Affiche le dossier du fichier sélectionné dans l'explorateur.")):
            row.addWidget(button(label, icon, action, help=(title, text)))
        row.addStretch(1)
        card.body.addLayout(row)
        root.addWidget(card)

        self.table = make_table(["Source", "Fichier créé", "État", "Progression", "Vitesse", "Restant", "Détail"], 1)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.itemSelectionChanged.connect(self._show_log)
        describe(self.table, "File d'attente",
                 "Une ligne par conversion. Sélectionne une ligne pour lire son journal en dessous.")
        root.addWidget(self.table, 3)

        self.total = QProgressBar()
        self.total.setRange(0, 1000)
        root.addWidget(self.total)
        self.summary = muted("La file est vide.")
        root.addWidget(self.summary)

        card = Card("Journal de la conversion sélectionnée")
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        describe(self.log, "Journal", "Commande exécutée et messages de FFmpeg. Utile pour comprendre une erreur.")
        card.body.addWidget(self.log)
        root.addWidget(card, 2)

        runner.reset.connect(self.rebuild)
        runner.changed.connect(self.update_job)
        runner.idle.connect(self._update_total)
        manager.changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self):
        selected = set(map(id, self._selected()))
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self._rows: list[Job] = list(self.runner.jobs)
        for row, job in enumerate(self._rows):
            self.table.insertRow(row)
            for column in range(7):
                self.table.setItem(row, column, QTableWidgetItem())
            bar = QProgressBar()
            bar.setRange(0, 1000)
            bar.setMinimumWidth(140)
            self.table.setCellWidget(row, 3, bar)
            self._fill(row, job)
        model = self.table.selectionModel()
        for row, job in enumerate(self._rows):
            if id(job) in selected:
                model.select(self.table.model().index(row, 0), model.SelectionFlag.Select | model.SelectionFlag.Rows)
        self.table.blockSignals(False)
        self._update_total()
        self._show_log()

    def _fill(self, row: int, job: Job):
        running = job.status == RUNNING
        eta = job.eta if running else None
        values = {0: job.title, 1: Path(job.output).name, 2: job.status,
                  4: f"{job.speed:.2g}× · {job.fps:.0f} i/s" if running and job.speed else "",
                  5: human_time(eta) if eta is not None else "", 6: job.message}
        for column, value in values.items():
            item = self.table.item(row, column)
            item.setText(value)
            item.setToolTip(job.output if column == 1 else value)
        icon, role = STATES[job.status]
        color = manager.colors[role]
        self.table.item(row, 2).setForeground(QColor(color))
        self.table.item(row, 2).setIcon(QIcon(icons.pixmap(icon, color, 18)))
        bar = self.table.cellWidget(row, 3)
        bar.setValue(round(job.progress * 10))
        bar.setFormat(f"{job.progress:.1f} %")

    def update_job(self, job: Job):
        if job in self._rows:
            self._fill(self._rows.index(job), job)
            self._show_log()
        self._update_total()

    def _update_total(self):
        jobs = self.runner.jobs
        counts = {s: sum(j.status == s for j in jobs) for s in (WAITING, RUNNING, DONE, FAILED)}
        relevant = [j for j in jobs if j.status != CANCELLED]
        weight = sum(max(j.duration, 1) for j in relevant)
        done = sum(max(j.duration, 1) * (100 if j.status in (DONE, FAILED) else j.progress) for j in relevant)
        self.total.setValue(round(done / weight * 10) if weight else 0)
        self.total.setVisible(bool(jobs))
        self.summary.setText(f"{counts[WAITING]} en attente · {counts[RUNNING]} en cours · "
                             f"{counts[DONE]} terminé(s) · {counts[FAILED]} en erreur" if jobs
                             else "La file est vide. Ajoute des fichiers depuis la page Convertir.")
        self.start.setEnabled(counts[WAITING] > 0 and not self.runner.active)
        self.stop.setEnabled(self.runner.busy)

    def _selected(self) -> list[Job]:
        rows = sorted({i.row() for i in self.table.selectedIndexes()})
        return [self._rows[r] for r in rows if r < len(getattr(self, "_rows", []))]

    def _show_log(self):
        jobs = self._selected() or [j for j in self.runner.jobs if j.status == RUNNING]
        text = "\n".join(jobs[0].log) if jobs else ""
        if text != self.log.toPlainText():     # évite de perdre le défilement à chaque progression
            self.log.setPlainText(text)

    def _cancel(self):
        for job in self._selected():
            if job.status in (WAITING, RUNNING):
                self.runner.cancel(job)

    def _retry(self):
        for job in self._selected():
            self.runner.retry(job)

    def _move(self, delta: int):
        selected = self._selected()
        if len(selected) == 1:
            self.runner.move(selected[0], delta)
            self.table.selectRow(self._rows.index(selected[0]))

    def _remove(self):
        self.runner.remove(self._selected())

    def _clear_done(self):
        self.runner.remove([j for j in self.runner.jobs if j.status in (DONE, CANCELLED)])

    def _open(self):
        jobs = self._selected() or self.runner.jobs
        if jobs:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(jobs[0].output).parent)))

    def _parallel_changed(self):
        self.runner.parallel = self.config["parallel"] = self.parallel.currentData()
        if self.runner.busy:
            self.runner._pump()
