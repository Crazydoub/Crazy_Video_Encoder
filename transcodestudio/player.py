"""Préécoute d'une piste audio : FFmpeg décode à la volée, Qt joue le PCM.

Aucun fichier temporaire, démarrage immédiat, navigation dans toute la durée et
prise en charge de tous les codecs que FFmpeg sait lire (DTS, TrueHD, etc.).
"""
from __future__ import annotations

import queue
import subprocess
import threading

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QVBoxLayout

from . import icons
from .helpbar import describe
from .icons import set_icon
from .theme import manager
from .engine import NO_WINDOW, MediaFile, find_binary, human_time
from .widgets import Card, SeekSlider, button, muted, run_async

RATE, CHANNELS = 48000, 2
BYTES_PER_SECOND = RATE * CHANNELS * 2


class PcmStream:
    """Processus FFmpeg + fil de lecture ; la file bornée freine le décodage."""

    def __init__(self, path: str, index: int, start: float):
        self.proc = subprocess.Popen(
            [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{start:.3f}", "-i", path,
             "-map", f"0:{index}", "-vn", "-ac", str(CHANNELS), "-ar", str(RATE), "-f", "s16le", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self.chunks: queue.Queue = queue.Queue(maxsize=64)
        self.pending = b""
        self.eof = False
        self.closed = False
        threading.Thread(target=self._read, daemon=True).start()

    def _put(self, item) -> None:
        while not self.closed:
            try:
                self.chunks.put(item, timeout=0.1)
                return
            except queue.Full:
                continue

    def _read(self) -> None:
        try:
            while not self.closed:
                data = self.proc.stdout.read(8192)
                if not data:
                    break
                self._put(data)
        except (OSError, ValueError):
            pass
        self._put(None)

    def take(self, size: int) -> bytes:
        while len(self.pending) < size and not self.eof:
            try:
                chunk = self.chunks.get_nowait()
            except queue.Empty:
                break
            if chunk is None:
                self.eof = True
            else:
                self.pending += chunk
        size = min(size, len(self.pending)) // 4 * 4      # trames entières
        data, self.pending = self.pending[:size], self.pending[size:]
        return data

    @property
    def finished(self) -> bool:
        return self.eof and len(self.pending) < 4

    def close(self) -> None:
        self.closed = True
        self.proc.kill()
        self.proc.wait()


class Player(Card):
    """Lecteur avec vignette, curseur et volume."""
    position_changed = Signal(float)

    def __init__(self, title: str = "Préécoute"):
        super().__init__(title)
        self.media: MediaFile | None = None
        self.track: int | None = None
        self.stream: PcmStream | None = None
        self.sink: QAudioSink | None = None
        self.device = None
        self.base = 0.0           # position de départ du flux courant (s)
        self.written = 0
        self.position = 0.0
        self.playing = False
        self._frame_busy = False
        self._frame_wanted: float | None = None

        row = QHBoxLayout()
        row.setSpacing(14)
        self.frame = QLabel("Aperçu")
        self.frame.setObjectName("monitor")
        self.frame.setAlignment(Qt.AlignCenter)
        self.frame.setFixedSize(144, 81)
        describe(self.frame, "Image au curseur",
                 "Image de la vidéo à l'instant indiqué par le curseur : pratique pour repérer une scène "
                 "avant d'écouter ou de découper.")
        row.addWidget(self.frame, 0, Qt.AlignTop)

        controls = QVBoxLayout()
        self.caption = muted("Choisis une piste audio puis lance l'écoute.")
        controls.addWidget(self.caption)
        self.slider = SeekSlider()
        self.slider.setEnabled(False)
        self.slider.setSingleStep(50)      # flèches : 5 s
        self.slider.setPageStep(600)       # page préc./suiv. : 1 min
        describe(self.slider, "Curseur de position",
                 "Clique ou glisse pour te déplacer dans toute la piste. Au clavier : flèches pour avancer de "
                 "5 secondes, Page préc. et Page suiv. pour 1 minute.")
        self.slider.seek.connect(lambda v: self.seek(v / 10))
        self.slider.valueChanged.connect(self._preview_time)
        controls.addWidget(self.slider)
        bar = QHBoxLayout()
        self.back = button("−10 s", "back", lambda: self.seek(self.position - 10),
                           help=("Reculer de 10 secondes", "Revient 10 secondes en arrière.", "Alt + ←"))
        self.button = button("Écouter", "play", self.toggle, "primary",
                             help=("Écouter ou mettre en pause",
                                   "Lit la piste audio choisie à partir du curseur, sans rien convertir. "
                                   "Sert à vérifier la langue et le mixage avant de l'inclure.", "Ctrl + P"))
        self.forward = button("+10 s", "forward", lambda: self.seek(self.position + 10),
                              help=("Avancer de 10 secondes", "Avance de 10 secondes.", "Alt + →"))
        for widget in (self.back, self.button, self.forward):
            bar.addWidget(widget)
        bar.addStretch(1)
        self.clock = QLabel("00:00 / 00:00")
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(90)
        describe(self.volume, "Volume d'écoute",
                 "Règle uniquement le volume de la préécoute. Le son du fichier converti n'est pas modifié.")
        self.volume.valueChanged.connect(lambda v: self.sink and self.sink.setVolume(v / 100))
        speaker = QLabel()
        speaker.setPixmap(icons.pixmap("volume", manager.colors["muted"], 18))
        manager.changed.connect(lambda: speaker.setPixmap(icons.pixmap("volume", manager.colors["muted"], 18)))
        timing = QHBoxLayout()
        timing.addWidget(self.clock)
        timing.addStretch(1)
        timing.addWidget(speaker)
        timing.addWidget(self.volume)
        controls.addLayout(timing)
        controls.addStretch(1)
        row.addLayout(controls, 1)
        self.body.addLayout(row)
        self.body.addLayout(bar)

        self.timer = QTimer(self)
        self.timer.setInterval(25)
        self.timer.timeout.connect(self._feed)
        self._enable(False)

    def _enable(self, on: bool) -> None:
        for widget in (self.slider, self.back, self.button, self.forward):
            widget.setEnabled(on)

    def _show_state(self) -> None:
        self.button.setText("Pause" if self.playing else "Écouter")
        set_icon(self.button, "pause" if self.playing else "play")

    def load(self, media: MediaFile | None, track: int | None = None, autoplay: bool = False) -> None:
        same = media is not None and self.media is not None and media.path == self.media.path
        position = self.position if same else (media.duration * 0.1 if media else 0.0)
        self.stop()
        self.media = media
        if media is None:
            self.track = None
            self.frame.setPixmap(QPixmap())
            self.frame.setText("Aperçu")
            self.caption.setText("Choisis une piste audio puis lance l'écoute.")
            self.slider.setValue(0)
            self.clock.setText("00:00 / 00:00")
            self._enable(False)
            return
        if track is None:
            track = media.audio[0].index if media.audio else None
        self.track = track
        self.position = min(position, max(0.0, media.duration - 1))
        stream = media.stream(track) if track is not None else None
        if stream:
            name = ", ".join(x for x in (stream.language.upper(), stream.codec.upper(),
                                          stream.layout or f"{stream.channels} canaux", stream.title) if x)
            self.caption.setText(f"Piste {stream.index} : {name}")
        else:
            self.caption.setText("Ce fichier n'a pas de piste audio.")
        self.slider.blockSignals(True)
        self.slider.setRange(0, int(media.duration * 10))
        self.slider.setValue(int(self.position * 10))
        self.slider.blockSignals(False)
        self._enable(True)
        self.button.setEnabled(track is not None)
        self._show_time(self.position)
        self._request_frame(self.position)
        if autoplay and track is not None:
            self.play()

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def play(self) -> None:
        if not self.media or self.track is None or not find_binary("ffmpeg"):
            return
        if self.position >= self.media.duration - 0.2:
            self.position = 0.0
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(CHANNELS)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        output = QMediaDevices.defaultAudioOutput()
        if output.isNull():
            self.caption.setText("Aucun périphérique de sortie audio disponible.")
            return
        self._close_audio()
        self.sink = QAudioSink(output, fmt, self)
        self.sink.setBufferSize(BYTES_PER_SECOND // 5)
        self.sink.setVolume(self.volume.value() / 100)
        self.device = self.sink.start()
        self.base, self.written = self.position, 0
        self.stream = PcmStream(self.media.path, self.track, self.position)
        self.playing = True
        self._show_state()
        self.timer.start()

    def pause(self) -> None:
        self._close_audio()
        self.playing = False
        self._show_state()

    def stop(self) -> None:
        self.pause()
        self.position = 0.0

    def _close_audio(self) -> None:
        self.timer.stop()
        if self.stream:
            self.stream.close()
            self.stream = None
        if self.sink:
            self.sink.stop()
            self.sink.deleteLater()
            self.sink = None
            self.device = None

    def seek(self, seconds: float) -> None:
        if not self.media:
            return
        resume = self.playing
        self.pause()
        self.position = max(0.0, min(seconds, max(0.0, self.media.duration - 0.1)))
        self.slider.blockSignals(True)
        self.slider.setValue(int(self.position * 10))
        self.slider.blockSignals(False)
        self._show_time(self.position)
        self._request_frame(self.position)
        if resume:
            self.play()

    def _feed(self) -> None:
        if not self.sink or not self.stream:
            return
        data = self.stream.take(self.sink.bytesFree())
        if data:
            self.written += max(0, self.device.write(data))
        queued = self.sink.bufferSize() - self.sink.bytesFree()
        self.position = self.base + max(0, self.written - queued) / BYTES_PER_SECOND
        if not self.slider.dragging:
            self.slider.blockSignals(True)
            self.slider.setValue(int(self.position * 10))
            self.slider.blockSignals(False)
            self._show_time(self.position)
        self.position_changed.emit(self.position)
        if self.stream.finished and (queued <= 0 or self.sink.state() == QAudio.State.IdleState):
            self.pause()

    def _preview_time(self, value: int) -> None:
        if self.slider.dragging:
            self._show_time(value / 10)
            self._request_frame(value / 10)

    def _show_time(self, seconds: float) -> None:
        total = self.media.duration if self.media else 0
        self.clock.setText(f"{human_time(seconds)} / {human_time(total)}")

    # Vignette de l'image à la position du curseur ----------------------------------
    def _request_frame(self, seconds: float) -> None:
        if not self.media or not self.media.video or not find_binary("ffmpeg"):
            self.frame.setPixmap(QPixmap())
            self.frame.setText("Audio seul")
            return
        self._frame_wanted = seconds
        if not self._frame_busy:
            self._grab_frame()

    def _grab_frame(self) -> None:
        seconds, self._frame_wanted = self._frame_wanted, None
        path, index = self.media.path, self.media.video.index
        command = [find_binary("ffmpeg"), "-v", "error", "-nostdin", "-ss", f"{seconds:.3f}", "-i", path,
                   "-map", f"0:{index}", "-frames:v", "1", "-vf", "scale=448:-2", "-c:v", "mjpeg",
                   "-f", "image2pipe", "pipe:1"]
        self._frame_busy = True

        def work():
            return subprocess.run(command, capture_output=True, timeout=30, creationflags=NO_WINDOW).stdout

        def show(data, _error):
            self._frame_busy = False
            if self.media and self.media.path == path:
                pixmap = QPixmap()
                if data and pixmap.loadFromData(data):
                    self.frame.setPixmap(pixmap.scaled(self.frame.size(), Qt.KeepAspectRatio,
                                                       Qt.SmoothTransformation))
            if self._frame_wanted is not None and self.media and self.media.video:
                self._grab_frame()

        run_async(work, show)
