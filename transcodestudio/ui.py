import os, json, shlex, subprocess, shutil, math, re, tempfile
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QTimer, QEvent
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QFileDialog, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox,
    QCheckBox, QTabWidget, QTableWidget, QTableWidgetItem, QProgressBar, QTextEdit,
    QMessageBox, QGroupBox, QFormLayout, QSplitter, QAbstractItemView, QInputDialog, QSlider, QScrollArea, QHeaderView)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from .engine import probe, encoders, hardware, find_binary
from .worker import EncodeWorker
from .studio import StudioTab

APP_STYLE = """
QWidget { background:#10151d; color:#e7edf5; font-size:10pt; font-family:"Segoe UI"; }
QMainWindow { background:#10151d; }
QLabel { color:#dce5ef; }
QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTextEdit,QTableWidget {
 background:#192330; color:#eef4fb; border:1px solid #344456; border-radius:8px;
 padding:7px; selection-background-color:#2867a5; min-height:20px;
}
QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus,QTextEdit:focus,QTableWidget:focus { border:1px solid #58a6e8; }
QPushButton { background:#253548; color:#f2f7fc; border:1px solid #3c526a; border-radius:8px; padding:9px 14px; min-height:20px; }
QPushButton:hover { background:#304b68; border-color:#5b8fbd; }
QPushButton:pressed { background:#1b2b3c; }
QPushButton:disabled { color:#788797; background:#19222d; border-color:#293542; }
QTabWidget::pane { border:1px solid #2d3b4b; border-radius:9px; top:-1px; }
QTabBar::tab { background:#192330; color:#aebdcd; padding:12px 19px; margin-right:4px; border-top-left-radius:7px; border-top-right-radius:7px; }
QTabBar::tab:selected { background:#24496b; color:#ffffff; }
QHeaderView::section { background:#243345; color:#dce9f6; padding:9px; border:0; font-weight:600; }
QTableWidget { gridline-color:#2a3948; alternate-background-color:#1c2937; }
QProgressBar { border:1px solid #344456; border-radius:7px; text-align:center; background:#192330; min-height:17px; }
QProgressBar::chunk { background:#3186c8; border-radius:6px; }
QGroupBox { border:1px solid #2d4053; border-radius:10px; margin-top:15px; padding:13px 10px 10px 10px; font-weight:600; }
QGroupBox::title { subcontrol-origin:margin; left:12px; padding:0 6px; color:#8fc8f5; }
QScrollArea { border:0; background:transparent; }
QToolTip { background:#202d3b; color:#f3f7fb; border:1px solid #54718d; padding:8px; }
"""

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Transcode Studio")
        self.resize(1440, 940)
        self.setMinimumSize(1080, 720)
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
        central=QWidget(); self.setCentralWidget(central); root=QVBoxLayout(central)
        root.setContentsMargins(16,12,16,10); root.setSpacing(10)
        head=QHBoxLayout(); title=QLabel("TRANSCODE STUDIO"); title.setStyleSheet("font-size:21pt;font-weight:700;color:#8bc9ff; letter-spacing:1px;")
        subtitle=QLabel("ENCODAGE • MONTAGE • ANALYSE"); subtitle.setStyleSheet("color:#8296aa;font-size:9pt;")
        brand=QVBoxLayout(); brand.setSpacing(0); brand.addWidget(title); brand.addWidget(subtitle)
        head.addLayout(brand); head.addStretch(); self.engine_status=QLabel("Détection FFmpeg…"); self.engine_status.setStyleSheet("background:#1b2a38;border:1px solid #344b60;border-radius:8px;padding:8px 12px;color:#a8d7fb;")
        head.addWidget(self.engine_status); root.addLayout(head)
        self.tabs=QTabWidget(); self.tabs.setDocumentMode(True); root.addWidget(self.tabs,1)
        self.help_bar=QLabel("AIDE CONTEXTUELLE  •  Survole un réglage pour afficher ici son explication et ses conséquences.")
        self.help_bar.setWordWrap(True); self.help_bar.setMinimumHeight(48); self.help_bar.setMaximumHeight(82)
        self.help_bar.setStyleSheet("QLabel { background:#172535; color:#b9d8ef; border:1px solid #2d4b63; border-left:4px solid #4b9bd2; border-radius:8px; padding:9px 12px; }")
        root.addWidget(self.help_bar)
        self.tabs.addTab(self._convert_tab(),"Conversion")
        self.studio_tab=StudioTab(self.ffmpeg,self.ffprobe)
        self.tabs.addTab(self.studio_tab,"Studio vidéo")
        self.tabs.addTab(self._queue_tab(),"File d'attente")
        self.tabs.addTab(self._profiles_tab(),"Profils")
        self.tabs.addTab(self._settings_tab(),"Moteur & paramètres")
        self.tabs.addTab(self._about_tab(),"Aide")

    def _convert_tab(self):
        w=QWidget(); outer=QVBoxLayout(w); outer.setContentsMargins(0,0,0,0)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content=QWidget(); content.setMinimumWidth(1020); l=QVBoxLayout(content); l.setContentsMargins(12,12,12,12); l.setSpacing(12)
        bar=QHBoxLayout()
        for label,fn in [("Ajouter des vidéos",self.add_files),("Retirer la sélection",self.remove_files),("Vider",self.clear_files),("Analyser",self.analyze_selected)]:
            b=QPushButton(label); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch(); l.addLayout(bar)
        self.file_table=QTableWidget(0,5); self.file_table.setHorizontalHeaderLabels(["Fichier","Durée","Résolution","Vidéo","Audio"])
        self.file_table.horizontalHeader().setStretchLastSection(True); self.file_table.setWordWrap(True); self.file_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents); self.file_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.file_table.setSelectionMode(QAbstractItemView.ExtendedSelection); l.addWidget(self.file_table,2)
        split=QSplitter(Qt.Horizontal); split.setChildrenCollapsible(False); l.addWidget(split,3)
        left=QWidget(); left.setMinimumWidth(420); form=QFormLayout(left); form.setHorizontalSpacing(14); form.setVerticalSpacing(10); form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.output=QLineEdit(str(Path.home()/"Videos"/"converted")); outrow=QHBoxLayout(); outrow.addWidget(self.output); ob=QPushButton("…"); ob.clicked.connect(self.pick_output); outrow.addWidget(ob); form.addRow("Dossier de sortie",outrow)
        self.container=QComboBox(); self.container.addItems(["mp4","mkv","mov","webm","avi","m4v"]); form.addRow("Conteneur",self.container)
        self.vcodec=QComboBox(); self.vcodec.addItems(["auto","libx264","libx265","libsvtav1","mpeg4","copy","h264_nvenc","hevc_nvenc","av1_nvenc","h264_qsv","hevc_qsv","av1_qsv","h264_amf","hevc_amf","av1_amf"]); form.addRow("Codec vidéo",self.vcodec)
        self.acodec=QComboBox(); self.acodec.addItems(["aac","libopus","libmp3lame","flac","ac3","copy","pcm_s16le"]); form.addRow("Codec audio",self.acodec)
        self.preset=QComboBox(); self.preset.addItems(["","ultrafast","superfast","veryfast","faster","fast","medium","slow","slower","veryslow","p1","p2","p3","p4","p5","p6","p7"]); form.addRow("Preset",self.preset)
        self.qmode=QComboBox(); self.qmode.addItems(["-crf","-cq","-global_quality"]); form.addRow("Mode qualité",self.qmode)
        self.quality=QSpinBox(); self.quality.setRange(0,63); self.quality.setValue(23); form.addRow("Qualité (CRF/CQ)",self.quality)
        self.bitrate=QLineEdit(); self.bitrate.setPlaceholderText("Ex. 5000k (optionnel)"); form.addRow("Débit vidéo",self.bitrate)
        self.abitrate=QLineEdit("192k"); form.addRow("Débit audio",self.abitrate)
        dims=QHBoxLayout(); self.width=QSpinBox(); self.width.setRange(0,16384); self.width.setSpecialValueText("Auto"); self.height=QSpinBox(); self.height.setRange(0,16384); self.height.setSpecialValueText("Auto"); dims.addWidget(QLabel("L")); dims.addWidget(self.width); dims.addWidget(QLabel("H")); dims.addWidget(self.height); form.addRow("Résolution",dims)
        self.fps=QLineEdit(); self.fps.setPlaceholderText("Conserver la source"); form.addRow("FPS",self.fps)
        self.pix=QComboBox(); self.pix.addItems(["","yuv420p","yuv422p","yuv444p","yuv420p10le","yuv422p10le","yuv444p10le"]); form.addRow("Pixel format",self.pix)
        filters=QGroupBox("Filtres vidéo")
        fl=QFormLayout(filters)
        self.crop=QLineEdit(); self.crop.setPlaceholderText("Ex. 1920:800:0:140 — vide = aucun recadrage")
        fl.addRow("Recadrage (w:h:x:y)",self.crop)
        self.rotate=QComboBox(); self.rotate.addItems(["Aucune","90","180","270"]); fl.addRow("Rotation",self.rotate)
        self.deinterlace=QCheckBox("Désentrelacer (YADIF)"); fl.addRow("Désentrelacement",self.deinterlace)
        self.grayscale=QCheckBox("Noir et blanc"); fl.addRow("Couleur",self.grayscale)
        self.denoise=QComboBox(); self.denoise.addItems(["Aucun","1.0:1.0:3:3","2.0:1.5:6:6","3.0:2.0:8:8"]); fl.addRow("Débruitage HQDN3D",self.denoise)
        self.sharpen=QComboBox(); self.sharpen.addItems(["Aucun","5:5:0.5:5:5:0.0","7:7:1.0:7:7:0.0"]); fl.addRow("Netteté",self.sharpen)
        form.addRow(filters)
        colorbox=QGroupBox("Gestion HDR / colorimétrie")
        colorform=QFormLayout(colorbox)
        self.hdr_mode=QComboBox()
        self.hdr_mode.addItem("Conserver la source / métadonnées", "preserve")
        self.hdr_mode.addItem("HDR10 vers SDR Rec.709 (tone mapping)", "tonemap_sdr")
        self.hdr_mode.addItem("Étiqueter la sortie SDR Rec.709", "tag_sdr")
        self.hdr_mode.addItem("Étiqueter la sortie HDR10 / BT.2020", "tag_hdr10")
        self.hdr_mode.setToolTip("Le tone mapping HDR10→SDR utilise zscale et tonemap. Les modes d’étiquetage ne convertissent pas les pixels : ils modifient seulement les métadonnées couleur.")
        colorform.addRow("Traitement couleur", self.hdr_mode)
        form.addRow(colorbox)
        self.keep_sub=QCheckBox("Conserver les sous-titres"); self.keep_sub.setChecked(True); form.addRow("",self.keep_sub)
        self.metadata=QCheckBox("Conserver les métadonnées"); self.metadata.setChecked(True); form.addRow("",self.metadata)
        split.addWidget(left)
        right=QWidget(); right.setMinimumWidth(500); rl=QVBoxLayout(right); rl.setSpacing(12)
        advanced=QGroupBox("Paramètres FFmpeg avancés"); av=QVBoxLayout(advanced)
        self.extra=QTextEdit(); self.extra.setPlaceholderText("Arguments FFmpeg supplémentaires, sans saisir -i ni le fichier de sortie.\nEx. -vf yadif -movflags +faststart -threads 8"); self.extra.setMaximumHeight(110); av.addWidget(self.extra)
        rl.addWidget(advanced)
        streams=QGroupBox("Mappage des flux (optionnel)"); sf=QFormLayout(streams)
        self.vmap=QLineEdit(); self.vmap.setPlaceholderText("0:v? (défaut)"); sf.addRow("Map vidéo",self.vmap)
        self.amap=QLineEdit(); self.amap.setPlaceholderText("0:a? (défaut)"); sf.addRow("Map audio",self.amap)
        self.smap=QLineEdit(); self.smap.setPlaceholderText("0:s? si renseigné"); sf.addRow("Map sous-titres",self.smap)
        rl.addWidget(streams)
        trackbox=QGroupBox("Pistes audio et sous-titres")
        tl=QVBoxLayout(trackbox)
        self.track_table=QTableWidget(0,5)
        self.track_table.setHorizontalHeaderLabels(["Inclure","Type","Flux","Langue","Codec"])
        self.track_table.horizontalHeader().setStretchLastSection(True)
        self.track_table.setWordWrap(True); self.track_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.track_table.setMaximumHeight(190)
        self.track_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        tl.addWidget(self.track_table)
        trackbuttons=QHBoxLayout()
        self.preview_btn=QPushButton("Lire la piste sélectionnée")
        self.preview_btn.clicked.connect(self.preview_audio)
        self.pause_preview_btn=QPushButton("Pause")
        self.pause_preview_btn.clicked.connect(self.toggle_audio_pause)
        self.stop_preview_btn=QPushButton("Arrêter")
        self.stop_preview_btn.clicked.connect(self.stop_preview)
        trackbuttons.addWidget(self.preview_btn); trackbuttons.addWidget(self.pause_preview_btn); trackbuttons.addWidget(self.stop_preview_btn)
        tl.addLayout(trackbuttons)
        seekrow=QHBoxLayout()
        self.audio_time=QLabel("00:00 / 00:00")
        self.audio_slider=QSlider(Qt.Horizontal); self.audio_slider.setRange(0,0); self.audio_slider.setEnabled(False)
        self.audio_slider.sliderPressed.connect(self._audio_slider_pressed)
        self.audio_slider.sliderReleased.connect(self._audio_slider_released)
        self.audio_slider.valueChanged.connect(self._audio_slider_changed)
        seekrow.addWidget(self.audio_time); seekrow.addWidget(self.audio_slider,1); tl.addLayout(seekrow)
        self.audio_status=QLabel("Aucune piste en écoute")
        self.audio_status.setStyleSheet("color:#9bc9ff;")
        tl.addWidget(self.audio_status)
        self.subtitle_codec=QComboBox()
        self.subtitle_codec.addItems(["copy","mov_text","srt","ass","webvtt"])
        tl.addWidget(QLabel("Codec des sous-titres sélectionnés (copy recommandé)"))
        tl.addWidget(self.subtitle_codec)
        rl.addWidget(trackbox)
        self.setting_help=QTextEdit(); self.setting_help.hide()
        self.info=QTextEdit(); self.info.setReadOnly(True); self.info.setLineWrapMode(QTextEdit.WidgetWidth); self.info.setPlaceholderText("Sélectionne une vidéo puis clique sur Analyser pour afficher ses informations techniques."); rl.addWidget(self.info,1)
        split.addWidget(right); split.setSizes([570,650]); split.setStretchFactor(0,1); split.setStretchFactor(1,1)
        bottom=QHBoxLayout()
        self.size_estimate=QLabel("Taille estimée : analyse une vidéo pour calculer.")
        self.size_estimate.setStyleSheet("color:#9bc9ff;font-weight:600;")
        self.start_btn=QPushButton("Ajouter à la file"); self.start_btn.clicked.connect(self.enqueue); self.start_btn.setStyleSheet("background:#245d91;font-weight:bold;padding:10px 20px;")
        bottom.addWidget(self.size_estimate,1); bottom.addWidget(self.start_btn); l.addLayout(bottom)
        for widget,tip in [
            (self.vcodec,"Codec vidéo : algorithme de compression. H.264 est très compatible ; H.265 réduit souvent la taille ; AV1 peut être plus efficace mais plus lent."),
            (self.acodec,"Codec audio : format de compression des pistes audio. AAC est très compatible ; Opus est efficace ; copy conserve le flux sans réencodage."),
            (self.preset,"Preset : compromis vitesse/efficacité. Plus lent produit généralement un fichier plus petit à qualité comparable. N'affecte pas tous les encodeurs."),
            (self.qmode,"Mode qualité : CRF pour x264/x265, CQ ou global_quality selon l'encodeur matériel. Valeur basse = meilleure qualité et fichier généralement plus gros."),
            (self.quality,"Valeur de qualité : échelle dépendante du codec. Pour x264/x265, CRF 18 est élevé, 23 est courant, 28 plus compressé."),
            (self.bitrate,"Débit vidéo cible. Exemple 5000k. Permet de calculer une taille théorique si le débit est respecté ; prioritaire pour la prévision."),
            (self.abitrate,"Débit audio par piste encodée, par exemple 192k. En copie, ce réglage est ignoré."),
            (self.width,"Largeur de sortie en pixels. 0 = conserver la dimension source ; l'image est mise à l'échelle en conservant ses proportions."),
            (self.height,"Hauteur de sortie en pixels. 0 = conserver la dimension source ; l'image est mise à l'échelle en conservant ses proportions."),
            (self.fps,"Images par seconde de sortie. Vide = cadence source. Une conversion de cadence peut supprimer ou dupliquer des images."),
            (self.pix,"Format de pixels / sous-échantillonnage et profondeur couleur. yuv420p maximise la compatibilité ; formats 10 bits conservent plus de nuances si codec et lecteur le supportent."),
            (self.extra,"Arguments FFmpeg libres. Réservé aux utilisateurs avancés : une option peut remplacer ou contredire les réglages graphiques."),
            (self.container,"Conteneur : définit l'emballage du fichier, pas le codec. MP4 est très compatible ; MKV accepte davantage de pistes et de formats."),
            (self.crop,"Recadrage au format largeur:hauteur:x:y. Les dimensions et coordonnées doivent être compatibles avec le format de pixels choisi."),
            (self.rotate,"Rotation appliquée à l'image. Une rotation réencode la vidéo et peut modifier largeur et hauteur."),
            (self.deinterlace,"YADIF reconstruit une image progressive à partir d'une source entrelacée. À éviter sur une source déjà progressive."),
            (self.grayscale,"Supprime les informations de couleur. Le résultat est monochrome."),
            (self.denoise,"Réduction du bruit vidéo. Un réglage trop fort efface les détails fins et les textures."),
            (self.sharpen,"Accentuation des contours. Un réglage excessif crée des halos et renforce le bruit."),
            (self.hdr_mode,"Gestion de la colorimétrie. Le tone mapping HDR10 convertit les pixels vers SDR ; les modes d'étiquetage changent uniquement les métadonnées."),
            (self.keep_sub,"Inclut les pistes de sous-titres détectées, sauf sélection manuelle contraire."),
            (self.metadata,"Copie les métadonnées globales de la source vers le fichier de sortie."),
            (self.vmap,"Expression FFmpeg -map vidéo personnalisée. Si renseignée, elle remplace le mapping vidéo automatique."),
            (self.amap,"Expression FFmpeg -map audio personnalisée. Si renseignée, elle remplace le mapping audio automatique."),
            (self.smap,"Expression FFmpeg -map sous-titres personnalisée. Si renseignée, elle remplace le mapping automatique."),
            (self.subtitle_codec,"Codec de sortie des sous-titres. Copy conserve le flux ; mov_text est généralement adapté aux sous-titres texte en MP4.")]:
            widget.setToolTip(tip)
            widget.installEventFilter(self)
        for widget in (self.keep_sub,self.metadata,self.crop,self.rotate,self.deinterlace,self.grayscale,self.denoise,self.sharpen,self.hdr_mode,self.vmap,self.amap,self.smap,self.subtitle_codec):
            widget.installEventFilter(self)
        self.track_table.itemChanged.connect(lambda *_: self.update_size_estimate())
        self.bitrate.textChanged.connect(self.update_size_estimate)
        self.abitrate.textChanged.connect(self.update_size_estimate)
        self.quality.valueChanged.connect(self.update_size_estimate)
        self.vcodec.currentTextChanged.connect(self.update_size_estimate)
        self.acodec.currentTextChanged.connect(self.update_size_estimate)
        self.container.currentTextChanged.connect(self.update_size_estimate)
        scroll.setWidget(content); outer.addWidget(scroll)
        return w

    def _queue_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        row=QHBoxLayout()
        self.run_btn=QPushButton("Démarrer la file"); self.run_btn.clicked.connect(self.start_queue)
        self.cancel_btn=QPushButton("Annuler la tâche"); self.cancel_btn.clicked.connect(self.cancel_current); self.cancel_btn.setEnabled(False)
        self.clearq_btn=QPushButton("Effacer les terminées"); self.clearq_btn.clicked.connect(self.clear_completed)
        row.addWidget(self.run_btn); row.addWidget(self.cancel_btn); row.addWidget(self.clearq_btn); row.addStretch(); l.addLayout(row)
        self.queue_table=QTableWidget(0,5); self.queue_table.setHorizontalHeaderLabels(["Entrée","Sortie","État","Progression","Message"]); self.queue_table.horizontalHeader().setStretchLastSection(True); self.queue_table.setWordWrap(True); self.queue_table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents); l.addWidget(self.queue_table,2)
        self.progress=QProgressBar(); self.progress.setRange(0,100); l.addWidget(self.progress)
        self.log=QTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(190); l.addWidget(self.log)
        return w

    def _profiles_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        l.addWidget(QLabel("Profils de conversion — enregistrement des réglages actuels ou chargement d'un profil JSON."))
        row=QHBoxLayout(); self.profile_name=QLineEdit("Mon profil"); row.addWidget(self.profile_name)
        save=QPushButton("Enregistrer le profil"); save.clicked.connect(self.save_profile); load=QPushButton("Charger un profil"); load.clicked.connect(self.load_profile)
        row.addWidget(save); row.addWidget(load); l.addLayout(row)
        self.profile_list=QTableWidget(0,2); self.profile_list.setHorizontalHeaderLabels(["Profil","Fichier"]); self.profile_list.horizontalHeader().setStretchLastSection(True); self.profile_list.setWordWrap(True); self.profile_list.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents); l.addWidget(self.profile_list)
        self.refresh_profiles(); return w

    def _settings_tab(self):
        w=QWidget(); l=QVBoxLayout(w); form=QFormLayout()
        self.ffmpeg_path=QLineEdit(self.settings.get("ffmpeg","")); self.ffprobe_path=QLineEdit(self.settings.get("ffprobe",""))
        for edit,kind in [(self.ffmpeg_path,"ffmpeg"),(self.ffprobe_path,"ffprobe")]:
            row=QHBoxLayout(); row.addWidget(edit); b=QPushButton("Parcourir"); b.clicked.connect(lambda _,e=edit,k=kind:self.pick_binary(e,k)); row.addWidget(b)
            form.addRow(kind.upper(),row)
        l.addLayout(form)
        buttons=QHBoxLayout(); save=QPushButton("Enregistrer"); save.clicked.connect(self.save_settings); test=QPushButton("Tester / détecter"); test.clicked.connect(self.refresh_engine); buttons.addWidget(save); buttons.addWidget(test); l.addLayout(buttons)
        self.hw_info=QTextEdit(); self.hw_info.setReadOnly(True); l.addWidget(self.hw_info)
        l.addWidget(QLabel("FFmpeg doit être installé séparément. Les encodeurs matériels disponibles dépendent du pilote, du GPU et de la compilation FFmpeg."))
        return w

    def _about_tab(self):
        w=QWidget(); l=QVBoxLayout(w)
        about=QLabel("<h2>Transcode Studio 3.0</h2><p>Interface graphique PySide6 pilotant FFmpeg / FFprobe.</p><p>Les réglages essentiels sont regroupés dans Conversion. Les outils de montage et d’analyse sont disponibles dans Studio vidéo.</p><p>Les formats et encodeurs disponibles dépendent de la version de FFmpeg installée.</p><p>Astuce : utilise <code>copy</code> pour remuxer sans réencoder, sous réserve de compatibilité du conteneur.</p>")
        about.setWordWrap(True); about.setTextFormat(Qt.RichText); l.addWidget(about)
        return w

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
    def add_file_row(self,p):
        r=self.file_table.rowCount(); self.file_table.insertRow(r)
        self.file_table.setItem(r,0,QTableWidgetItem(Path(p).name))
        for c in range(1,5): self.file_table.setItem(r,c,QTableWidgetItem("—"))
        self.file_table.item(r,0).setToolTip(p)
    def remove_files(self):
        rows=sorted({x.row() for x in self.file_table.selectedItems()},reverse=True)
        for r in rows: self.files.pop(r); self.file_table.removeRow(r)
    def clear_files(self): self.files=[]; self.file_table.setRowCount(0); self.info.clear()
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
