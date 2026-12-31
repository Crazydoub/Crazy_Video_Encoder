"""File d'attente : exécution asynchrone des commandes FFmpeg."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

from .engine import human_size, probe

WAITING, RUNNING, DONE, FAILED, CANCELLED = "En attente", "Encodage", "Terminé", "Erreur", "Annulé"


@dataclass(eq=False)
class Job:
    title: str
    output: str                 # fichier final
    command: list[str]          # commande complète écrivant dans `partial`
    duration: float
    cleanup: list[str] = field(default_factory=list)   # fichiers temporaires à supprimer
    status: str = WAITING
    progress: float = 0.0
    speed: float = 0.0
    fps: float = 0.0
    message: str = ""
    log: list[str] = field(default_factory=list)
    immediate: bool = False
    analysis: list[str] = field(default_factory=list)   # première passe (taille visée), sinon vide
    phase: int = 0

    @property
    def partial(self) -> str:
        return partial_path(self.output)

    @property
    def eta(self) -> float | None:
        if self.speed <= 0 or not self.duration:
            return None
        return self.duration * (1 - self.progress / 100) / self.speed


def partial_path(output: str) -> str:
    """Nom de travail : la sortie finale n'apparaît qu'une fois l'encodage vérifié."""
    p = Path(output)
    return str(p.with_name(f"{p.stem}.partial{p.suffix}"))


def unique_output(folder: Path, stem: str, ext: str, taken: set[str]) -> str:
    dest = folder / f"{stem}.{ext}"
    n = 1
    while dest.exists() or Path(partial_path(str(dest))).exists() or os.path.normcase(str(dest)) in taken:
        dest = folder / f"{stem}_{n}.{ext}"
        n += 1
    return str(dest)


class QueueRunner(QObject):
    changed = Signal(object)     # un travail a changé
    reset = Signal()             # la liste a changé
    idle = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs: list[Job] = []
        self.parallel = 1
        self.active = False      # la file complète est en cours
        self._procs: dict[Job, QProcess] = {}
        self._buffers: dict[Job, str] = {}

    def reserved_outputs(self) -> set[str]:
        return {os.path.normcase(j.output) for j in self.jobs if j.status in (WAITING, RUNNING)}

    def add(self, job: Job) -> None:
        self.jobs.append(job)
        self.reset.emit()

    def run_now(self, job: Job) -> None:
        """Encodage d'un fichier unique, sans lancer le reste de la file."""
        job.immediate = True
        self.add(job)
        self._pump()

    def start(self) -> None:
        self.active = True
        self._pump()

    def stop(self) -> None:
        self.active = False
        for job in self.jobs:
            job.immediate = False
        for job in list(self._procs):
            self.cancel(job)

    @property
    def busy(self) -> bool:
        return bool(self._procs)

    def _pump(self) -> None:
        while len(self._procs) < self.parallel:
            job = next((j for j in self.jobs if j.status == WAITING and (j.immediate or self.active)), None)
            if job is None:
                break
            self._launch(job)
        if not self._procs:
            self.active = False
            self.idle.emit()

    def _launch(self, job: Job, second_pass: bool = False) -> None:
        proc = QProcess(self)
        job.phase = 1 if second_pass else 0
        command = job.analysis if job.analysis and not second_pass else job.command
        job.status, job.speed, job.message = RUNNING, 0.0, ""
        job.progress = 50.0 if second_pass else 0.0
        if not second_pass:
            job.log = []
        job.log.append("$ " + subprocess.list2cmdline(command))
        try:
            Path(job.output).parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            job.status, job.message = FAILED, f"Dossier de sortie inaccessible : {error}"
            self.changed.emit(job)
            return
        self._procs[job] = proc
        self._buffers[job] = ""
        proc.readyReadStandardOutput.connect(lambda j=job: self._read_progress(j))
        proc.readyReadStandardError.connect(lambda j=job: self._read_log(j))
        proc.finished.connect(lambda code, status, j=job: self._finished(j, code, status))
        proc.errorOccurred.connect(lambda error, j=job: self._failed_to_start(j, error))
        proc.start(command[0], command[1:])
        self.changed.emit(job)

    def _read_progress(self, job: Job) -> None:
        proc = self._procs.get(job)
        if not proc:
            return
        data = self._buffers[job] + bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
        *lines, self._buffers[job] = data.split("\n")
        updated = False
        for line in lines:
            key, _, value = line.strip().partition("=")
            try:
                # « out_time_ms » est historiquement exprimé en microsecondes.
                if key in ("out_time_us", "out_time_ms") and job.duration:
                    share = max(0.0, min(99.9, int(value) / 1e6 / job.duration * 100))
                    job.progress = job.phase * 50 + share / 2 if job.analysis else share
                    updated = True
                elif key == "speed":
                    job.speed = float(value.rstrip("x"))
                elif key == "fps":
                    job.fps = float(value)
            except ValueError:
                pass
        if updated:
            self.changed.emit(job)

    def _read_log(self, job: Job) -> None:
        proc = self._procs.get(job)
        if not proc:
            return
        text = bytes(proc.readAllStandardError()).decode("utf-8", "replace")
        job.log += [line for line in text.splitlines() if line.strip()]
        del job.log[1:-400]

    def cancel(self, job: Job) -> None:
        if job.status == WAITING:
            job.status, job.immediate = CANCELLED, False
            self.changed.emit(job)
            return
        proc = self._procs.get(job)
        if proc:
            job.status = CANCELLED
            proc.kill()

    def _failed_to_start(self, job: Job, error) -> None:
        if error == QProcess.ProcessError.FailedToStart:
            job.log.append("Impossible de lancer FFmpeg.")
            self._finished(job, -1, QProcess.ExitStatus.CrashExit)

    def _finished(self, job: Job, code: int, status) -> None:
        if job not in self._procs:
            return
        self._read_log(job)
        proc = self._procs.pop(job)
        self._buffers.pop(job, None)
        proc.deleteLater()
        job.immediate = False
        partial = Path(job.partial)
        if job.status == CANCELLED:
            job.message = "Annulé"
        elif code != 0 or status != QProcess.ExitStatus.NormalExit:
            job.status = FAILED
            job.message = job.log[-1] if len(job.log) > 1 else f"FFmpeg a échoué (code {code})"
        elif job.analysis and job.phase == 0:
            self._launch(job, second_pass=True)
            return
        else:
            try:
                self._verify(job, partial)
            except Exception as error:    # toute anomalie doit marquer le travail, pas planter l'UI
                job.status, job.message = FAILED, f"Vérification échouée : {error}"
        if job.status != DONE:
            partial.unlink(missing_ok=True)
        else:
            self._discard_temporaries(job)
        self.changed.emit(job)
        self._pump()

    def _verify(self, job: Job, partial: Path) -> None:
        if not partial.is_file() or partial.stat().st_size == 0:
            raise RuntimeError("fichier de sortie absent ou vide")
        probe(str(partial))
        final = Path(job.output)
        if final.exists():   # apparu entre-temps : ne jamais écraser
            final = Path(unique_output(final.parent, final.stem, final.suffix[1:], set()))
            job.output = str(final)
        partial.rename(final)
        job.status, job.progress = DONE, 100.0
        job.message = human_size(final.stat().st_size)

    @staticmethod
    def _discard_temporaries(job: Job) -> None:
        for temp in job.cleanup:
            Path(temp).unlink(missing_ok=True)

    def remove(self, jobs: list[Job]) -> None:
        for job in jobs:
            if job.status != RUNNING:
                self._discard_temporaries(job)
        self.jobs = [j for j in self.jobs if j not in jobs or j.status == RUNNING]
        self.reset.emit()

    def move(self, job: Job, delta: int) -> None:
        i = self.jobs.index(job)
        k = max(0, min(len(self.jobs) - 1, i + delta))
        self.jobs.insert(k, self.jobs.pop(i))
        self.reset.emit()

    def retry(self, job: Job) -> None:
        if job.status in (FAILED, CANCELLED):
            job.status, job.progress, job.message = WAITING, 0.0, ""
            self.changed.emit(job)

    def shutdown(self) -> None:
        self.active = False
        for job, proc in list(self._procs.items()):
            job.status = CANCELLED
            proc.blockSignals(True)
            proc.kill()
            proc.waitForFinished(3000)
            Path(job.partial).unlink(missing_ok=True)
        for job in self.jobs:
            self._discard_temporaries(job)
        self._procs.clear()
