"""Outils vidéo avancés de Transcode Studio V2."""
import json, os, subprocess, tempfile, time, re
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QThread, Signal
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,QPushButton,QLineEdit,
    QFileDialog,QTableWidget,QTableWidgetItem,QSpinBox,QDoubleSpinBox,QComboBox,QMessageBox,QTextEdit,QGroupBox,QInputDialog,QSlider,QScrollArea,QGridLayout,QTabWidget,QHeaderView,QAbstractItemView)
try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PySide6.QtMultimediaWidgets import QVideoWidget
    MULTIMEDIA=True
except Exception:
    MULTIMEDIA=False
from .engine import probe, find_binary

class SegmentWorker(QThread):
    log=Signal(str); done=Signal(bool,str)
    def __init__(self, source, segments, outdir, ffmpeg, precise=False):
        super().__init__(); self.source=source; self.segments=segments; self.outdir=outdir; self.ffmpeg=ffmpeg; self.precise=precise; self.cancelled=False; self.proc=None
    def cancel(self):
        self.cancelled=True
        if self.proc and self.proc.poll() is None: self.proc.terminate()
    def run(self):
        try:
            exe=find_binary('ffmpeg',self.ffmpeg)
            if not exe: raise RuntimeError('FFmpeg introuvable')
            Path(self.outdir).mkdir(parents=True,exist_ok=True)
            for i,(start,end) in enumerate(self.segments,1):
                if self.cancelled: break
                dest=Path(self.outdir)/(Path(self.source).stem+f'_segment_{i:02d}.mkv')
                if dest.exists():
                    stamp=time.strftime('%Y%m%d_%H%M%S'); dest=dest.with_name(dest.stem+'_'+stamp+dest.suffix)
                if start < 0 or end <= start:
                    raise ValueError(f'Bornes invalides pour le segment {i}: {start}–{end}')
                # Matroska accepte davantage de codecs et de sous-titres que MP4.
                cmd=[exe,'-hide_banner','-y','-ss',str(start),'-i',self.source,'-t',str(end-start),
                     '-map','0:v?','-map','0:a?','-map','0:s?']
                if self.precise:
                    cmd += ['-c:v','libx264','-preset','veryfast','-crf','20','-c:a','aac','-b:a','192k','-c:s','copy']
                else:
                    cmd += ['-c','copy']
                cmd += [str(dest)]
                self.log.emit('Découpe rapide : '+' '.join(cmd))
                self.proc=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,encoding='utf-8',errors='replace')
                _,err=self.proc.communicate()
                if self.proc.returncode: raise RuntimeError(err[-2500:])
                self.log.emit(f'Segment créé : {dest}')
            self.done.emit(not self.cancelled,'Découpe annulée' if self.cancelled else 'Découpe terminée. La copie de flux respecte les images clés, pas nécessairement l’image exacte demandée.')
        except Exception as e: self.done.emit(False,str(e))

class StudioTab(QWidget):

    def __init__(self, ffmpeg_getter, ffprobe_getter, parent=None):
        super().__init__(parent)
        self.ffmpeg_getter=ffmpeg_getter
        self.ffprobe_getter=ffprobe_getter
        self.source=''
        self.worker=None
        self.player=None
        self.audio=None
        self.duration=0.0
        self.fps=25.0
        self._slider_sync=False

        root=QVBoxLayout(self)
        root.setContentsMargins(12,12,12,12)
        root.setSpacing(12)

        top=QHBoxLayout()
        heading=QVBoxLayout()
        title=QLabel("Studio vidéo")
        title.setStyleSheet("font-size:20pt;font-weight:800;color:#f4f8fd;")
        subtitle=QLabel("Lecture, découpe, extraction et analyse de médias")
        subtitle.setStyleSheet("color:#91a6ba;font-size:10pt;")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        top.addLayout(heading)
        top.addStretch(1)
        self.path=QLineEdit()
        self.path.setReadOnly(True)
        self.path.setPlaceholderText("Aucune vidéo ouverte")
        self.path.setMinimumWidth(180)
        top.addWidget(self.path,1)
        open_btn=QPushButton("Ouvrir une vidéo…")
        open_btn.setObjectName("primaryButton")
        open_btn.clicked.connect(self.open_video)
        top.addWidget(open_btn)
        root.addLayout(top)

        viewer=QGroupBox("MONITEUR VIDÉO")
        viewer_layout=QVBoxLayout(viewer)
        if MULTIMEDIA:
            self.video=QVideoWidget()
            self.video.setMinimumHeight(240)
            self.video.setMaximumHeight(520)
            viewer_layout.addWidget(self.video,1)
            self.player=QMediaPlayer(self)
            self.audio=QAudioOutput(self)
            self.player.setAudioOutput(self.audio)
            self.player.setVideoOutput(self.video)
            controls=QHBoxLayout()
            for label,fn in [
                ("▶ Lecture",self.play),
                ("Ⅱ Pause",lambda:self.player.pause()),
                ("■ Arrêt",lambda:self.player.stop()),
                ("|◀ Image précédente",lambda:self.seek_frame(-1)),
                ("Image suivante ▶|",lambda:self.seek_frame(1))
            ]:
                button=QPushButton(label)
                button.clicked.connect(fn)
                controls.addWidget(button)
            self.position=QSpinBox()
            self.position.setRange(0,99999999)
            self.position.setSuffix(" ms")
            self.position.setMaximumWidth(145)
            self.position.valueChanged.connect(self.seek)
            controls.addWidget(self.position)
            viewer_layout.addLayout(controls)
            self.player.positionChanged.connect(self._position_changed)
            self.timeline=QSlider(Qt.Horizontal)
            self.timeline.setRange(0,10000)
            self.timeline.sliderMoved.connect(self._slider_seek)
            viewer_layout.addWidget(self.timeline)
            self.time_label=QLabel("00:00:00.000 / 00:00:00.000")
            self.time_label.setAlignment(Qt.AlignRight)
            viewer_layout.addWidget(self.time_label)
        else:
            viewer_layout.addWidget(QLabel("Qt Multimedia indisponible : installe une version complète de PySide6 pour activer le lecteur intégré."))
        root.addWidget(viewer)

        self.studio_tabs=QTabWidget()
        self.studio_tabs.setDocumentMode(True)
        root.addWidget(self.studio_tabs,1)

        cut_page=QWidget()
        cut_layout=QVBoxLayout(cut_page)
        cut_layout.setContentsMargins(12,12,12,12)
        cut_layout.setSpacing(10)
        cut_intro=QLabel("Définis plusieurs plages dans la vidéo, puis exporte-les en une seule opération.")
        cut_intro.setStyleSheet("color:#9aabba;")
        cut_layout.addWidget(cut_intro)

        box=QGroupBox("Bornes du segment")
        form=QGridLayout(box)
        self.start=QDoubleSpinBox()
        self.start.setRange(0,999999)
        self.start.setDecimals(3)
        self.start.setSuffix(" s")
        self.end=QDoubleSpinBox()
        self.end.setRange(0,999999)
        self.end.setDecimals(3)
        self.end.setSuffix(" s")
        self.end.setValue(10)
        form.addWidget(QLabel("Début"),0,0)
        form.addWidget(self.start,0,1)
        form.addWidget(QLabel("Fin"),0,2)
        form.addWidget(self.end,0,3)
        actions=[
            ("Début = position",self.mark_in),
            ("Fin = position",self.mark_out),
            ("Ajouter le segment",self.add_segment),
            ("Supprimer",self.remove_segment),
            ("Exporter les segments",self.export_segments)
        ]
        for col,(label,fn) in enumerate(actions):
            button=QPushButton(label)
            if col==4: button.setObjectName("primaryButton")
            button.clicked.connect(fn)
            form.addWidget(button,1,col,1,1)
        self.cut_mode=QComboBox()
        self.cut_mode.addItems(["Rapide — sans réencodage (précision image clé)","Précise — réencodage H.264/AAC"])
        form.addWidget(QLabel("Mode d’export"),2,0)
        form.addWidget(self.cut_mode,2,1,1,4)
        cut_layout.addWidget(box)

        self.segments=QTableWidget(0,3)
        self.segments.setHorizontalHeaderLabels(["SEGMENT","# DÉBUT (S)","FIN (S)"])
        self.segments.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.segments.setAlternatingRowColors(True)
        self.segments.setShowGrid(False)
        self.segments.verticalHeader().setVisible(False)
        self.segments.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeToContents)
        self.segments.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.segments.horizontalHeader().setSectionResizeMode(2,QHeaderView.Stretch)
        cut_layout.addWidget(self.segments,1)
        self.studio_tabs.addTab(cut_page,"Découpe")

        tools_page=QWidget()
        tools_layout=QVBoxLayout(tools_page)
        tools_layout.setContentsMargins(12,12,12,12)
        tools_layout.setSpacing(12)
        tools_desc=QLabel("Outils complémentaires appliqués au média actuellement ouvert.")
        tools_desc.setStyleSheet("color:#9aabba;")
        tools_layout.addWidget(tools_desc)
        tools=QGroupBox("OUTILS DE POST-PRODUCTION")
        grid=QGridLayout(tools)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        tool_items=[
            ("Détecter les scènes",self.detect_scenes),
            ("Créer des vignettes",self.thumbnails),
            ("Extraire l’audio",self.extract_audio),
            ("Extraire les sous-titres",self.extract_subtitles),
            ("Assembler des vidéos",self.join_videos),
            ("Vérifier l’intégrité",self.verify_file),
            ("Comparer la qualité",self.compare_quality),
            ("Informations détaillées",self.media_info),
            ("Aperçu encodé · 10 s",self.encoded_preview)
        ]
        for i,(label,fn) in enumerate(tool_items):
            button=QPushButton(label)
            button.setMinimumHeight(42)
            button.clicked.connect(fn)
            grid.addWidget(button,i//3,i%3)
        tools_layout.addWidget(tools)
        tools_layout.addStretch(1)
        self.studio_tabs.addTab(tools_page,"Outils et analyse")

        log_box=QGroupBox("Journal du studio")
        log_layout=QVBoxLayout(log_box)
        self.log=QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Les opérations et résultats apparaîtront ici.")
        self.log.setMaximumHeight(115)
        log_layout.addWidget(self.log)
        root.addWidget(log_box)
        self.setToolTip("Lecteur intégré, découpe multi-segments et outils FFmpeg complémentaires.")
    def _position_changed(self, value):
        self.position.blockSignals(True); self.position.setValue(value); self.position.blockSignals(False)
        if self.duration > 0 and hasattr(self, 'timeline'):
            self._slider_sync=True; self.timeline.setValue(round(value / (self.duration * 1000) * 10000)); self._slider_sync=False
            self.time_label.setText(f'{self._fmt_time(value/1000)} / {self._fmt_time(self.duration)}')
    @staticmethod
    def _fmt_time(seconds):
        ms=max(0,int(seconds*1000)); h,rem=divmod(ms,3600000); m,rem=divmod(rem,60000); sec,ms=divmod(rem,1000)
        return f'{h:02d}:{m:02d}:{sec:02d}.{ms:03d}'
    def _slider_seek(self, value):
        if self.player and self.duration > 0: self.player.setPosition(round(value/10000*self.duration*1000))
    def open_video(self):
        p,_=QFileDialog.getOpenFileName(self,'Ouvrir une vidéo','','Vidéos (*.*)')
        if not p:return
        self.source=p; self.path.setText(p)
        try:
            d=probe(p,self.ffprobe_getter()); dur=float(d.get('format',{}).get('duration',0)); self.duration=dur
            video=next((x for x in d.get('streams',[]) if x.get('codec_type')=='video'),{})
            rate=video.get('avg_frame_rate') or video.get('r_frame_rate') or '25/1'
            try:
                num,den=rate.split('/'); self.fps=float(num)/float(den) if float(den) else 25.0
                if not 1 <= self.fps <= 240: self.fps=25.0
            except Exception: self.fps=25.0
            self.end.setValue(min(10,dur) if dur else 10); self.start.setMaximum(dur or 999999); self.end.setMaximum(dur or 999999)
            if hasattr(self,'timeline'): self.timeline.setValue(0); self.time_label.setText(f'00:00:00.000 / {self._fmt_time(dur)}')
            if self.player: self.player.setSource(QUrl.fromLocalFile(p))
            self.log.append(f'Chargé : {p} — {dur:.3f} s')
        except Exception as e: QMessageBox.critical(self,'Analyse',str(e))
    def play(self):
        if self.player:self.player.play()
    def seek(self,v):
        if self.player:self.player.setPosition(v)
    def seek_frame(self,d):
        if self.player:
            # Pas temporel dérivé du framerate moyen déclaré par FFprobe. Qt Multimedia peut toutefois arrondir au point de décodage disponible.
            self.player.setPosition(max(0,self.player.position()+round(d*1000/self.fps)))
    def mark_in(self):
        if self.player:self.start.setValue(self.player.position()/1000)
    def mark_out(self):
        if self.player:self.end.setValue(self.player.position()/1000)
    def add_segment(self):
        a,b=self.start.value(),self.end.value()
        if not self.source or b<=a: QMessageBox.warning(self,'Segment','Choisis une vidéo et une fin supérieure au début.'); return
        r=self.segments.rowCount(); self.segments.insertRow(r)
        for c,v in enumerate([str(r+1),f'{a:.3f}',f'{b:.3f}']):self.segments.setItem(r,c,QTableWidgetItem(v))
    def remove_segment(self):
        r=self.segments.currentRow()
        if r>=0:self.segments.removeRow(r)
    def export_segments(self):
        if not self.source or not self.segments.rowCount(): QMessageBox.warning(self,'Découpe','Ajoute au moins un segment.'); return
        out=QFileDialog.getExistingDirectory(self,'Dossier de sortie')
        if not out:return
        seg=[(float(self.segments.item(r,1).text()),float(self.segments.item(r,2).text())) for r in range(self.segments.rowCount())]
        self.worker=SegmentWorker(self.source,seg,out,self.ffmpeg_getter(),self.cut_mode.currentIndex()==1); self.worker.log.connect(self.log.append); self.worker.done.connect(lambda ok,msg:QMessageBox.information(self,'Découpe',msg) if ok else QMessageBox.warning(self,'Découpe',msg)); self.worker.start()
    def run_tool(self,args,title):
        try:
            p=subprocess.run(args,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=300)
            out=(p.stdout+'\n'+p.stderr).strip()
            self.log.append(title+'\n'+out[-6000:])
            if p.returncode: QMessageBox.warning(self,title,out[-2000:])
        except Exception as e: QMessageBox.critical(self,title,str(e))
    def detect_scenes(self):
        if not self.source:
            QMessageBox.information(self,'Détection de scènes','Ouvre d’abord une vidéo.')
            return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if not exe:
            QMessageBox.warning(self,'Détection de scènes','FFmpeg introuvable.')
            return
        threshold,ok=QInputDialog.getDouble(self,'Détection de scènes',
            'Sensibilité (0,10 = très sensible ; 0,50 = changements marqués) :',0.35,0.05,0.95,2)
        if not ok:return
        try:
            cmd=[exe,'-hide_banner','-i',self.source,'-vf',
                 f"select='gt(scene,{threshold:.3f})',showinfo",'-an','-f','null','-']
            self.log.append(f'Analyse des changements de scène — seuil {threshold:.2f}…')
            p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800)
            output=p.stderr+'\n'+p.stdout
            if p.returncode:
                raise RuntimeError(output[-2500:])
            cuts=[]
            for value in re.findall(r'pts_time:\s*([0-9]+(?:\.[0-9]+)?)',output):
                t=float(value)
                if 0.05 < t < self.duration-0.05 and (not cuts or t-cuts[-1] > 0.20):
                    cuts.append(t)
            if not cuts:
                QMessageBox.information(self,'Détection de scènes',
                    'Aucun changement de scène détecté avec ce seuil. Essaie une sensibilité plus élevée.')
                return
            boundaries=[0.0]+cuts+[self.duration]
            # Ne pas générer de segments minuscules, difficiles à exploiter.
            boundaries=[boundaries[0]]+[x for i,x in enumerate(boundaries[1:-1],1)
                                        if x-boundaries[i-1] >= 0.75]+[boundaries[-1]]
            self.segments.setRowCount(0)
            for i,(a,b) in enumerate(zip(boundaries,boundaries[1:]),1):
                row=self.segments.rowCount()
                self.segments.insertRow(row)
                for col,val in enumerate([str(i),f'{a:.3f}',f'{b:.3f}']):
                    self.segments.setItem(row,col,QTableWidgetItem(val))
            self.log.append(f'{len(cuts)} changement(s) détecté(s), {self.segments.rowCount()} segment(s) proposés.')
            QMessageBox.information(self,'Détection terminée',
                f'{len(cuts)} changement(s) détecté(s).\\n{self.segments.rowCount()} segments proposés dans le tableau.\\n'
                'Vérifie les bornes avant export : une transition progressive peut ne pas correspondre à une vraie coupe.')
        except subprocess.TimeoutExpired:
            QMessageBox.warning(self,'Détection de scènes','Analyse interrompue après 30 minutes.')
        except Exception as e:
            QMessageBox.critical(self,'Détection de scènes',str(e))
    def thumbnails(self):
        if not self.source:return
        out=QFileDialog.getExistingDirectory(self,'Dossier des vignettes')
        if not out:return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if exe:self.run_tool([exe,'-hide_banner','-y','-i',self.source,'-vf','fps=1/10,scale=320:-1','-q:v','3',str(Path(out)/'thumb_%04d.jpg')],'Génération des vignettes')
    def extract_audio(self):
        if not self.source:return
        out,_=QFileDialog.getSaveFileName(self,'Extraire audio',str(Path(self.source).with_suffix('.mka')),'Audio (*.mka *.m4a *.mp3 *.wav)')
        if not out:return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if exe:self.run_tool([exe,'-hide_banner','-y','-i',self.source,'-vn','-map','0:a?','-c:a','copy',out],'Extraction audio')
    def extract_subtitles(self):
        if not self.source:return
        try:
            data=probe(self.source,self.ffprobe_getter())
            tracks=[x for x in data.get('streams',[]) if x.get('codec_type')=='subtitle']
            if not tracks:
                QMessageBox.information(self,'Sous-titres','Aucune piste de sous-titres intégrée.'); return
            choices=[f"Flux {x.get('index')} — {x.get('codec_name','?')} — {x.get('tags',{}).get('language','und')}" for x in tracks]
            choice,ok=QInputDialog.getItem(self,'Choisir la piste','Piste à extraire :',choices,0,False)
            if not ok:return
            idx=tracks[choices.index(choice)].get('index')
            out,_=QFileDialog.getSaveFileName(self,'Enregistrer les sous-titres',str(Path(self.source).with_suffix('.srt')),'Sous-titres (*.srt *.ass *.vtt)')
            if not out:return
            exe=find_binary('ffmpeg',self.ffmpeg_getter())
            if exe:
                codec={'.ass':'ass','.vtt':'webvtt'}.get(Path(out).suffix.lower(),'srt')
                self.run_tool([exe,'-hide_banner','-y','-i',self.source,'-map',f'0:{idx}','-c:s',codec,out],'Extraction des sous-titres')
        except Exception as e: QMessageBox.critical(self,'Extraction sous-titres',str(e))

    def join_videos(self):
        files,_=QFileDialog.getOpenFileNames(self,'Choisir les vidéos/segments dans l’ordre souhaité','','Vidéos (*.mkv *.mp4 *.mov *.ts);;Tous les fichiers (*)')
        if len(files)<2:
            if files: QMessageBox.information(self,'Assemblage','Sélectionne au moins deux fichiers.')
            return
        out,_=QFileDialog.getSaveFileName(self,'Enregistrer la vidéo assemblée',str(Path(files[0]).with_name(Path(files[0]).stem+'_assemble.mkv')),'Matroska (*.mkv)')
        if not out:return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if not exe: QMessageBox.warning(self,'FFmpeg','FFmpeg introuvable.'); return
        manifest=None
        try:
            def quote(path):
                return str(Path(path).resolve()).replace('\\','/').replace("'", "'\\''")
            with tempfile.NamedTemporaryFile('w',encoding='utf-8',suffix='.ffconcat',delete=False) as f:
                manifest=f.name
                for path in files: f.write("file '"+quote(path)+"'\n")
            self.run_tool([exe,'-hide_banner','-y','-f','concat','-safe','0','-i',manifest,'-map','0','-c','copy',out],'Assemblage sans réencodage')
        except Exception as e:
            QMessageBox.critical(self,'Assemblage',str(e))
        finally:
            if manifest:
                try: os.unlink(manifest)
                except OSError: pass


    def compare_quality(self):
        if not self.source:
            QMessageBox.information(self,'Comparaison qualité','Ouvre d’abord la vidéo source dans l’onglet Studio.')
            return
        encoded,_=QFileDialog.getOpenFileName(self,'Choisir la vidéo encodée à comparer','','Vidéos (*.*)')
        if not encoded:return
        try:
            ref=probe(self.source,self.ffprobe_getter())
            dist=probe(encoded,self.ffprobe_getter())
            rv=next((x for x in ref.get('streams',[]) if x.get('codec_type')=='video'),None)
            dv=next((x for x in dist.get('streams',[]) if x.get('codec_type')=='video'),None)
            if not rv or not dv: raise RuntimeError('Une des vidéos ne contient pas de piste vidéo.')
            rsize=(rv.get('width'),rv.get('height')); dsize=(dv.get('width'),dv.get('height'))
            if rsize != dsize:
                raise RuntimeError(f'Résolutions différentes : source {rsize[0]}×{rsize[1]}, encodage {dsize[0]}×{dsize[1]}. Les métriques nécessitent ici une résolution identique.')
            exe=find_binary('ffmpeg',self.ffmpeg_getter())
            if not exe: raise RuntimeError('FFmpeg introuvable.')
            # SSIM et PSNR sont calculés sur la durée commune des deux vidéos.
            graph=('[0:v:0]setpts=PTS-STARTPTS,format=yuv420p,split=2[r1][r2];'
                   '[1:v:0]setpts=PTS-STARTPTS,format=yuv420p,split=2[d1][d2];'
                   '[r1][d1]ssim;[r2][d2]psnr')
            cmd=[exe,'-hide_banner','-i',self.source,'-i',encoded,
                 '-filter_complex',graph,'-an','-f','null','-']
            self.log.append('Calcul SSIM et PSNR en cours…')
            p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800)
            output=p.stderr+'\n'+p.stdout
            if p.returncode:
                raise RuntimeError(output[-3500:])
            ssim_matches=re.findall(r'All:\s*([0-9.]+)',output)
            psnr_matches=re.findall(r'average:\s*([0-9.]+)',output)
            if not ssim_matches and not psnr_matches:
                raise RuntimeError('FFmpeg n’a pas retourné les métriques attendues. Vérifie les codecs et la version de FFmpeg.')
            lines=[f'Source : {Path(self.source).name}',f'Encodage : {Path(encoded).name}',
                   f'Résolution comparée : {rsize[0]} × {rsize[1]}',
                   'Durée analysée : durée commune des deux fichiers']
            if ssim_matches: lines.append(f'SSIM global : {float(ssim_matches[-1]):.6f} (plus proche de 1 = meilleure similarité)')
            if psnr_matches: lines.append(f'PSNR moyen : {float(psnr_matches[-1]):.2f} dB (plus élevé = meilleure fidélité)')
            lines.append('Attention : ces métriques sont des indicateurs techniques, pas une mesure parfaite de la qualité perçue.')
            report='\n'.join(lines)
            self.log.append(report)
            QMessageBox.information(self,'Comparaison qualité',report)
        except subprocess.TimeoutExpired:
            QMessageBox.warning(self,'Comparaison qualité','Le calcul a dépassé 30 minutes et a été interrompu.')
        except Exception as e:
            QMessageBox.critical(self,'Comparaison qualité',str(e))

    def verify_file(self):
        if not self.source:return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if exe:self.run_tool([exe,'-v','error','-i',self.source,'-f','null','-'],'Vérification intégrité')

    def encoded_preview(self):
        if not self.source: return
        exe=find_binary('ffmpeg',self.ffmpeg_getter())
        if not exe: QMessageBox.warning(self,'FFmpeg','FFmpeg introuvable.'); return
        out=str(Path(tempfile.gettempdir())/'transcodestudio_encoded_preview.mp4')
        start=self.player.position()/1000 if self.player else self.start.value()
        # Extrait réellement encodé par FFmpeg, indépendant du job principal pour ne pas altérer sa sortie.
        cmd=[exe,'-hide_banner','-y','-ss',str(start),'-i',self.source,'-t','10','-map','0:v:0?','-map','0:a:0?','-c:v','libx264','-preset','veryfast','-crf','23','-c:a','aac','-movflags','+faststart',out]
        try:
            self.log.append('Génération d’un aperçu encodé de 10 secondes…')
            p=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=180)
            if p.returncode: raise RuntimeError(p.stderr[-2500:])
            if self.player:self.player.setSource(QUrl.fromLocalFile(out)); self.player.play()
            self.log.append('Aperçu encodé prêt. Il s’agit d’un encodage de contrôle indépendant, pas du flux final en cours.')
        except Exception as e: QMessageBox.warning(self,'Aperçu encodé',str(e))

    def media_info(self):
        if not self.source:return
        try:self.log.append(json.dumps(probe(self.source,self.ffprobe_getter()),indent=2,ensure_ascii=False))
        except Exception as e:QMessageBox.critical(self,'Informations',str(e))
