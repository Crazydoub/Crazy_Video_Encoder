# Crazy Videos Converter

Logiciel de réencodage vidéo et audio (Python, PySide6, FFmpeg), pour un fichier seul ou une file d'attente.
Interface en français, avec un mode Facile et un mode Expert. Version 4.0.0.

## Sommaire

- [Installation](#installation)
- [Première conversion](#première-conversion)
- [Fonctions](#fonctions)
- [Facile ou Expert](#facile-ou-expert)
- [Taille du fichier final](#taille-du-fichier-final)
- [Interface et accessibilité](#interface-et-accessibilité)
- [Raccourcis clavier](#raccourcis-clavier)
- [Comportement et limites](#comportement-et-limites)
- [Tests](#tests)
- [Exécutable](#exécutable-facultatif)

## Installation

Il faut Python 3.10+ et FFmpeg avec FFprobe (Windows : `winget install Gyan.FFmpeg`).

```bash
git clone https://github.com/Crazydoub/Crazy_Video_Encoder.git
cd Crazy_Video_Encoder
pip install -r requirements.txt
python main.py
```

Lanceurs : `run_windows.bat` sous Windows, `run_linux_macos.sh` sous Linux et macOS.

Si FFmpeg n'est pas détecté, son chemin peut être indiqué dans **Réglages**.

## Première conversion

1. Glisser des fichiers ou un dossier sur la page **Convertir**.
2. Cocher les pistes audio et les sous-titres à garder.
3. Répondre aux questions du mode Facile, ou régler le mode Expert.
4. Choisir « Encoder ce fichier », ou mettre en file puis lancer la file.

Des fichiers passés en argument (`python main.py film.mkv`) sont ajoutés au démarrage.

## Fonctions

L'application a quatre pages : **Convertir**, **File d'attente**, **Outils** et **Réglages**.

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

**Préréglages fournis** : H.265 MKV (équilibré), H.264 MP4 (compatible partout), AV1 MKV (compact), H.265 NVENC
(rapide, carte graphique), VP9 WebM (web), changement de conteneur sans perte, extraction audio MP3 ou FLAC.

**File d'attente** : encodages en parallèle, ordre modifiable, annulation, relance, vitesse, temps restant, journal.

**Outils**
- **Découper** : repérage avec image et son, segments, détection de scènes ; découpe rapide sans perte
  (calée sur l'image clé la plus proche) ou précise avec réencodage.
- **Assembler** : mettre plusieurs vidéos bout à bout.
- **Analyser** : comparaison SSIM / PSNR, vérification d'intégrité, inspection, vignettes.

## Facile ou Expert

- **Facile** : des questions en langage courant (usage, qualité, taille d'image, carte graphique), chaque réponse
  expliquée. Les usages : alléger la vidéo, lire partout, gagner un maximum de place, tenir dans une taille précise,
  changer seulement de format, garder uniquement le son.
- **Expert** : format, codecs, débit ou taille visée, preset, profil, niveau, images clés, images B, références, débit
  maximal, options NVENC, filtres, traitement du son, arguments FFmpeg libres ; une explication sous chaque réglage.

## Taille du fichier final

- Quand la taille peut être calculée de façon sûre (débit connu), elle s'affiche directement.
- Sinon elle est mesurée : jusqu'à 30 extraits d'une seconde, répartis sur toute la durée, sont encodés avec les
  réglages exacts puis extrapolés (un fichier de 30 s ou moins est encodé en entier). Aucun chiffre provisoire
  n'est affiché, et le résultat est donné avec une fourchette.
- Sur la vidéo de test 1080p x265 : 36 s de mesure, écart 0,4 %. Un autre contenu peut donner un écart plus grand.
- « Taille visée » avec x264 / x265 : deux passes, écart inférieur à 1 % sur la vidéo de test. Carte graphique et
  AV1 : une seule passe, écart plus important.

## Interface et accessibilité

- Thème clair, sombre, ou comme Windows ; trois tailles de texte.
- Barre d'aide en bas de fenêtre : description détaillée de la fonction survolée ou sélectionnée au clavier.
- Tout est utilisable au clavier.
- Contrastes des deux thèmes contrôlés par les tests (WCAG AA).
- Fenêtre étroite : les réglages de sortie passent dans un onglet.

## Raccourcis clavier

La liste est aussi affichée dans **Réglages**.

| Raccourci | Action |
|---|---|
| Ctrl + 1 à 4 | Changer de page |
| Ctrl + O | Ajouter des fichiers |
| Ctrl + Maj + O | Ajouter un dossier |
| Ctrl + Entrée | Convertir maintenant |
| Ctrl + M | Mettre en file |
| Ctrl + Maj + M | Tout mettre en file |
| Ctrl + L | Lancer la file |
| Ctrl + P | Écouter / pause |
| Alt + ← / → | Reculer / avancer de 10 s |
| Ctrl + T | Basculer clair / sombre |
| Tab / Maj + Tab | Passer d'une fonction à l'autre |

## Comportement et limites

- Aucun fichier existant n'est écrasé. L'encodage écrit dans `nom.partial.ext`, renommé après vérification.
- Une piste incompatible avec le format choisi est réencodée ou ignorée, avec un avertissement avant lancement.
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
