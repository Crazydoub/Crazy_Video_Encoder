"""Panneau des réglages de sortie (profils, format, vidéo, audio, filtres)."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QScrollArea, QSlider, QSpinBox, QToolButton,
                               QVBoxLayout, QWidget)

from .command import (AUDIO_ENCODERS, BUILTIN_PROFILES, CONTAINERS, LOSSLESS_AUDIO, VIDEO_ENCODERS, Settings,
                      audio_fits, encoder_fits)
from .helpbar import describe
from .widgets import Card, Combo, button, muted

PROFILE_DIR = Path.home() / ".transcodestudio_profiles"


class Section(QWidget):
    """Bloc repliable pour les options moins courantes."""

    def __init__(self, title: str, help: str):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = QToolButton()
        self.toggle.setText(title)
        self.toggle.setCheckable(True)
        self.toggle.setObjectName("section")
        self.toggle.setArrowType(Qt.RightArrow)
        self.toggle.setCursor(Qt.PointingHandCursor)
        self.toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        describe(self.toggle, title, help)
        self.card = Card()
        self.form = make_form()
        self.card.body.addLayout(self.form)
        self.card.hide()
        self.toggle.toggled.connect(self._toggled)
        layout.addWidget(self.toggle)
        layout.addWidget(self.card)

    def _toggled(self, on: bool):
        self.card.setVisible(on)
        self.toggle.setArrowType(Qt.DownArrow if on else Qt.RightArrow)


def make_form() -> QFormLayout:
    form = QFormLayout()
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    # Avec un grand texte, le champ passe sous son libellé au lieu d'être écrasé.
    form.setRowWrapPolicy(QFormLayout.WrapLongRows)
    form.setVerticalSpacing(8)
    return form


def add_row(form: QFormLayout, label: str, widget, help) -> None:
    """Ligne de formulaire avec aide partagée par le libellé et le champ."""
    describe(widget, label, help)
    name = QLabel(label)
    name.setBuddy(widget)
    describe(name, label, help)
    form.addRow(name, widget)


def add_check(form: QFormLayout, box: QCheckBox, help: str) -> None:
    describe(box, box.text(), help)
    form.addRow(box)


FORMAT_HELP = {
    "mkv": "Accepte tous les codecs, plusieurs pistes audio et tous les sous-titres. Le choix le plus sûr.",
    "mp4": "Lu par les téléviseurs, téléphones et navigateurs. Les sous-titres image (PGS) n'y entrent pas.",
    "mov": "Format d'Apple, adapté au montage vidéo (ProRes).",
    "m4v": "Variante du MP4 utilisée par l'écosystème Apple.",
    "webm": "Format libre pour le web : vidéo VP9 ou AV1, son Opus.",
    "avi": "Pour les anciens lecteurs de salon. Peu efficace, sans sous-titres.",
    "ts": "Flux de diffusion (télévision, caméscopes).",
    "flv": "Ancien format de diffusion en direct. Une seule piste audio.",
    "gif": "Animation sans son, très lourde : à réserver aux extraits courts.",
    "mp3": "Audio seul, lu partout. Un fichier par piste cochée.",
    "m4a": "Audio seul AAC, bonne qualité pour une petite taille.",
    "opus": "Audio seul, le plus efficace à bas débit. Un fichier par piste.",
    "ogg": "Audio seul libre (Vorbis). Un fichier par piste.",
    "flac": "Audio seul sans aucune perte, fichiers plus gros. Un fichier par piste.",
    "wav": "Audio non compressé, pour le montage. Très volumineux.",
    "ac3": "Dolby Digital pour amplificateurs home cinéma, 5.1 maximum.",
    "mka": "Audio seul réunissant plusieurs pistes dans un même fichier.",
}


class SettingsPanel(QScrollArea):
    changed = Signal()
    in_tab = False

    def sizeHint(self):
        hint = super().sizeHint()
        # En onglet, sa hauteur ne doit pas repousser la préécoute hors de l'écran (défilement interne).
        return QSize(hint.width(), 0) if self.in_tab else hint

    def __init__(self):
        super().__init__()
        self.available: set[str] = {"libx264", "libx265", "mpeg4"}
        self._loading = True
        self._quality_for = ""
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)
        self.setWidget(body)

        # Préréglages
        card = Card("Préréglage")
        row = QHBoxLayout()
        self.profile = Combo()
        describe(self.profile, "Préréglage",
                 "Applique d'un coup un ensemble de réglages adaptés à un usage. Les tiens (avec ★) "
                 "apparaissent à la fin de la liste.")
        row.addWidget(self.profile, 1)
        row.addWidget(button("Enregistrer", "save", self.save_profile, help=(
            "Enregistrer mon préréglage",
            "Conserve les réglages actuels sous un nom pour les réutiliser sur d'autres fichiers.")))
        card.body.addLayout(row)
        layout.addWidget(card)

        # Format
        card = Card("Format du fichier")
        self.container = Combo([(c.label, key) for key, c in CONTAINERS.items()])
        describe(self.container, "Format du fichier",
                 lambda: "Le type de fichier créé. " + FORMAT_HELP[self.container.currentData()])
        card.body.addWidget(self.container)
        layout.addWidget(card)

        # Image
        self.video_card = Card("Image")
        form = make_form()
        self.video_encoder = Combo()
        add_row(form, "Codec vidéo", self.video_encoder,
                "La méthode de compression de l'image. H.265 et AV1 donnent les fichiers les plus petits ; "
                "H.264 est le plus compatible. NVENC, Quick Sync et AMF utilisent la carte graphique : bien "
                "plus rapide, pour un fichier un peu plus gros.")
        self.rate_mode = Combo([("Qualité constante", "quality"), ("Débit cible", "bitrate")])
        add_row(form, "Régler par", self.rate_mode,
                "Qualité constante : image régulière, taille variable. Débit cible : taille prévisible, "
                "qualité variable selon la complexité des scènes.")
        quality_row = QHBoxLayout()
        quality_row.setContentsMargins(0, 0, 0, 0)
        self.quality = QSlider(Qt.Horizontal)
        self.quality_value = QLabel()
        self.quality_value.setMinimumWidth(28)
        quality_row.addWidget(self.quality, 1)
        quality_row.addWidget(self.quality_value)
        self.quality_box = QWidget()
        self.quality_box.setObjectName("plain")
        self.quality_box.setLayout(quality_row)
        help = ("Valeur de qualité (CRF ou CQ). Plus elle est basse, meilleure est l'image et plus le fichier "
                "est gros. Environ 6 points de moins doublent la taille.")
        describe(self.quality, "Qualité de l'image", help)
        self.quality_label = describe(QLabel("Qualité"), "Qualité de l'image", help)
        form.addRow(self.quality_label, self.quality_box)
        self.video_bitrate = QSpinBox()
        self.video_bitrate.setRange(100, 500000)
        self.video_bitrate.setSingleStep(500)
        self.video_bitrate.setSuffix(" kb/s")
        help = "Quantité de données par seconde de vidéo. Repères : 5 000 kb/s en 1080p, 2 500 en 720p."
        describe(self.video_bitrate, "Débit vidéo", help)
        self.bitrate_label = describe(QLabel("Débit"), "Débit vidéo", help)
        form.addRow(self.bitrate_label, self.video_bitrate)
        self.speed = Combo([("Rapide", "fast"), ("Équilibrée", "balanced"), ("Lente, meilleure", "slow")])
        add_row(form, "Vitesse", self.speed,
                "Temps passé à optimiser. Plus lent produit un fichier plus petit à qualité égale.")
        self.height_combo = Combo([("Comme l'original", 0), ("2160p (4K)", 2160), ("1440p", 1440),
                                   ("1080p", 1080), ("720p", 720), ("576p", 576), ("480p", 480), ("360p", 360)])
        add_row(form, "Résolution", self.height_combo,
                "Hauteur maximale de l'image. Les proportions sont gardées et l'image n'est jamais agrandie.")
        self.fps = Combo([("Comme l'original", ""), ("23,976", "24000/1001"), ("24", "24"), ("25", "25"),
                          ("29,97", "30000/1001"), ("30", "30"), ("50", "50"), ("60", "60"), ("15", "15"),
                          ("10", "10")])
        add_row(form, "Images par seconde", self.fps,
                "Fluidité de la vidéo. Garde la valeur d'origine sauf besoin précis.")
        self.ten_bit = QCheckBox("Couleur 10 bits")
        add_check(form, self.ten_bit,
                  "H.265, AV1 et VP9 : réduit les bandes visibles dans les dégradés et conserve le HDR.")
        self.video_card.body.addLayout(form)
        self.quality_hint = muted()
        self.video_card.body.addWidget(self.quality_hint)
        layout.addWidget(self.video_card)

        # Son
        self.audio_card = Card("Son des pistes cochées")
        form = make_form()
        self.audio_encoder = Combo()
        add_row(form, "Codec audio", self.audio_encoder,
                "Copier garde le son d'origine à l'identique. AAC est lu partout, Opus est le plus efficace, "
                "FLAC ne perd rien.")
        self.audio_bitrate = Combo([(f"{n} kb/s", n) for n in (64, 96, 128, 160, 192, 256, 320, 448, 640)])
        add_row(form, "Débit audio", self.audio_bitrate,
                "Qualité du son par piste. 192 kb/s convient en stéréo, 448 en 5.1.")
        self.audio_channels = Combo([("Comme l'original", 0), ("Stéréo", 2), ("5.1", 6), ("Mono", 1)])
        add_row(form, "Canaux", self.audio_channels,
                "Réduit un son surround en stéréo pour un casque ou des enceintes simples. N'ajoute jamais "
                "de canaux.")
        self.audio_card.body.addLayout(form)
        layout.addWidget(self.audio_card)

        # Retouches
        self.filters = Section("Retouches de l'image",
                               "Corrections appliquées à la vidéo : HDR, entrelacement, recadrage, bruit, netteté.")
        self.tonemap = QCheckBox("Convertir le HDR en SDR")
        self.deinterlace = QCheckBox("Désentrelacer")
        self.grayscale = QCheckBox("Noir et blanc")
        add_check(self.filters.form, self.tonemap,
                  "Pour regarder une vidéo HDR sur un écran classique sans couleurs délavées.")
        add_check(self.filters.form, self.deinterlace,
                  "Supprime les lignes en peigne des anciennes vidéos (TV, DVD, caméscope).")
        add_check(self.filters.form, self.grayscale, "Retire toute la couleur.")
        self.crop = QLineEdit()
        self.crop.setPlaceholderText("largeur:hauteur:x:y")
        self.rotate = Combo([("Aucune", 0), ("90° horaire", 90), ("180°", 180), ("90° anti-horaire", 270)])
        self.denoise = Combo([("Aucun", ""), ("Léger", "1.0:1.0:3:3"), ("Moyen", "2.0:1.5:6:6"),
                              ("Fort", "3.0:2.0:8:8")])
        self.sharpen = Combo([("Aucune", ""), ("Légère", "5:5:0.5:5:5:0.0"), ("Forte", "7:7:1.0:7:7:0.0")])
        add_row(self.filters.form, "Recadrage", self.crop,
                "Découpe les bords. Exemple : 1920:800:0:140 retire les bandes noires d'un film en 1080p.")
        add_row(self.filters.form, "Rotation", self.rotate, "Redresse une vidéo filmée de travers.")
        add_row(self.filters.form, "Débruitage", self.denoise,
                "Atténue le grain et le bruit. Trop fort, il efface les détails.")
        add_row(self.filters.form, "Netteté", self.sharpen,
                "Accentue les contours. Trop forte, elle crée des halos.")
        layout.addWidget(self.filters)

        # Expert
        self.advanced = Section("Options expertes",
                                "Métadonnées, chapitres, décodage matériel et arguments FFmpeg libres.")
        self.keep_metadata = QCheckBox("Garder les métadonnées")
        self.keep_chapters = QCheckBox("Garder les chapitres")
        self.hw_decode = QCheckBox("Décodage par la carte graphique")
        add_check(self.advanced.form, self.keep_metadata, "Titre, date et informations de la source.")
        add_check(self.advanced.form, self.keep_chapters, "Repères de navigation d'un film.")
        add_check(self.advanced.form, self.hw_decode,
                  "Avec un codec graphique, la carte lit aussi la source : encodage plus rapide.")
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("Exemple : -g 120")
        add_row(self.advanced.form, "Arguments FFmpeg", self.extra,
                "Ajoutés tels quels à la commande. Ils peuvent contredire les réglages ci-dessus.")
        layout.addWidget(self.advanced)
        layout.addStretch(1)

        for combo in (self.rate_mode, self.speed, self.height_combo, self.fps, self.audio_bitrate,
                      self.audio_channels, self.rotate, self.denoise, self.sharpen, self.video_encoder,
                      self.audio_encoder):
            combo.currentIndexChanged.connect(self._emit)
        self.container.currentIndexChanged.connect(self._container_changed)
        self.quality.valueChanged.connect(self._emit)
        self.video_bitrate.valueChanged.connect(self._emit)
        for box in (self.ten_bit, self.tonemap, self.deinterlace, self.grayscale, self.keep_metadata,
                    self.keep_chapters, self.hw_decode):
            box.toggled.connect(self._emit)
        for edit in (self.crop, self.extra):
            edit.textChanged.connect(self._emit)
        self.profile.activated.connect(self.apply_selected_profile)

        self.refresh_profiles()
        self.apply(Settings())

    # ── Listes dépendantes ──────────────────────────────────────────────────
    def _fill_encoders(self, wanted_video: str, wanted_audio: str) -> None:
        key = self.container.currentData()
        for combo, wanted, items in (
            (self.video_encoder, wanted_video,
             [(v.label, e) for e, v in VIDEO_ENCODERS.items()
              if (e == "copy" or e in self.available) and encoder_fits(e, key)] if key != "gif" else []),
            (self.audio_encoder, wanted_audio,
             [(label, e) for e, (label, _) in AUDIO_ENCODERS.items() if audio_fits(e, key)]),
        ):
            combo.blockSignals(True)
            combo.clear()
            for label, data in items:
                combo.addItem(label, data)
            if combo.findData(wanted) >= 0:
                combo.select(wanted)
            elif wanted in VIDEO_ENCODERS:
                # Repli sur un autre encodeur de la même famille (profil venu d'une autre machine).
                family = VIDEO_ENCODERS[wanted].family
                same = next((d for _, d in items if VIDEO_ENCODERS[d].family == family), None)
                combo.select(same) if same else combo.setCurrentIndex(0)
            else:
                combo.select(CONTAINERS[key].default_audio)
            combo.blockSignals(False)

    def set_available(self, encoders: set[str]) -> None:
        wanted = self.settings()
        self.available = encoders
        self.apply(wanted)

    def _container_changed(self) -> None:
        self._loading = True
        self._fill_encoders(self.video_encoder.currentData() or "libx265",
                            self.audio_encoder.currentData() or "aac")
        self._loading = False
        self._emit()

    def _emit(self, *_):
        if self._loading:
            return
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        """Adapte la visibilité des champs au format et à l'encodeur choisis."""
        key = self.container.currentData()
        cont = CONTAINERS[key]
        encoder = self.video_encoder.currentData() or "copy"
        info = VIDEO_ENCODERS[encoder]
        self.video_card.setVisible(bool(cont.video))
        self.filters.setVisible(bool(cont.video))
        self.audio_card.setVisible(bool(cont.audio))
        gif = key == "gif"
        copy = encoder == "copy" and not gif
        if encoder != self._quality_for:
            self.quality.blockSignals(True)
            self.quality.setRange(*info.quality_range)
            self.quality.setValue(info.default_quality)
            self.quality.blockSignals(False)
            self._quality_for = encoder
        self.quality_value.setText(str(self.quality.value()))
        bitrate = self.rate_mode.currentData() == "bitrate"
        prores = encoder == "prores_ks"
        for widget in (self.video_encoder, self.rate_mode, self.speed):
            widget.setEnabled(not copy and not gif)
        self.rate_mode.setEnabled(not copy and not gif and not prores)
        for widget in (self.height_combo, self.fps):
            widget.setEnabled(not copy)
        self.video_encoder.setEnabled(not gif)
        self.ten_bit.setEnabled(info.family in ("hevc", "av1", "vp9"))
        for widget in (self.quality_label, self.quality_box):
            widget.setVisible(not bitrate and not copy and not gif)
        for widget in (self.bitrate_label, self.video_bitrate):
            widget.setVisible(bitrate and not copy and not gif and not prores)
        if copy:
            hint = "La vidéo est recopiée telle quelle : instantané et sans perte."
        elif gif:
            hint = "GIF : palette optimisée, 12 images/s par défaut. Réduis la résolution pour limiter la taille."
        elif prores:
            hint = "Profil ProRes : 0 Proxy · 1 LT · 2 Standard · 3 HQ."
        elif bitrate:
            hint = "Débit cible : la taille finale est prévisible."
        else:
            hint = f"Plus la valeur est basse, meilleure est l'image. Conseillé : {info.default_quality}."
        self.quality_hint.setText(hint)
        codec = self.audio_encoder.currentData()
        self.audio_bitrate.setEnabled(codec not in LOSSLESS_AUDIO)
        self.audio_channels.setEnabled(True)

    # ── Lecture / écriture ──────────────────────────────────────────────────
    def settings(self) -> Settings:
        key = self.container.currentData()
        return Settings(
            container=key,
            video_encoder=self.video_encoder.currentData() or "copy",
            rate_mode=self.rate_mode.currentData(), quality=self.quality.value(),
            video_bitrate=self.video_bitrate.value(), speed=self.speed.currentData(),
            audio_encoder=self.audio_encoder.currentData() or "copy",
            audio_bitrate=self.audio_bitrate.currentData(), audio_channels=self.audio_channels.currentData(),
            height=self.height_combo.currentData(), fps=self.fps.currentData(),
            ten_bit=self.ten_bit.isChecked() and self.ten_bit.isEnabled(), tonemap=self.tonemap.isChecked(),
            deinterlace=self.deinterlace.isChecked(), crop=self.crop.text().strip(),
            rotate=self.rotate.currentData(), grayscale=self.grayscale.isChecked(),
            denoise=self.denoise.currentData(), sharpen=self.sharpen.currentData(),
            keep_metadata=self.keep_metadata.isChecked(), keep_chapters=self.keep_chapters.isChecked(),
            hw_decode=self.hw_decode.isChecked(), extra=self.extra.text().strip())

    def apply(self, s: Settings) -> None:
        self._loading = True
        self.container.select(s.container)
        self._fill_encoders(s.video_encoder, s.audio_encoder)
        self.rate_mode.select(s.rate_mode)
        encoder = self.video_encoder.currentData() or "copy"
        self.quality.setRange(*VIDEO_ENCODERS[encoder].quality_range)
        self.quality.setValue(s.quality if encoder == s.video_encoder else VIDEO_ENCODERS[encoder].default_quality)
        self._quality_for = encoder
        self.video_bitrate.setValue(s.video_bitrate)
        self.speed.select(s.speed)
        self.height_combo.select(s.height)
        self.fps.select(s.fps)
        self.audio_bitrate.select(s.audio_bitrate)
        self.audio_channels.select(s.audio_channels)
        self.rotate.select(s.rotate)
        self.denoise.select(s.denoise)
        self.sharpen.select(s.sharpen)
        for box, value in ((self.ten_bit, s.ten_bit), (self.tonemap, s.tonemap), (self.deinterlace, s.deinterlace),
                           (self.grayscale, s.grayscale), (self.keep_metadata, s.keep_metadata),
                           (self.keep_chapters, s.keep_chapters), (self.hw_decode, s.hw_decode)):
            box.setChecked(value)
        self.crop.setText(s.crop)
        self.extra.setText(s.extra)
        self._loading = False
        self._emit()

    # ── Profils ─────────────────────────────────────────────────────────────
    def refresh_profiles(self, select: str = "") -> None:
        self.profile.clear()
        self.profile.addItem("Personnalisé", None)
        for name, data in BUILTIN_PROFILES.items():
            self.profile.addItem(name, data)
        for file in sorted(PROFILE_DIR.glob("*.json")):
            try:
                stored = json.loads(file.read_text(encoding="utf-8"))
                if stored.get("version") == 4:
                    self.profile.addItem("★ " + stored["name"], stored["settings"])
            except (OSError, ValueError, KeyError):
                continue
        if select:
            self.profile.setCurrentIndex(max(0, self.profile.findText("★ " + select)))

    def apply_selected_profile(self) -> None:
        data = self.profile.currentData()
        if data:
            self.apply(Settings.from_dict(data))

    def save_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "Enregistrer le profil", "Nom du profil :")
        name = name.strip()
        if not ok or not name:
            return
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
        try:
            PROFILE_DIR.mkdir(exist_ok=True)
            (PROFILE_DIR / f"{safe}.json").write_text(
                json.dumps({"version": 4, "name": name, "settings": self.settings().to_dict()},
                           indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(self, "Profil", str(error))
            return
        self.refresh_profiles(name)
