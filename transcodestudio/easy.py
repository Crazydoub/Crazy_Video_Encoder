"""Mode Facile : quelques questions en langage courant, traduites en réglages."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QRadioButton, QSpinBox, QVBoxLayout, QWidget

from .command import VIDEO_ENCODERS, Settings
from .helpbar import describe
from .widgets import Card, muted

USAGES = (
    ("balanced", "Alléger la vidéo (conseillé)",
     "Fichier nettement plus petit, image quasiment identique, son d'origine conservé. Format MKV."),
    ("compatible", "Lire partout",
     "Télé, téléphone, box, navigateur : format MP4 le plus répandu. Fichier un peu plus gros."),
    ("small", "Gagner un maximum de place",
     "Les fichiers les plus petits (AV1). Plus long à convertir, et les appareils anciens ne le lisent pas."),
    ("size", "Tenir dans une taille précise",
     "Tu indiques la taille voulue, la qualité s'adapte. Deux passes avec le processeur : précis, mais plus long."),
    ("remux", "Changer seulement de format",
     "Passe en MP4 sans rien recalculer : quelques secondes, aucune perte, taille presque inchangée."),
    ("audio", "Garder uniquement le son", "Crée un fichier MP3 par piste cochée. L'image est retirée."),
)
QUALITIES = (
    (-4, "Très haute", "Différence invisible même sur grand écran. Fichier plus gros."),
    (0, "Haute (conseillée)", "Le bon compromis pour regarder des films."),
    (5, "Correcte", "Fichier plus léger, petits défauts visibles sur grand écran."),
)
HEIGHTS = (
    (0, "Comme l'original", "Aucun détail perdu."),
    (1080, "1080p (Full HD)", "Réduit une vidéo 4K. Sans effet si elle est déjà plus petite."),
    (720, "720p (HD)", "Très léger, suffisant sur téléphone ou tablette."),
)


class Question(Card):
    """Une question et ses réponses, chacune expliquée."""

    changed = Signal()

    def __init__(self, title: str, answers):
        super().__init__(title)
        self.group = QButtonGroup(self)
        self.buttons: dict = {}
        for value, label, text in answers:
            radio = QRadioButton(label)
            describe(radio, label, text)
            self.group.addButton(radio)
            self.buttons[value] = radio
            self.body.addWidget(radio)
            explanation = muted(text)
            explanation.setContentsMargins(24, 0, 0, 4)
            self.body.addWidget(explanation)
            radio.toggled.connect(lambda on: on and self.changed.emit())

    def value(self):
        return next(v for v, b in self.buttons.items() if b.isChecked())

    def select(self, value) -> None:
        self.buttons[value].setChecked(True)


class EasyPanel(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("plain")
        self.available: set[str] = {"libx264", "libx265", "mpeg4"}
        self.hdr = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.usage = Question("Que veux-tu faire ?", USAGES)
        self.size_card = Card("Taille voulue")
        self.target = QSpinBox()
        self.target.setRange(5, 500000)
        self.target.setSingleStep(100)
        self.target.setValue(1500)
        self.target.setSuffix(" Mo")
        text = "Taille du fichier final. Repères : 700 Mo pour un épisode, 2 000 à 4 000 Mo pour un film en 1080p."
        describe(self.target, "Taille voulue", text)
        self.size_card.body.addWidget(self.target)
        self.size_card.body.addWidget(muted(text))
        self.quality = Question("Quelle qualité d'image ?", QUALITIES)
        self.height_question = Question("Quelle taille d'image ?", HEIGHTS)
        self.gpu_card = Card("Vitesse")
        self.gpu = QCheckBox("Utiliser la carte graphique")
        text = "Conversion beaucoup plus rapide. À qualité égale, le fichier est un peu plus gros."
        describe(self.gpu, "Utiliser la carte graphique", text)
        self.gpu_card.body.addWidget(self.gpu)
        self.gpu_card.body.addWidget(muted(text))
        self.hdr_note = muted("Vidéo HDR : les couleurs sont converties pour un écran classique.")
        for widget in (self.usage, self.size_card, self.quality, self.height_question, self.gpu_card,
                       self.hdr_note):
            layout.addWidget(widget)
        self.usage.select("balanced")
        self.quality.select(0)
        self.height_question.select(0)
        for question in (self.usage, self.quality, self.height_question):
            question.changed.connect(self._changed)
        self.gpu.toggled.connect(self._changed)
        self.target.valueChanged.connect(self._changed)
        self._sync()

    def _changed(self, *_):
        self._sync()
        self.changed.emit()

    def set_available(self, encoders: set[str]) -> None:
        self.available = encoders
        self._sync()

    def set_hdr(self, hdr: bool) -> None:
        self.hdr = hdr
        self._sync()

    def _gpu_encoder(self, family: str) -> str | None:
        return next((e for e, v in VIDEO_ENCODERS.items() if v.family == family and e in self.available
                     and e.endswith(("_nvenc", "_qsv", "_amf"))), None)

    def _family(self) -> str:
        usage = self.usage.value()
        if usage == "compatible":
            return "h264"
        return "av1" if usage == "small" and "libsvtav1" in self.available else "hevc"

    def _sync(self) -> None:
        usage = self.usage.value()
        encodes = usage not in ("remux", "audio")
        self.size_card.setVisible(usage == "size")
        self.quality.setVisible(encodes and usage != "size")
        self.height_question.setVisible(encodes)
        self.gpu_card.setVisible(encodes and self._gpu_encoder(self._family()) is not None)
        self.hdr_note.setVisible(self.hdr and usage == "compatible")

    def state(self) -> dict:
        return {"usage": self.usage.value(), "quality": self.quality.value(), "height": self.height_question.value(),
                "gpu": self.gpu.isChecked(), "target": self.target.value()}

    def restore(self, state: dict) -> None:
        for question, name in ((self.usage, "usage"), (self.quality, "quality"), (self.height_question, "height")):
            if state.get(name) in question.buttons:
                question.select(state[name])
        self.gpu.setChecked(bool(state.get("gpu", False)))
        self.target.setValue(int(state.get("target", 1500)))

    def settings(self) -> Settings:
        usage = self.usage.value()
        if usage == "remux":
            return Settings(container="mp4", video_encoder="copy", audio_encoder="copy")
        if usage == "audio":
            return Settings(container="mp3", audio_encoder="libmp3lame", audio_bitrate=256)
        family = self._family()
        processor = {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1"}[family]
        encoder = (self.gpu.isChecked() and self._gpu_encoder(family)) or processor
        quality = VIDEO_ENCODERS[encoder].default_quality + self.quality.value()
        s = Settings(video_encoder=encoder, quality=quality, height=self.height_question.value(),
                     audio_encoder="copy")
        if usage == "compatible":
            s.container, s.audio_encoder, s.tonemap = "mp4", "aac", self.hdr
        elif usage == "small":
            s.audio_encoder, s.audio_bitrate = "libopus", 128
            s.ten_bit = family != "h264"
        elif usage == "size":
            s.rate_mode, s.target_mb = "size", self.target.value()
            s.audio_encoder, s.audio_bitrate = "aac", 160
            if encoder.endswith("_nvenc"):
                s.multipass = "fullres"
        return s
