# Crazy Videos Converter

Logiciel de réencodage vidéo et audio (Python, PySide6, FFmpeg), pour un fichier seul ou une file d'attente.

## Installation

Il faut Python 3.10+ et FFmpeg avec FFprobe (Windows : `winget install Gyan.FFmpeg`).

```bash
pip install -r requirements.txt
python main.py
```

Sous Windows, `run_windows.bat` lance l'application.

## Fonctions

**Convertir**
- Glisser-déposer de fichiers ou de dossiers, « Encoder ce fichier » ou mise en file.
- Pistes audio : inclure ou exclure, choisir la piste par défaut, préécouter avec curseur de position et image.
- Sous-titres : inclure, exclure, incruster dans l'image, ajouter un fichier externe (SRT, ASS, VTT), extraire.
- Sélection des pistes reproductible par langue sur tous les fichiers (pratique pour une série).
- Découpe début / fin par fichier.

**Formats de sortie** : MKV, MP4, MOV, M4V, WebM, AVI, MPEG-TS, FLV, GIF ; audio MP3, M4A, Opus, OGG, FLAC, WAV, AC-3, MKA.

**Encodeurs** : H.265, H.264, AV1, VP9, MPEG-4, MPEG-2, ProRes, ou copie sans réencodage. Les encodeurs GPU
(NVENC, Quick Sync, AMF) sont testés au démarrage et ne sont proposés que s'ils fonctionnent.

**Image** : résolution, cadence, 10 bits, HDR → SDR, désentrelacement, recadrage, rotation, débruitage, netteté.

**File d'attente** : encodages en parallèle, ordre modifiable, annulation, relance, vitesse, temps restant, journal.

**Outils** : découpe en segments, détection de scènes, assemblage, comparaison SSIM / PSNR, vérification
d'intégrité, inspection, vignettes.

## Interface et accessibilité

- Thème clair, sombre, ou comme Windows (Ctrl + T pour basculer) ; trois tailles de texte.
- Barre d'aide en bas de fenêtre : description détaillée de la fonction survolée ou sélectionnée au clavier.
- Tout est utilisable au clavier ; la liste des raccourcis est dans Réglages.
- Contrastes des deux thèmes contrôlés par les tests (WCAG AA).
- Fenêtre étroite : les réglages de sortie passent dans un onglet.

## Comportement

- Aucun fichier existant n'est écrasé. L'encodage écrit dans `nom.partial.ext`, renommé après vérification.
- Une piste incompatible avec le format choisi est réencodée ou ignorée, avec un avertissement avant lancement.
- La taille estimée n'est précise qu'en mode « Débit cible ».
- Le HDR dynamique (Dolby Vision, HDR10+) n'est pas recréé.
- Réglages : `~/.transcodestudio.json` ; profils : `~/.transcodestudio_profiles/`. Les profils de la version 3
  ne sont pas repris.

## Tests

```bash
pip install pytest
python -m pytest tests
```

Les tests génèrent leurs médias avec FFmpeg et encodent réellement.

## Exécutable (facultatif)

```bash
pip install pyinstaller
python build.py
```

`build.py` copie FFmpeg dans `vendor/ffmpeg/` et l'inclut dans `dist/CrazyVideosConverter/` (environ 600 Mo) :
copier ce dossier entier suffit, ni Python ni FFmpeg ne sont à installer. La version de FFmpeg incluse ici est
sous licence GPL v3 ; sa licence est jointe dans le paquet et ses obligations s'appliquent en cas de diffusion.

En lançant depuis les sources, FFmpeg est pris dans `vendor/ffmpeg/` s'il existe, sinon sur le système.
