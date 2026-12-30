import subprocess, time
from PySide6.QtCore import QThread, Signal
from .engine import build_command, duration_seconds, probe, inspect_output

class EncodeWorker(QThread):
    progress = Signal(int, str)
    log = Signal(str)
    finished_job = Signal(bool, str)
    def __init__(self, job, ffmpeg="", ffprobe=""):
        super().__init__()
        self.job, self.ffmpeg, self.ffprobe = job, ffmpeg, ffprobe
        self.proc = None
        self._cancel = False
    def cancel(self):
        self._cancel = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(timeout=3)
            except Exception: self.proc.kill()
    def _remove_partial_output(self):
        try:
            from pathlib import Path
            p = Path(self.job.get("output", ""))
            if p.is_file():
                p.unlink()
        except Exception as e:
            self.log.emit(f"Impossible de supprimer le fichier partiel : {e}")

    def run(self):
        try:
            meta = probe(self.job["input"], self.ffprobe)
            total = duration_seconds(meta)
            cmd = build_command(self.job, self.ffmpeg)
            self.log.emit("Commande : " + subprocess.list2cmdline(cmd))
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, encoding="utf-8", errors="replace", bufsize=1, universal_newlines=True)
            # Drain stderr in a helper thread to avoid pipe deadlock.
            import threading, queue
            q = queue.Queue()
            def read_err():
                for line in self.proc.stderr: q.put(line.rstrip())
                q.put(None)
            t = threading.Thread(target=read_err, daemon=True); t.start()
            out_time = 0.0
            while True:
                line = self.proc.stdout.readline()
                while not q.empty():
                    item = q.get_nowait()
                    if item is not None: self.log.emit(item)
                if not line:
                    if self.proc.poll() is not None: break
                    time.sleep(.05); continue
                line = line.strip()
                if line.startswith("out_time_ms="):
                    try: out_time = int(line.split("=",1)[1]) / 1_000_000
                    except ValueError: pass
                    pct = min(99, int(out_time / total * 100)) if total else 0
                    self.progress.emit(pct, f"{out_time:.1f}s / {total:.1f}s" if total else f"{out_time:.1f}s")
                elif line == "progress=end":
                    self.progress.emit(100, "Terminé")
            rc = self.proc.wait()
            t.join(timeout=1.0)
            while not q.empty():
                item = q.get_nowait()
                if item is not None: self.log.emit(item)
            if self._cancel:
                self._remove_partial_output()
                self.finished_job.emit(False, "Annulé — fichier partiel supprimé")
            elif rc == 0:
                try:
                    report = inspect_output(self.job["output"], self.ffprobe)
                    size = report["size"]
                    if size >= 1_000_000_000: pretty = f"{size/1_000_000_000:.2f} Go"
                    elif size >= 1_000_000: pretty = f"{size/1_000_000:.1f} Mo"
                    else: pretty = f"{size/1_000:.0f} Ko"
                    codecs = ", ".join(sorted({x.get("codec_name", "?") for x in report["streams"]}))
                    self.finished_job.emit(True, f"Conversion terminée — {pretty}, {report['duration']:.2f} s — codecs : {codecs}")
                except Exception as verify_error:
                    self._remove_partial_output()
                    self.finished_job.emit(False, f"Encodage terminé mais vérification finale échouée : {verify_error} — sortie supprimée")
            else:
                self._remove_partial_output()
                self.finished_job.emit(False, f"FFmpeg a quitté avec le code {rc} — fichier partiel supprimé")
        except Exception as e:
            self.finished_job.emit(False, str(e))
