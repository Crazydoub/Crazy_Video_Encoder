import os, json, shlex, subprocess, shutil, math, re, tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, QEvent
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QFileDialog, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox,
    QCheckBox, QTabWidget, QTableWidget, QTableWidgetItem, QProgressBar, QTextEdit,
    QMessageBox, QGroupBox, QFormLayout, QSplitter, QAbstractItemView, QInputDialog, QSlider, QScrollArea, QHeaderView, QFrame)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from .engine import probe, encoders, hardware, find_binary
from .worker import EncodeWorker
from .studio import StudioTab

APP_STYLE = """
QWidget { background:#0b1119; color:#e8eef6; font-family:"Segoe UI"; font-size:10pt; }
QMainWindow { background:#0b1119; }
QWidget#appSidebar { background:#0a131d; border-right:1px solid #203448; }
QLabel#brandMark { background:#0879bd; color:white; border-radius:12px; font-size:17pt; font-weight:900; }
QLabel#sideBrand { color:#f1f6fc; font-size:15pt; font-weight:850; letter-spacing:1px; }
QLabel#sideTagline { color:#66839b; font-size:8pt; font-weight:700; letter-spacing:1.2px; }
QLabel#sideCaption { color:#60768b; font-size:8pt; font-weight:800; letter-spacing:1px; padding:4px 2px; }
QFrame#sideRule { color:#203448; }
QWidget#workspaceContent { background:#0d1722; }
QLabel#workspaceTitle { color:#f1f6fc; font-size:19pt; font-weight:800; }
QLabel#workspaceSubtitle { color:#8095a9; font-size:9pt; }
QPushButton#navButton { text-align:left; background:transparent; color:#91a5b8; border:1px solid transparent; border-radius:8px; padding:12px 10px; min-height:28px; font-weight:650; }
QPushButton#navButton:hover { background:#132638; color:#e7f2fc; }
QPushButton#navButton:checked { background:#153b57; color:#f4f9ff; border:1px solid #245675; }
QLabel { color:#dce6f1; }
QLabel#brandTitle { color:#f0f6ff; font-size:25pt; font-weight:800; letter-spacing:1.4px; }
QLabel#brandSubtitle, QLabel#mutedText, QLabel#eyebrow { color:#8295aa; font-size:9pt; }
QLabel#pageTitle { color:#f4f7fb; font-size:19pt; font-weight:750; }
QLabel#sectionTitle { color:#dce8f5; font-size:11pt; font-weight:700; }
QLabel#engineStatus { color:#8ed0ff; font-weight:700; }
QWidget#statusPanel { background:#121f2d; border:1px solid #263d52; border-radius:12px; }
QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTextEdit,QTableWidget {
 background:#101c29; color:#edf4fb; border:1px solid #26394c; border-radius:8px;
 padding:8px 10px; selection-background-color:#176eaa; min-height:24px;
}
QLineEdit:hover,QComboBox:hover,QSpinBox:hover,QDoubleSpinBox:hover { border-color:#3c6382; }
QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus,QTextEdit:focus,QTableWidget:focus { border:1px solid #55b4f2; }
QPushButton { background:#182838; color:#eaf3fb; border:1px solid #2b4359; border-radius:8px; padding:9px 15px; min-height:25px; font-weight:650; }
QPushButton:hover { background:#223b51; border-color:#4c83a9; }
QPushButton:pressed { background:#102131; }
QPushButton:disabled { color:#627488; background:#111b26; border-color:#1d2b39; }
QPushButton#primaryButton { background:#0879bd; border:1px solid #279cde; color:white; padding:11px 19px; font-weight:750; }
QPushButton#primaryButton:hover { background:#1092d8; }
QTabWidget::pane { border:1px solid #23384b; border-radius:11px; background:#0e1924; top:-1px; }
QTabBar::tab { background:#111e2b; color:#91a5b9; padding:12px 19px; margin-right:5px; border:1px solid #1d3041; border-bottom:0; border-top-left-radius:8px; border-top-right-radius:8px; font-weight:650; }
QTabBar::tab:selected { background:#173c58; color:#f4f9ff; border-color:#2d6388; }
QTabBar::tab:hover:!selected { background:#1a2c3c; color:#dceaf7; }
QTabBar#settingsTabs::tab { padding:10px 15px; }
QHeaderView::section { background:#172a3b; color:#a9c8e0; padding:11px 10px; border:0; font-size:9pt; font-weight:750; }
QTableWidget { gridline-color:transparent; alternate-background-color:#132231; }
QTableWidget::item { padding:7px; border-bottom:1px solid #1c3040; }
QTableWidget::item:selected { background:#174c70; color:white; }
QProgressBar { border:1px solid #2a4358; border-radius:7px; text-align:center; background:#101e2b; min-height:19px; color:#eaf4fb; }
QProgressBar::chunk { background:#1595d2; border-radius:6px; }
QGroupBox { background:#101c28; border:1px solid #263c50; border-radius:11px; margin-top:17px; padding:19px 14px 14px; font-weight:700; color:#e1edf8; }
QGroupBox::title { subcontrol-origin:margin; left:14px; padding:0 7px; color:#8dcfff; }
QScrollArea { border:0; background:transparent; }
QSlider::groove:horizontal { height:6px; background:#26394b; border-radius:3px; }
QSlider::handle:horizontal { background:#55b9f4; border:2px solid #0e1b28; width:15px; margin:-6px 0; border-radius:8px; }
QLabel#estimateLabel { color:#9bd8ff; font-weight:700; }
QLabel#helpBar { background:#122638; color:#bcdcf2; border:1px solid #264a65; border-left:4px solid #1697d6; border-radius:9px; padding:10px 13px; }
QToolTip { background:#172838; color:#f3f7fb; border:1px solid #47708f; padding:8px; }
"""

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Transcode Studio")
        self.resize(1520, 980)
        self.setMinimumSize(900, 620)
        self.setStyleSheet(APP_STYLE)
        self.files=[]; self.jobs=[]; self.worker=None
        self.settings_path = Path.home()/".transcodestudio.json"
        self.settings={"ffmpeg":"","ffprobe":""}
        if self.settings_path.exists():
            try: self.settings.update(json.loads(self.settings_path.read_text()))
            except Exception: pass
        self._build()
        self.audio_player = QMediaPlayer(self)
        self.audio_output = QAudioOutput(self)
        self.audio_player.setAudioOutput(self.audio_output)
        self.audio_player.positionChanged.connect(self._audio_position_changed)
        self.audio_player.durationChanged.connect(self._audio_duration_changed)
        self.audio_player.playbackStateChanged.connect(self._audio_state_changed)
        self.audio_player.errorOccurred.connect(self._audio_error)
        self._audio_temp = None
        self._audio_slider_dragging = False
        self.audio_timer = QTimer(self); self.audio_timer.setInterval(250); self.audio_timer.timeout.connect(self._audio_position_tick)
        self.refresh_engine()


    def _build(self):
        central = QWidget()
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # Navigation latérale persistante : les pages restent les mêmes objets,
        # ce qui préserve les signaux et les traitements existants.
        sidebar = QWidget()
        sidebar.setObjectName("appSidebar")
        sidebar.setFixedWidth(224)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 24, 18, 20)
        side.setSpacing(9)

        mark = QLabel("TS")
        mark.setObjectName("brandMark")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(44, 44)
        side.addWidget(mark, 0, Qt.AlignLeft)
        brand = QLabel("TRANSCODE\nSTUDIO")
        brand.setObjectName("sideBrand")
        side.addWidget(brand)
        tagline = QLabel("ATELIER MULTIMÉDIA")
        tagline.setObjectName("sideTagline")
        side.addWidget(tagline)
        side.addSpacing(25)

        nav_caption = QLabel("ESPACE DE TRAVAIL")
        nav_caption.setObjectName("sideCaption")
        side.addWidget(nav_caption)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("workspacePages")
        self.tabs.tabBar().hide()
        self.tabs.setDocumentMode(True)

        pages = [
            ("Conversion", "⌁", self._convert_tab),
            ("Studio vidéo", "▣", None),
            ("File d’attente", "≡", self._queue_tab),
            ("Profils", "◇", self._profiles_tab),
            ("Moteur", "⚙", self._settings_tab),
            ("À propos", "ⓘ", self._about_tab),
        ]
        self.nav_buttons = []
        for index, (label, glyph, builder) in enumerate(pages):
            button = QPushButton(f"  {glyph}     {label}")
            button.setObjectName("navButton")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda checked=False, i=index: self._navigate(i))
            side.addWidget(button)
            self.nav_buttons.append(button)
            if builder is not None:
                self.tabs.addTab(builder(), label)
            else:
                self.studio_tab = StudioTab(self.ffmpeg, self.ffprobe)
                self.tabs.addTab(self.studio_tab, label)

        side.addStretch(1)
        side_rule = QFrame()
        side_rule.setFrameShape(QFrame.HLine)
        side_rule.setObjectName("sideRule")
        side.addWidget(side_rule)
        engine_caption = QLabel("MOTEURS MULTIMÉDIAS")
        engine_caption.setObjectName("sideCaption")
        side.addWidget(engine_caption)
        self.engine_status = QLabel("Détection FFmpeg…")
        self.engine_status.setObjectName("engineStatus")
        self.engine_status.setWordWrap(True)
        side.addWidget(self.engine_status)

        shell.addWidget(sidebar)

        content = QWidget()
        content.setObjectName("workspaceContent")
        main = QVBoxLayout(content)
        main.setContentsMargins(25, 20, 25, 18)
        main.setSpacing(15)

        topbar = QHBoxLayout()
        breadcrumb = QVBoxLayout()
        breadcrumb.setSpacing(3)
        self.workspace_title = QLabel("Conversion")
        self.workspace_title.setObjectName("workspaceTitle")
        self.workspace_subtitle = QLabel("Préparer et paramétrer les encodages")
        self.workspace_subtitle.setObjectName("workspaceSubtitle")
        breadcrumb.addWidget(self.workspace_title)
        breadcrumb.addWidget(self.workspace_subtitle)
        topbar.addLayout(breadcrumb)
        topbar.addStretch(1)
        self.quick_add_btn = QPushButton("＋  Ajouter des médias")
        self.quick_add_btn.setObjectName("primaryButton")
        self.quick_add_btn.clicked.connect(self.add_files)
        topbar.addWidget(self.quick_add_btn)
        main.addLayout(topbar)

        main.addWidget(self.tabs, 1)
        self.help_bar = QLabel("CONSEIL  ·  Sélectionne un réglage pour comprendre son rôle et ses conséquences.")
        self.help_bar.setObjectName("helpBar")
        self.help_bar.setWordWrap(True)
        main.addWidget(self.help_bar)
        shell.addWidget(content, 1)

        self._navigate(0)

    def _navigate(self, index):
        self.tabs.setCurrentIndex(index)
        for i, button in enumerate(self.nav_buttons):
            button.setChecked(i == index)
        titles = [
            ("Conversion", "Préparer et paramétrer les encodages"),
            ("Studio vidéo", "Lecture, montage, découpe et analyse"),
            ("File d’attente", "Suivre et piloter les tâches d’encodage"),
            ("Profils", "Enregistrer et réutiliser tes configurations"),
            ("Moteur", "Configurer FFmpeg, FFprobe et les accélérations"),
            ("À propos", "Informations sur Transcode Studio"),
        ]
        self.workspace_title.setText(titles[index][0])
        self.workspace_subtitle.setText(titles[index][1])
        self.quick_add_btn.setVisible(index == 0)
    def _convert_tab(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(4, 12, 4, 8)
        root.setSpacing(12)

        intro = QHBoxLayout()
        heading = QVBoxLayout()
        h = QLabel("Préparer une conversion")
        h.setObjectName("pageTitle")
        desc = QLabel("Ajoute tes médias, règle les paramètres, puis place les tâches dans la file.")
        desc.setObjectName("mutedText")
        heading.addWidget(h)
        heading.addWidget(desc)
        intro.addLayout(heading)
        intro.addStretch(1)
        self.add_btn = QPushButton("＋  Ajouter des fichiers")
        self.add_btn.setObjectName("primaryButton")
        self.add_btn.clicked.connect(self.add_files)
        intro.addWidget(self.add_btn)
        root.addLayout(intro)

        toolbar = QHBoxLayout()
        self.remove_btn = QPushButton("Retirer la sélection")
        self.remove_btn.clicked.connect(self.remove_files)
        self.clear_btn = QPushButton("Vider la liste")
        self.clear_btn.clicked.connect(self.clear_files)
        self.analyze_btn = QPushButton("Analyser le média")
        self.analyze_btn.clicked.connect(self.analyze_selected)
        toolbar.addWidget(self.remove_btn)
        toolbar.addWidget(self.clear_btn)
        toolbar.addWidget(self.analyze_btn)
        toolbar.addStretch(1)
        self.file_count = QLabel("0 fichier")
        self.file_count.setObjectName("mutedText")
        toolbar.addWidget(self.file_count)
        root.addLayout(toolbar)

        self.file_table = QTableWidget(0, 5)
        self.file_table.setObjectName("mediaTable")
        self.file_table.setHorizontalHeaderLabels(["FICHIER", "DURÉE", "RÉSOLUTION", "VIDÉO", "AUDIO"])
        self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.file_table.setAlternatingRowColors(True)
        self.file_table.setShowGrid(False)
        self.file_table.verticalHeader().setVisible(False)
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 5):
            self.file_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.file_table.setMinimumHeight(145)
        self.file_table.setMaximumHeight(235)
        root.addWidget(self.file_table)

        self.settings_tabs = QTabWidget()
        self.settings_tabs.setObjectName("settingsTabs")
        self.settings_tabs.setDocumentMode(True)
        root.addWidget(self.settings_tabs, 1)

        def make_page():
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            body = QWidget()
            layout = QVBoxLayout(body)
            layout.setContentsMargins(16, 16, 16, 16)
            layout.setSpacing(14)
            scroll.setWidget(body)
            return scroll, layout

        # Destination et format
        scroll, layout = make_page()
        output_box = QGroupBox("Destination")
        output_form = QFormLayout(output_box)
        output_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.output = QLineEdit(str(Path.home() / "Videos" / "converted"))
        outrow = QHBoxLayout()
        outrow.setContentsMargins(0, 0, 0, 0)
        outrow.addWidget(self.output, 1)
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(self.pick_output)
        outrow.addWidget(browse)
        output_form.addRow("Dossier de sortie", outrow)
        self.container = QComboBox()
        self.container.addItems(["mp4", "mkv", "mov", "webm", "avi", "m4v"])
        output_form.addRow("Conteneur", self.container)
        layout.addWidget(output_box)

        codec_box = QGroupBox("Encodage")
        codec_form = QFormLayout(codec_box)
        codec_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.vcodec = QComboBox()
        self.vcodec.addItems(["auto", "libx264", "libx265", "libsvtav1", "mpeg4", "copy", "h264_nvenc", "hevc_nvenc", "av1_nvenc", "h264_qsv", "hevc_qsv", "av1_qsv", "h264_amf", "hevc_amf", "av1_amf"])
        codec_form.addRow("Codec vidéo", self.vcodec)
        self.acodec = QComboBox()
        self.acodec.addItems(["aac", "libopus", "libmp3lame", "flac", "ac3", "copy", "pcm_s16le"])
        codec_form.addRow("Codec audio", self.acodec)
        self.preset = QComboBox()
        self.preset.addItems(["", "ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow", "p1", "p2", "p3", "p4", "p5", "p6", "p7"])
        codec_form.addRow("Preset", self.preset)
        layout.addWidget(codec_box)
        layout.addStretch(1)
        self.settings_tabs.addTab(scroll, "Sortie et codecs")

        # Réglages vidéo
        scroll, layout = make_page()
        quality_box = QGroupBox("Qualité et débit")
        qform = QFormLayout(quality_box)
        qform.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.qmode = QComboBox()
        self.qmode.addItems(["-crf", "-cq", "-global_quality"])
        qform.addRow("Mode de qualité", self.qmode)
        self.quality = QSpinBox()
        self.quality.setRange(0, 63)
        self.quality.setValue(23)
        qform.addRow("Valeur", self.quality)
        self.bitrate = QLineEdit()
        self.bitrate.setPlaceholderText("Ex. 5000k — facultatif")
        qform.addRow("Débit vidéo cible", self.bitrate)
        layout.addWidget(quality_box)

        geometry_box = QGroupBox("Dimensions et cadence")
        gform = QFormLayout(geometry_box)
        gform.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        dims = QHBoxLayout()
        self.width = QSpinBox()
        self.width.setRange(0, 16384)
        self.width.setSpecialValueText("Source")
        self.height = QSpinBox()
        self.height.setRange(0, 16384)
        self.height.setSpecialValueText("Source")
        dims.addWidget(QLabel("Largeur"))
        dims.addWidget(self.width)
        dims.addSpacing(12)
        dims.addWidget(QLabel("Hauteur"))
        dims.addWidget(self.height)
        gform.addRow("Résolution", dims)
        self.fps = QLineEdit()
        self.fps.setPlaceholderText("Source")
        gform.addRow("Images par seconde", self.fps)
        self.pix = QComboBox()
        self.pix.addItems(["", "yuv420p", "yuv422p", "yuv444p", "yuv420p10le", "yuv422p10le", "yuv444p10le"])
        gform.addRow("Format de pixels", self.pix)
        layout.addWidget(geometry_box)

        filter_box = QGroupBox("Filtres vidéo")
        ff = QFormLayout(filter_box)
        ff.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.crop = QLineEdit()
        self.crop.setPlaceholderText("w:h:x:y — vide = désactivé")
        ff.addRow("Recadrage", self.crop)
        self.rotate = QComboBox()
        self.rotate.addItems(["Aucune", "90", "180", "270"])
        ff.addRow("Rotation", self.rotate)
        self.deinterlace = QCheckBox("Activer YADIF")
        ff.addRow("Désentrelacement", self.deinterlace)
        self.grayscale = QCheckBox("Convertir en niveaux de gris")
        ff.addRow("Couleur", self.grayscale)
        self.denoise = QComboBox()
        self.denoise.addItems(["Aucun", "1.0:1.0:3:3", "2.0:1.5:6:6", "3.0:2.0:8:8"])
        ff.addRow("Réduction du bruit", self.denoise)
        self.sharpen = QComboBox()
        self.sharpen.addItems(["Aucun", "5:5:0.5:5:5:0.0", "7:7:1.0:7:7:0.0"])
        ff.addRow("Netteté", self.sharpen)
        layout.addWidget(filter_box)
        color_box = QGroupBox("HDR et colorimétrie")
        cf = QFormLayout(color_box)
        self.hdr_mode = QComboBox()
        self.hdr_mode.addItem("Conserver la source", "preserve")
        self.hdr_mode.addItem("HDR10 vers SDR Rec.709 (tone mapping)", "tonemap_sdr")
        self.hdr_mode.addItem("Étiqueter SDR Rec.709", "tag_sdr")
        self.hdr_mode.addItem("Étiqueter HDR10 / BT.2020", "tag_hdr10")
        cf.addRow("Traitement couleur", self.hdr_mode)
        layout.addWidget(color_box)
        layout.addStretch(1)
        self.settings_tabs.addTab(scroll, "Image et vidéo")

        # Audio et sous-titres
        scroll, layout = make_page()
        audio_box = QGroupBox("Audio")
        af = QFormLayout(audio_box)
        self.abitrate = QLineEdit("192k")
        af.addRow("Débit audio", self.abitrate)
        self.keep_sub = QCheckBox("Conserver les sous-titres")
        self.keep_sub.setChecked(True)
        af.addRow("Sous-titres", self.keep_sub)
        self.metadata = QCheckBox("Conserver les métadonnées")
        self.metadata.setChecked(True)
        af.addRow("Métadonnées", self.metadata)
        layout.addWidget(audio_box)

        tracks_box = QGroupBox("Pistes détectées")
        tracks_layout = QVBoxLayout(tracks_box)
        self.track_table = QTableWidget(0, 5)
        self.track_table.setHorizontalHeaderLabels(["INCLURE", "TYPE", "FLUX", "LANGUE", "CODEC"])
        self.track_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.track_table.setAlternatingRowColors(True)
        self.track_table.setShowGrid(False)
        self.track_table.verticalHeader().setVisible(False)
        self.track_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.track_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.track_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.track_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.track_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.track_table.setMinimumHeight(105)
        self.track_table.setMaximumHeight(180)
        tracks_layout.addWidget(self.track_table)

        listen = QHBoxLayout()
        self.preview_btn = QPushButton("▶  Écouter la piste")
        self.preview_btn.clicked.connect(self.preview_audio)
        self.pause_preview_btn = QPushButton("Pause")
        self.pause_preview_btn.clicked.connect(self.toggle_audio_pause)
        self.stop_preview_btn = QPushButton("Arrêter")
        self.stop_preview_btn.clicked.connect(self.stop_preview)
        listen.addWidget(self.preview_btn)
        listen.addWidget(self.pause_preview_btn)
        listen.addWidget(self.stop_preview_btn)
        listen.addStretch(1)
        tracks_layout.addLayout(listen)
        seek = QHBoxLayout()
        self.audio_time = QLabel("00:00 / 00:00")
        self.audio_slider = QSlider(Qt.Horizontal)
        self.audio_slider.setRange(0, 0)
        self.audio_slider.setEnabled(False)
        self.audio_slider.sliderPressed.connect(self._audio_slider_pressed)
        self.audio_slider.sliderReleased.connect(self._audio_slider_released)
        self.audio_slider.valueChanged.connect(self._audio_slider_changed)
        seek.addWidget(self.audio_time)
        seek.addWidget(self.audio_slider, 1)
        tracks_layout.addLayout(seek)
        self.audio_status = QLabel("Aucune piste en écoute")
        self.audio_status.setObjectName("mutedText")
        tracks_layout.addWidget(self.audio_status)
        self.subtitle_codec = QComboBox()
        self.subtitle_codec.addItems(["copy", "mov_text", "srt", "ass", "webvtt"])
        tracks_layout.addWidget(QLabel("Codec des sous-titres"))
        tracks_layout.addWidget(self.subtitle_codec)
        layout.addWidget(tracks_box)
        self.info = QTextEdit()
        self.info.setReadOnly(True)
        self.info.setPlaceholderText("Les informations techniques du média analysé apparaîtront ici.")
        self.info.setMaximumHeight(150)
        layout.addWidget(self.info)
        layout.addStretch(1)
        self.settings_tabs.addTab(scroll, "Audio et sous-titres")

        # Réglages avancés
        scroll, layout = make_page()
        map_box = QGroupBox("Mappage manuel des flux")
        mf = QFormLayout(map_box)
        self.vmap = QLineEdit()
        self.vmap.setPlaceholderText("0:v? — automatique")
        mf.addRow("Map vidéo", self.vmap)
        self.amap = QLineEdit()
        self.amap.setPlaceholderText("0:a? — automatique")
        mf.addRow("Map audio", self.amap)
        self.smap = QLineEdit()
        self.smap.setPlaceholderText("0:s? — automatique")
        mf.addRow("Map sous-titres", self.smap)
        layout.addWidget(map_box)
        advanced_box = QGroupBox("Arguments FFmpeg")
        advanced_layout = QVBoxLayout(advanced_box)
        self.extra = QTextEdit()
        self.extra.setPlaceholderText("Arguments supplémentaires, sans -i ni fichier de sortie. Exemple : -movflags +faststart -threads 8")
        self.extra.setMinimumHeight(100)
        self.extra.setMaximumHeight(170)
        advanced_layout.addWidget(self.extra)
        layout.addWidget(advanced_box)
        layout.addStretch(1)
        self.settings_tabs.addTab(scroll, "Options avancées")

        footer = QHBoxLayout()
        self.size_estimate = QLabel("Taille estimée : analyse un média pour calculer.")
        self.size_estimate.setObjectName("estimateLabel")
        footer.addWidget(self.size_estimate, 1)
        self.start_btn = QPushButton("Ajouter à la file  →")
        self.start_btn.setObjectName("primaryButton")
        self.start_btn.clicked.connect(self.enqueue)
        footer.addWidget(self.start_btn)
        root.addLayout(footer)

        tips = [
            (self.vcodec, "Codec vidéo : H.264 est très compatible ; H.265 et AV1 peuvent réduire la taille, avec un coût de calcul plus élevé."),
            (self.acodec, "Codec audio : AAC est très compatible ; Opus est efficace ; copy conserve le flux audio sans réencodage."),
            (self.preset, "Preset : compromis entre vitesse et efficacité. Plus lent signifie généralement un fichier plus petit à qualité comparable."),
            (self.qmode, "Mode de qualité : CRF pour x264/x265, CQ ou global_quality selon l’encodeur matériel."),
            (self.quality, "Valeur de qualité dépendante du codec. Pour x264/x265, 18 est élevé, 23 courant, 28 plus compressé."),
            (self.bitrate, "Débit vidéo cible. Un débit fixe permet une estimation théorique de la taille finale."),
            (self.abitrate, "Débit audio par piste encodée. Ignoré lorsque le codec audio est réglé sur copy."),
            (self.width, "Largeur de sortie en pixels. Source conserve la dimension originale."),
            (self.height, "Hauteur de sortie en pixels. Source conserve la dimension originale."),
            (self.fps, "Cadence de sortie. Vide = cadence source."),
            (self.pix, "Format de pixels et profondeur couleur. yuv420p maximise généralement la compatibilité."),
            (self.extra, "Arguments FFmpeg avancés. Ils peuvent remplacer ou contredire les réglages graphiques."),
            (self.container, "Conteneur : emballage du fichier. Il ne détermine pas à lui seul les codecs."),
            (self.crop, "Recadrage au format largeur:hauteur:x:y."),
            (self.rotate, "Rotation appliquée à l’image."),
            (self.deinterlace, "YADIF désentrelace une vidéo entrelacée."),
            (self.grayscale, "Supprime les informations de couleur."),
            (self.denoise, "Réduction du bruit. Une valeur excessive efface les détails."),
            (self.sharpen, "Accentuation des contours. Une valeur excessive crée des halos."),
            (self.hdr_mode, "Le tone mapping convertit les pixels HDR10 vers SDR ; les modes d’étiquetage modifient seulement les métadonnées."),
            (self.keep_sub, "Inclut les sous-titres sélectionnés."),
            (self.metadata, "Copie les métadonnées globales de la source."),
            (self.vmap, "Expression FFmpeg -map vidéo personnalisée."),
            (self.amap, "Expression FFmpeg -map audio personnalisée."),
            (self.smap, "Expression FFmpeg -map sous-titres personnalisée."),
            (self.subtitle_codec, "Codec de sortie des sous-titres.")
        ]
        for widget, tip in tips:
            widget.setToolTip(tip)
            widget.installEventFilter(self)
        return page

    def _queue_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)
        title = QLabel("File de traitement")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Surveille les conversions, leur progression et les éventuels messages FFmpeg.")
        subtitle.setObjectName("mutedText")
        layout.addWidget(title)
        layout.addWidget(subtitle)
        actions = QHBoxLayout()
        self.run_btn = QPushButton("▶  Démarrer la file")
        self.run_btn.setObjectName("primaryButton")
        self.run_btn.clicked.connect(self.start_queue)
        self.cancel_btn = QPushButton("Annuler la tâche")
        self.cancel_btn.clicked.connect(self.cancel_current)
        self.cancel_btn.setEnabled(False)
        self.clearq_btn = QPushButton("Effacer les terminées")
        self.clearq_btn.clicked.connect(self.clear_completed)
        actions.addWidget(self.run_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.clearq_btn)
        actions.addStretch(1)
        layout.addLayout(actions)
        self.queue_table = QTableWidget(0, 5)
        self.queue_table.setHorizontalHeaderLabels(["ENTRÉE", "SORTIE", "ÉTAT", "PROGRESSION", "MESSAGE"])
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.queue_table.setAlternatingRowColors(True)
        self.queue_table.setShowGrid(False)
        self.queue_table.verticalHeader().setVisible(False)
        self.queue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.queue_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.queue_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.queue_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.queue_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        layout.addWidget(self.queue_table, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)
        log_title = QLabel("Journal FFmpeg")
        log_title.setObjectName("sectionTitle")
        layout.addWidget(log_title)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(170)
        layout.addWidget(self.log)
        return page

    def _profiles_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        title = QLabel("Profils de conversion")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        desc = QLabel("Enregistre une configuration complète et réutilise-la sur tes prochains médias.")
        desc.setObjectName("mutedText")
        layout.addWidget(desc)
        row = QHBoxLayout()
        self.profile_name = QLineEdit("Mon profil")
        self.profile_name.setPlaceholderText("Nom du profil")
        row.addWidget(self.profile_name, 1)
        save = QPushButton("Enregistrer le profil")
        save.setObjectName("primaryButton")
        save.clicked.connect(self.save_profile)
        load = QPushButton("Charger le profil")
        load.clicked.connect(self.load_profile)
        row.addWidget(save)
        row.addWidget(load)
        layout.addLayout(row)
        self.profile_list = QTableWidget(0, 2)
        self.profile_list.setHorizontalHeaderLabels(["PROFIL", "EMPLACEMENT"])
        self.profile_list.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.profile_list.setAlternatingRowColors(True)
        self.profile_list.setShowGrid(False)
        self.profile_list.verticalHeader().setVisible(False)
        self.profile_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.profile_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self.profile_list, 1)
        self.refresh_profiles()
        return page

    def _settings_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)
        title = QLabel("Moteurs et paramètres")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        desc = QLabel("Configure les exécutables FFmpeg et FFprobe utilisés par l’application.")
        desc.setObjectName("mutedText")
        layout.addWidget(desc)
        box = QGroupBox("Chemins des exécutables")
        form = QFormLayout(box)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.ffmpeg_path = QLineEdit(self.settings.get("ffmpeg", ""))
        self.ffprobe_path = QLineEdit(self.settings.get("ffprobe", ""))
        for edit, kind in [(self.ffmpeg_path, "ffmpeg"), (self.ffprobe_path, "ffprobe")]:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(edit, 1)
            browse = QPushButton("Parcourir…")
            browse.clicked.connect(lambda _, e=edit, k=kind: self.pick_binary(e, k))
            row.addWidget(browse)
            form.addRow(kind.upper(), row)
        layout.addWidget(box)
        actions = QHBoxLayout()
        save = QPushButton("Enregistrer")
        save.setObjectName("primaryButton")
        save.clicked.connect(self.save_settings)
        test = QPushButton("Tester les moteurs")
        test.clicked.connect(self.refresh_engine)
        actions.addWidget(save)
        actions.addWidget(test)
        actions.addStretch(1)
        layout.addLayout(actions)
        hardware_box = QGroupBox("Détection des capacités")
        hardware_layout = QVBoxLayout(hardware_box)
        self.hw_info = QTextEdit()
        self.hw_info.setReadOnly(True)
        self.hw_info.setMinimumHeight(180)
        hardware_layout.addWidget(self.hw_info)
        layout.addWidget(hardware_box, 1)
        note = QLabel("Les encodeurs matériels disponibles dépendent du GPU, des pilotes et de la compilation FFmpeg.")
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        layout.addWidget(note)
        return page

    def _about_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        title = QLabel("Transcode Studio")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Un atelier de conversion et d’analyse multimédia piloté par FFmpeg.")
        subtitle.setObjectName("mutedText")
        layout.addWidget(subtitle)
        cards = QGridLayout()
        cards.setSpacing(12)
        for name, description in [
            ("CONVERSION", "Encodage, remuxage, codecs, qualité, débit et gestion des flux."),
            ("STUDIO VIDÉO", "Lecture, découpe, assemblage, extraction et analyse."),
            ("FILE D’ATTENTE", "Traitement séquentiel, suivi de progression et journal FFmpeg."),
            ("PROFILS", "Enregistrement et réutilisation des réglages de conversion.")
        ]:
            card = QGroupBox(name)
            box = QVBoxLayout(card)
            label = QLabel(description)
            label.setWordWrap(True)
            label.setObjectName("mutedText")
            box.addWidget(label)
            cards.addWidget(card, cards.count() // 2, cards.count() % 2)
        layout.addLayout(cards)
        layout.addStretch(1)
        note = QLabel("Les formats et encodeurs disponibles dépendent de la version de FFmpeg installée. Le mode copy remuxe les flux sans les réencoder, sous réserve de compatibilité du conteneur.")
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        layout.addWidget(note)
        return page
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Enter, QEvent.FocusIn):
            tip=obj.toolTip().strip() if hasattr(obj,"toolTip") else ""
            if tip and hasattr(self,"help_bar"):
                self.help_bar.setText(tip)
        elif event.type() in (QEvent.Leave, QEvent.FocusOut):
            if hasattr(self,"help_bar"):
                self.help_bar.setText("AIDE CONTEXTUELLE  •  Survole un réglage pour afficher ici son explication et ses conséquences.")
        return super().eventFilter(obj,event)

    def ffmpeg(self): return self.ffmpeg_path.text().strip() if hasattr(self,"ffmpeg_path") else self.settings.get("ffmpeg","")
    def ffprobe(self): return self.ffprobe_path.text().strip() if hasattr(self,"ffprobe_path") else self.settings.get("ffprobe","")

    def refresh_engine(self):
        fe=find_binary("ffmpeg",self.ffmpeg()); fp=find_binary("ffprobe",self.ffprobe())
        self.engine_status.setText(("FFmpeg ✓" if fe else "FFmpeg absent")+"  |  "+("FFprobe ✓" if fp else "FFprobe absent"))
        if hasattr(self,"hw_info"):
            self.hw_info.setPlainText("Encodeurs détectés :\n"+", ".join(encoders(self.ffmpeg()))+"\n\nAccélérations matérielles :\n"+str(hardware(self.ffmpeg()).get("hwaccels",[])))

    def pick_binary(self,edit,kind):
        p,_=QFileDialog.getOpenFileName(self,"Choisir "+kind)
        if p: edit.setText(p)
    def save_settings(self):
        self.settings={"ffmpeg":self.ffmpeg_path.text().strip(),"ffprobe":self.ffprobe_path.text().strip()}
        self.settings_path.write_text(json.dumps(self.settings,indent=2)); self.refresh_engine()
        QMessageBox.information(self,"Paramètres","Paramètres enregistrés.")
    def add_files(self):
        paths,_=QFileDialog.getOpenFileNames(self,"Ajouter des vidéos",str(Path.home()),"Vidéos (*.mp4 *.mkv *.mov *.avi *.webm *.m4v *.ts *.mts *.mpg *.mpeg *.wmv *.flv);;Tous les fichiers (*)")
        for p in paths:
            if p not in self.files: self.files.append(p); self.add_file_row(p)
        if hasattr(self, "file_count"):
            self.file_count.setText(f"{len(self.files)} fichier(s)")
    def add_file_row(self,p):
        r=self.file_table.rowCount(); self.file_table.insertRow(r)
        self.file_table.setItem(r,0,QTableWidgetItem(Path(p).name))
        for c in range(1,5): self.file_table.setItem(r,c,QTableWidgetItem("—"))
        self.file_table.item(r,0).setToolTip(p)
    def remove_files(self):
        rows=sorted({x.row() for x in self.file_table.selectedItems()},reverse=True)
        for r in rows: self.files.pop(r); self.file_table.removeRow(r)
        if hasattr(self, "file_count"):
            self.file_count.setText(f"{len(self.files)} fichier(s)")
    def clear_files(self):
        self.files=[]; self.file_table.setRowCount(0); self.info.clear()
        if hasattr(self, "file_count"):
            self.file_count.setText("0 fichier")
    def selected_path(self):
        rows=self.file_table.selectionModel().selectedRows()
        return self.files[rows[0].row()] if rows else (self.files[0] if self.files else None)
    def analyze_selected(self):
        p=self.selected_path()
        if not p: return
        try:
            d=probe(p,self.ffprobe()); fmt=d.get("format",{}); streams=d.get("streams",[])
            lines=[f"Fichier : {p}",f"Format : {fmt.get('format_long_name','?')}",f"Durée : {fmt.get('duration','?')} s",f"Taille : {fmt.get('size','?')} octets",f"Bitrate global : {fmt.get('bit_rate','?')} bit/s",""]
            self.track_table.setRowCount(0)
            for i,st in enumerate(streams):
                typ=st.get("codec_type","?")
                lines += [f"Flux {i} — {typ} / {st.get('codec_name','?')}",
                    f"  Codec : {st.get('codec_long_name','?')}",
                    f"  Résolution : {st.get('width','—')}x{st.get('height','—')}",
                    f"  FPS : {st.get('r_frame_rate','—')}",
                    f"  Langue : {st.get('tags',{}).get('language','—')}",
                    f"  Titre : {st.get('tags',{}).get('title','—')}",
                    f"  Débit : {st.get('bit_rate','inconnu')}", ""]
                if typ in ("audio","subtitle"):
                    r=self.track_table.rowCount(); self.track_table.insertRow(r)
                    from PySide6.QtWidgets import QTableWidgetItem
                    check=QTableWidgetItem(); check.setFlags(check.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                    check.setCheckState(Qt.Checked)
                    check.setData(Qt.UserRole, int(st.get("index", i)))
                    self.track_table.setItem(r,0,check)
                    self.track_table.setItem(r,1,QTableWidgetItem("Audio" if typ=="audio" else "Sous-titre"))
                    self.track_table.setItem(r,2,QTableWidgetItem(str(st.get("index", i))))
                    self.track_table.setItem(r,3,QTableWidgetItem(st.get("tags",{}).get("language","und")))
                    self.track_table.setItem(r,4,QTableWidgetItem(st.get("codec_name","?")))
            self.info.setPlainText("\n".join(lines))
            r=self.files.index(p); v=next((x for x in streams if x.get("codec_type")=="video"),{})
            a=next((x for x in streams if x.get("codec_type")=="audio"),{})
            self.file_table.setItem(r,1,QTableWidgetItem(f"{float(fmt.get('duration',0)):.1f}s"))
            self.file_table.setItem(r,2,QTableWidgetItem(f"{v.get('width','?')}x{v.get('height','?')}"))
            self.file_table.setItem(r,3,QTableWidgetItem(v.get("codec_name","—")))
            self.file_table.setItem(r,4,QTableWidgetItem(a.get("codec_name","—")))
            self._source_meta=d
            self.update_size_estimate()
        except Exception as e: QMessageBox.critical(self,"Analyse impossible",str(e))

    def selected_streams(self, kind):
        result=[]
        for r in range(self.track_table.rowCount()):
            if self.track_table.item(r,1).text().lower()==kind:
                if self.track_table.item(r,0).checkState()==Qt.Checked:
                    result.append(int(self.track_table.item(r,2).text()))
        return result

    def preview_audio(self):
        p=self.selected_path()
        rows=self.track_table.selectionModel().selectedRows()
        if not p or not rows:
            QMessageBox.information(self,"Écoute audio","Sélectionne une piste audio dans le tableau.")
            return
        row=rows[0].row()
        if self.track_table.item(row,1).text()!="Audio":
            QMessageBox.information(self,"Écoute audio","La ligne sélectionnée n'est pas une piste audio.")
            return
        stream=int(self.track_table.item(row,2).text())
        ffmpeg=find_binary("ffmpeg", self.ffmpeg())
        if not ffmpeg:
            QMessageBox.warning(self,"FFmpeg introuvable","FFmpeg n’est pas accessible. Installe-le ou indique son chemin dans « Moteur & paramètres ».")
            return
        if not os.path.isfile(p):
            QMessageBox.warning(self,"Source indisponible","Le fichier vidéo source est introuvable.")
            return
        self.stop_preview()
        fd, temp_path=tempfile.mkstemp(prefix="transcodestudio_audio_",suffix=".mp3")
        os.close(fd)
        self._audio_temp=temp_path
        self.audio_status.setText("Extraction de la piste audio…")
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            cmd=[ffmpeg,"-hide_banner","-loglevel","error","-y","-i",p,"-map",f"0:{stream}","-vn","-ac","2","-b:a","192k",temp_path]
            result=subprocess.run(cmd,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=1800)
            if result.returncode!=0 or not os.path.exists(temp_path) or os.path.getsize(temp_path)<256:
                raise RuntimeError((result.stderr or "FFmpeg n'a pas produit de piste audio lisible.")[-1800:])
            self.audio_player.setSource(QUrl.fromLocalFile(temp_path))
            self.audio_player.play()
            self.audio_timer.start()
            self.audio_status.setText(f"Lecture de la piste audio — flux {stream}")
            self.log.append(f"Préécoute audio : flux {stream} (curseur de navigation activé).")
        except Exception as e:
            self.stop_preview()
            QMessageBox.critical(self,"Préécoute impossible",str(e))
        finally:
            QApplication.restoreOverrideCursor()

    def toggle_audio_pause(self):
        if self.audio_player.playbackState()==QMediaPlayer.PlayingState:
            self.audio_player.pause()
        elif self.audio_player.source().isValid():
            self.audio_player.play()

    def stop_preview(self):
        self.audio_timer.stop()
        self.audio_player.stop()
        self.audio_player.setSource(QUrl())
        self.audio_slider.setRange(0,0); self.audio_slider.setValue(0); self.audio_slider.setEnabled(False)
        self.audio_time.setText("00:00 / 00:00")
        self.audio_status.setText("Aucune piste en écoute")
        if self._audio_temp:
            try: os.remove(self._audio_temp)
            except OSError: pass
            self._audio_temp=None

    @staticmethod
    def _format_audio_time(ms):
        seconds=max(0,int(ms)//1000)
        return f"{seconds//3600:02d}:{(seconds//60)%60:02d}:{seconds%60:02d}" if seconds>=3600 else f"{seconds//60:02d}:{seconds%60:02d}"

    def _audio_duration_changed(self, duration):
        self.audio_slider.setRange(0,max(0,int(duration)))
        self.audio_slider.setEnabled(duration>0)
        self._refresh_audio_time()

    def _audio_position_changed(self, position):
        if not self._audio_slider_dragging:
            self.audio_slider.blockSignals(True); self.audio_slider.setValue(int(position)); self.audio_slider.blockSignals(False)
        self._refresh_audio_time()

    def _audio_position_tick(self):
        self._refresh_audio_time()

    def _refresh_audio_time(self):
        self.audio_time.setText(f"{self._format_audio_time(self.audio_player.position())} / {self._format_audio_time(self.audio_player.duration())}")

    def _audio_slider_pressed(self):
        self._audio_slider_dragging=True

    def _audio_slider_released(self):
        self._audio_slider_dragging=False
        self.audio_player.setPosition(self.audio_slider.value())

    def _audio_slider_changed(self, value):
        if self._audio_slider_dragging:
            self.audio_time.setText(f"{self._format_audio_time(value)} / {self._format_audio_time(self.audio_player.duration())}")

    def _audio_state_changed(self, state):
        self.pause_preview_btn.setText("Pause" if state==QMediaPlayer.PlayingState else "Reprendre")
        if state==QMediaPlayer.StoppedState and self.audio_player.duration()>0:
            self.audio_timer.stop()

    def _audio_error(self, error, message):
        if message:
            self.audio_status.setText("Erreur de lecture audio")
            self.log.append("Erreur lecteur audio : "+message)

    def update_size_estimate(self):
        meta=getattr(self,"_source_meta",None)
        if not meta:
            self.size_estimate.setText("Taille estimée : analyse une vidéo pour calculer.")
            return
        try:
            duration=float(meta.get("format",{}).get("duration",0))
            streams=meta.get("streams",[])
            video=next((x for x in streams if x.get("codec_type")=="video"),{})
            # A fixed bitrate gives a direct mathematical estimate. CRF/CQ is inherently content-dependent.
            vbr=self.bitrate.text().strip()
            def parse_rate(s):
                if not s: return None
                m=re.fullmatch(r"\s*([\d.]+)\s*([kKmMgG]?)\s*(?:bit/s|bps)?\s*",s)
                if not m: return None
                n=float(m.group(1)); unit=m.group(2).lower()
                return n*({"":1,"k":1000,"m":1000000,"g":1000000000}[unit])
            rate=parse_rate(vbr)
            if rate is None:
                try: rate=float(video.get("bit_rate",0))
                except Exception: rate=0
                mode="approximation basée sur le débit vidéo source (CRF/CQ)"
            else: mode="calcul théorique au débit vidéo cible"
            audio_rate=0
            for idx in self.selected_streams("audio"):
                st=next((x for x in streams if int(x.get("index",-1))==idx),{})
                if self.acodec.currentText()=="copy":
                    try: audio_rate+=float(st.get("bit_rate",0))
                    except Exception: audio_rate+=192000
                else:
                    ar=parse_rate(self.abitrate.text()) or 192000
                    audio_rate+=ar
            sub_rate=0
            for idx in self.selected_streams("sous-titre"):
                st=next((x for x in streams if int(x.get("index",-1))==idx),{})
                try: sub_rate+=float(st.get("bit_rate",0))
                except Exception: sub_rate+=2000
            total=max(0,rate)+audio_rate+sub_rate
            # 1.5% for container/index overhead; subtitle bitrate is only a rough allowance.
            size=duration*total/8*1.015
            if size>=1e9: shown=f"{size/1e9:.2f} Go"
            elif size>=1e6: shown=f"{size/1e6:.1f} Mo"
            else: shown=f"{size/1e3:.0f} Ko"
            self.size_estimate.setText(f"Taille estimée : {shown} — {mode}.")
            self.size_estimate.setToolTip("Taille calculée = durée × (débit vidéo + audio sélectionné + estimation sous-titres) / 8, avec 1,5 % de marge conteneur. En CRF/CQ, la taille réelle ne peut pas être prédite précisément avant encodage.")
        except Exception as e:
            self.size_estimate.setText("Taille estimée indisponible : "+str(e))

    def pick_output(self):
        p=QFileDialog.getExistingDirectory(self,"Dossier de sortie",self.output.text())
        if p: self.output.setText(p)
    def current_settings(self):
        return {"video_codec":self.vcodec.currentText(),"audio_codec":self.acodec.currentText(),"preset":self.preset.currentText(),
          "quality_mode":self.qmode.currentText(),"quality":self.quality.value(),"bitrate":self.bitrate.text().strip(),
          "audio_bitrate":self.abitrate.text().strip(),"width":self.width.value(),"height":self.height.value(),
          "fps":self.fps.text().strip(),"pixel_format":self.pix.currentText(),"keep_subtitles":self.keep_sub.isChecked(),
          "crop":self.crop.text().strip(),"rotate":self.rotate.currentText() if self.rotate.currentText()!="Aucune" else "",
          "deinterlace":self.deinterlace.isChecked(),"grayscale":self.grayscale.isChecked(),
          "denoise":"" if self.denoise.currentText()=="Aucun" else self.denoise.currentText(),
          "sharpen":"" if self.sharpen.currentText()=="Aucun" else self.sharpen.currentText(),
          "metadata":self.metadata.isChecked(),"hdr_mode":self.hdr_mode.currentData(),"extra":self.extra.toPlainText().strip(),"video_map":self.vmap.text().strip(),
          "audio_map":self.amap.text().strip(),"subtitle_map":self.smap.text().strip(),
          "selected_audio":self.selected_streams("audio") if hasattr(self,"track_table") else None,
          "selected_subtitles":self.selected_streams("sous-titre") if hasattr(self,"track_table") else None,
          "selected_video":None,"subtitle_codec":self.subtitle_codec.currentText() if hasattr(self,"subtitle_codec") else "copy"}
    def enqueue(self):
        if not self.files: QMessageBox.warning(self,"Aucun fichier","Ajoute au moins une vidéo."); return
        outdir=Path(self.output.text()).expanduser()
        try: outdir.mkdir(parents=True,exist_ok=True)
        except Exception as e: QMessageBox.critical(self,"Sortie",str(e)); return
        settings=self.current_settings()
        analyzed_path=self.selected_path()
        for p in self.files:
            per_file=dict(settings)
            # Absolute stream indexes from one source must never be reused for another file.
            if p != analyzed_path:
                per_file["selected_audio"] = None
                per_file["selected_subtitles"] = None
                per_file["selected_video"] = None
            suffix="."+self.container.currentText()
            dest=outdir/(Path(p).stem+"_encoded"+suffix)
            n=1
            while dest.exists() or any(j["output"]==str(dest) for j in self.jobs):
                dest=outdir/(Path(p).stem+f"_encoded_{n}"+suffix); n+=1
            job={"input":p,"output":str(dest),**per_file,"status":"En attente","progress":0}
            self.jobs.append(job); self.add_queue_row(job)
        self.tabs.setCurrentIndex(2)
    def add_queue_row(self,j):
        r=self.queue_table.rowCount(); self.queue_table.insertRow(r)
        for c,val in enumerate([Path(j["input"]).name,Path(j["output"]).name,j["status"],"0 %",""]):
            self.queue_table.setItem(r,c,QTableWidgetItem(val))
    def update_queue(self,index):
        j=self.jobs[index]
        vals=[Path(j["input"]).name,Path(j["output"]).name,j["status"],f'{j["progress"]} %',j.get("message","")]
        for c,v in enumerate(vals): self.queue_table.setItem(index,c,QTableWidgetItem(v))
    def start_queue(self):
        if self.worker and self.worker.isRunning(): return
        idx=next((i for i,j in enumerate(self.jobs) if j["status"]=="En attente"),None)
        if idx is None: return
        self.active_index=idx; j=self.jobs[idx]; j["status"]="Encodage"; self.update_queue(idx)
        self.run_btn.setEnabled(False); self.cancel_btn.setEnabled(True); self.progress.setValue(0)
        self.worker=EncodeWorker(j,self.ffmpeg(),self.ffprobe())
        self.worker.progress.connect(self.on_progress); self.worker.log.connect(self.log.append); self.worker.finished_job.connect(self.on_finished)
        self.worker.start()
    def on_progress(self,pct,msg):
        self.progress.setValue(pct); j=self.jobs[self.active_index]; j["progress"]=pct; j["message"]=msg; self.update_queue(self.active_index)
    def on_finished(self,ok,msg):
        j=self.jobs[self.active_index]
        cancelled = msg.strip().lower().startswith("annulé")
        j["status"]="Terminé" if ok else ("Annulé" if cancelled else "Erreur")
        j["message"]=msg
        self.update_queue(self.active_index); self.log.append(msg); self.run_btn.setEnabled(True); self.cancel_btn.setEnabled(False)
        self.worker=None
        self.start_queue()
    def cancel_current(self):
        if self.worker: self.worker.cancel()
    def clear_completed(self):
        self.jobs=[j for j in self.jobs if j["status"] in ("En attente","Encodage")]
        self.queue_table.setRowCount(0)
        for j in self.jobs: self.add_queue_row(j)
    def save_profile(self):
        name=self.profile_name.text().strip() or "Profil"
        path=Path.home()/".transcodestudio_profiles"; path.mkdir(exist_ok=True)
        safe="".join(c if c.isalnum() or c in "-_" else "_" for c in name)
        f=path/(safe+".json"); f.write_text(json.dumps({"name":name,"settings":self.current_settings(),"container":self.container.currentText()},indent=2))
        self.refresh_profiles()
    def refresh_profiles(self):
        if not hasattr(self,"profile_list"): return
        folder=Path.home()/".transcodestudio_profiles"; folder.mkdir(exist_ok=True)
        self.profile_list.setRowCount(0)
        for f in folder.glob("*.json"):
            try: name=json.loads(f.read_text()).get("name",f.stem)
            except Exception: name=f.stem
            r=self.profile_list.rowCount(); self.profile_list.insertRow(r); self.profile_list.setItem(r,0,QTableWidgetItem(name)); self.profile_list.setItem(r,1,QTableWidgetItem(str(f)))
    def load_profile(self):
        row=self.profile_list.currentRow()
        if row<0: QMessageBox.information(self,"Profil","Sélectionne un profil."); return
        f=Path(self.profile_list.item(row,1).text())
        try: d=json.loads(f.read_text()); s=d["settings"]
        except Exception as e: QMessageBox.critical(self,"Profil",str(e)); return
        def setcombo(w,k):
            if k in s and w.findText(str(s[k]))>=0: w.setCurrentText(str(s[k]))
        setcombo(self.vcodec,"video_codec"); setcombo(self.acodec,"audio_codec"); setcombo(self.preset,"preset"); setcombo(self.qmode,"quality_mode"); setcombo(self.pix,"pixel_format")
        if "hdr_mode" in s:
            idx=self.hdr_mode.findData(s["hdr_mode"])
            if idx>=0:self.hdr_mode.setCurrentIndex(idx)
        self.quality.setValue(int(s.get("quality",23))); self.bitrate.setText(s.get("bitrate","")); self.abitrate.setText(s.get("audio_bitrate","192k"))
        self.width.setValue(int(s.get("width",0))); self.height.setValue(int(s.get("height",0))); self.fps.setText(s.get("fps",""))
        self.keep_sub.setChecked(s.get("keep_subtitles",True)); self.metadata.setChecked(s.get("metadata",True)); self.extra.setPlainText(s.get("extra",""))
        self.crop.setText(s.get("crop","")); self.rotate.setCurrentText(s.get("rotate","") or "Aucune")
        self.deinterlace.setChecked(s.get("deinterlace",False)); self.grayscale.setChecked(s.get("grayscale",False))
        self.denoise.setCurrentText(s.get("denoise","") or "Aucun"); self.sharpen.setCurrentText(s.get("sharpen","") or "Aucun")
        self.vmap.setText(s.get("video_map","")); self.amap.setText(s.get("audio_map","")); self.smap.setText(s.get("subtitle_map",""))
        if d.get("container"): self.container.setCurrentText(d["container"])
