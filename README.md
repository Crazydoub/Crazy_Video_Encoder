# Transcode Studio

Application graphique multiplateforme de recodage vidéo, basée sur Python, PySide6, FFmpeg et FFprobe.

## Prérequis
- Python 3.10 ou plus récent
- FFmpeg récent avec FFprobe
- PySide6 (installé via `pip install -r requirements.txt`)

FFmpeg n'est volontairement pas embarqué : installe une distribution adaptée à ton système et ajoute `ffmpeg` et `ffprobe` au PATH, ou renseigne leurs chemins dans l'onglet **Moteur & paramètres**.

## Lancement
```bash
python -m venv .venv
# Windows : .venv\Scripts\activate
# Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

## Fonctions incluses
- Import multiple de fichiers et analyse via FFprobe
- Encodage et remuxage (copy) vidéo/audio
- Sélection automatique d'un encodeur H.264 matériel disponible (NVENC, QSV, AMF), avec repli CPU, ou choix manuel des codecs
- Conteneurs MP4, MKV, MOV, WebM, AVI et M4V
- CRF/CQ, preset, bitrate, résolution, FPS et pixel format
- Mapping des flux vidéo/audio/sous-titres
- Arguments FFmpeg avancés
- File d'attente, progression, journal et annulation
- Profils JSON persistants
- Détection des encodeurs et accélérations disponibles

## Limites / précautions
- Les encodeurs listés dans les menus ne sont pas forcément présents dans chaque build FFmpeg. La liste réelle est affichée dans Moteur & paramètres.
- L'accélération GPU se sélectionne explicitement en choisissant un encodeur matériel. Le logiciel n'impose pas automatiquement un encodeur matériel : cela évite de sélectionner un encodeur indisponible ou inadapté.
- Pause/reprise, prévisualisation intégrée, édition de chapitres, extraction d'images, filtres visuels assistés, presets de périphériques et installation portable des binaires sont prévus pour une version ultérieure.
- Les arguments avancés sont séparés par espaces. Pour les chemins contenant des espaces, utilise les guillemets.
- Un mappage de flux personnalisé remplace le mapping par défaut correspondant.
- Pour les sorties audio/vidéo complexes, vérifie le journal FFmpeg et teste d'abord sur un court extrait.

## Build facultatif
PyInstaller peut produire un exécutable pour la plateforme sur laquelle il est lancé :
```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name TranscodeStudio main.py
```
FFmpeg/FFprobe restent des dépendances externes à distribuer ou installer séparément.


## Gestion des pistes (mise à jour)
Après avoir sélectionné un fichier et cliqué sur **Analyser** :
- Les pistes audio et sous-titres apparaissent dans le tableau dédié.
- Décoche une piste pour l'exclure de la sortie.
- Sélectionne une piste audio et clique sur **Écouter** pour lancer une préécoute de 30 secondes via FFplay.
- Choisis le codec des sous-titres : `copy` conserve leur format source ; `mov_text` convient aux sous-titres texte dans MP4, selon compatibilité.
- Les sous-titres bitmap (PGS/VobSub) ne peuvent généralement pas être convertis en sous-titres texte par simple changement de codec.

## Estimation de taille
- Avec un débit vidéo cible, l'estimation applique la formule durée × débit total / 8, en ajoutant une marge de conteneur.
- En CRF/CQ, la taille ne peut pas être connue précisément à l'avance : elle dépend du contenu, du mouvement, du bruit, du grain, des scènes et des réglages. L'application utilise alors le débit source comme approximation et l'indique explicitement.
- Pour une estimation plus fiable, renseigne un débit vidéo cible (par ex. `5000k`). La taille réelle peut varier selon la capacité de l'encodeur à respecter ce débit et les options VBV.


## Transcode Studio V2 — Studio vidéo

La V2 ajoute un onglet Studio vidéo avec lecteur intégré via Qt Multimedia, lecture/pause/arrêt, déplacement temporel, marqueurs d'entrée/sortie, création de plusieurs segments et export par lot. Deux modes de découpe sont proposés : copie de flux (rapide, bornes dépendantes des images clés) et réencodage H.264/AAC (plus précis, plus lent). Outils additionnels : analyse des changements de scène, génération de vignettes, extraction audio, vérification de décodage et inspection JSON FFprobe.

Le bouton « Aperçu encodé 10 s » génère un extrait H.264/AAC de contrôle à la position courante. Il peut être lancé pendant qu'un encodage principal tourne, mais il s'agit d'un encodage de contrôle indépendant : ce n'est pas une lecture du flux final en direct et il utilise un profil de contrôle fixe. La lecture directe d'un fichier de sortie encore en cours d'écriture dépend du conteneur et du lecteur, et n'est pas garantie.

Dépendances : Python 3.10+, PySide6 (avec Qt Multimedia), FFmpeg et FFprobe. Les outils avancés reposent sur les exécutables FFmpeg disponibles sur le système.


### État de validation V2

Le code Python a été vérifié syntaxiquement. L'environnement de génération ne dispose pas de PySide6 ni de FFmpeg : l'interface, le lecteur multimédia et les commandes FFmpeg n'ont donc pas pu être exécutés ici. Un test sur Windows/Linux avec les versions installées de FFmpeg/Qt Multimedia reste nécessaire.


### V2.1 — stabilisation et filtres

- Ajout de filtres vidéo configurables : recadrage, rotation, désentrelacement, noir et blanc, débruitage et netteté.
- Les paramètres de filtres sont inclus dans les profils.
- Correction du risque de réutilisation des index de pistes d'un fichier sur les autres fichiers d'une file multi-fichiers.
- La file passe automatiquement au travail suivant même après une erreur.
- Annulation FFmpeg avec tentative d'arrêt forcé si le processus ne répond pas.
- Ajout d'une extraction de sous-titres intégrés.

Limites connues : l'aperçu encodé est un extrait de contrôle indépendant. Il ne constitue pas encore une prévisualisation du flux final réellement encodé en direct. La découpe sans réencodage reste dépendante des images clés ; la découpe précise réencode en H.264/AAC.

### Correctifs V2.2

- Adaptation automatique du paramètre de qualité selon l'encodeur sélectionné : NVENC utilise CQ, QSV utilise global_quality, AMF passe par un mode QP constant.
- Refus explicite des filtres vidéo lorsque le codec vidéo est réglé sur `copy`, car FFmpeg ne peut pas filtrer un flux vidéo sans le réencoder.
- Validation réelle du moteur FFmpeg dans l'environnement de développement : génération d'une vidéo de test, encodage H.264/AAC, puis inspection du fichier de sortie par FFprobe. Le test a réussi.
- L'interface PySide6 n'a pas été exécutée dans cet environnement (PySide6 absent). Les fonctions UI et le lecteur doivent encore être validés sur un poste disposant de PySide6.


### Évolutions 2.3
- Découpe multi-segments avec sorties Matroska `.mkv` et sélection explicite des flux vidéo, audio et sous-titres.
- Validation des bornes temporelles des segments.
- Assemblage de plusieurs fichiers dans l'ordre choisi, sans réencodage via le concat démultiplexeur FFmpeg. Les fichiers doivent avoir des paramètres de flux compatibles.

### Limites à connaître
- Le lecteur intégré dépend de Qt Multimedia et des codecs disponibles sur le système.
- La navigation image par image est approximative et n'est pas garantie image par image.
- L'aperçu encodé est un extrait de contrôle indépendant, pas le flux final réellement encodé en direct.
- L'assemblage sans réencodage exige des flux compatibles entre eux.
- PySide6 n'est pas installé dans l'environnement de validation : l'interface graphique n'a pas pu être lancée ici.


### Évolutions 2.4
- Barre de navigation temporelle synchronisée avec le lecteur.
- Affichage du timecode courant et de la durée totale.
- Pas de navigation image calculé à partir du framerate moyen déclaré par FFprobe, plutôt qu'une hypothèse fixe de 25 i/s.
- Déplacement du point de recherche FFmpeg avant l'entrée pour accélérer la découpe rapide ; la copie reste limitée à la précision des images clés.
- Évite d'écraser silencieusement les segments précédemment exportés en cas de collision de noms.

### Limite de précision du lecteur
Le pas de navigation est calculé à partir du framerate moyen annoncé par le conteneur. Qt Multimedia ne garantit pas une navigation image par image exacte pour toutes les vidéos, notamment en cadence variable. Pour une précision stricte, il faudra un décodeur FFmpeg image-par-image dédié.


### V2.5 — vérification automatique des sorties
- Après chaque encodage réussi, FFprobe inspecte automatiquement le fichier final.
- Vérification de l'existence, de la taille, de la durée et de la présence de flux.
- Le journal de fin indique la taille réelle, la durée et les codecs détectés.
- Les fichiers partiels sont supprimés après une annulation ou un échec FFmpeg.
- Si FFmpeg retourne un code de succès mais que le fichier final est illisible ou vide, le travail est signalé comme erreur de vérification.

Cette vérification confirme la lisibilité du conteneur et la présence de flux ; elle ne garantit pas à elle seule l'absence de défauts visuels ou audio.


### V2.6 — comparaison objective de qualité
- Nouvel outil « Comparer qualité » dans l'onglet Studio vidéo.
- Compare une source et un fichier encodé de même résolution.
- Calcule SSIM et PSNR via les filtres FFmpeg intégrés.
- Affiche les métriques et explique leur interprétation.
- La comparaison s'effectue sur la durée commune des deux fichiers.
- Une sortie dont la vérification FFprobe échoue est désormais supprimée pour éviter de laisser un fichier incomplet présenté comme exploitable.

Limites : les métriques ne sont calculées que si les deux vidéos ont la même résolution ; la comparaison n'est pas une évaluation perceptuelle complète. Le calcul peut être long sur des vidéos 4K ou longues.


### V2.7 — détection de scènes exploitable
- Le bouton de détection analyse les changements de plan avec le filtre `select` de FFmpeg.
- Réglage de sensibilité par seuil.
- Extraction des timecodes de changement de scène.
- Création automatique de segments dans le tableau de découpe.
- Filtrage des transitions trop rapprochées pour éviter les segments minuscules.
- Les segments restent modifiables avant export.

La détection automatique est heuristique : les fondus, flashs, mouvements brusques et changements de lumière peuvent être interprétés comme des changements de scène. Vérifier les bornes avant l’export.


### V2.8 — gestion HDR / colorimétrie
- Conservation de la source (défaut).
- Tone mapping HDR10 PQ / BT.2020 vers SDR Rec.709 via zscale + tonemap Hable.
- Modes d'étiquetage SDR Rec.709 et HDR10 BT.2020.
- Paramètre enregistré et restauré dans les profils.

Attention : les modes « Étiqueter » ne convertissent pas l'image ; ils changent seulement les tags de couleur. Le tone mapping suppose une source HDR10 PQ BT.2020 ; HLG et Dolby Vision nécessitent un traitement dédié. Cette fonction ne recrée pas les métadonnées dynamiques HDR10+ ou Dolby Vision.


## Version 2.9 — écoute audio navigable

La préécoute audio a été remplacée par un lecteur intégré Qt Multimedia. La piste choisie est extraite par FFmpeg dans un fichier MP3 temporaire, puis lue dans l'application. Les commandes Lire, Pause/Reprendre et Arrêter sont disponibles, avec un curseur de position permettant de naviguer dans toute la piste et un affichage du temps courant / de la durée. Le fichier temporaire est supprimé à l'arrêt ou au remplacement de la préécoute.

La lecture dépend du backend multimédia et des codecs disponibles sur le système. La conversion temporaire en MP3 évite de dépendre de la capacité du lecteur à sélectionner directement un flux audio dans le conteneur vidéo d'origine.


## Correctifs 2.9.1 — stabilité

- Détection de FFmpeg via le chemin configuré ou le PATH système pour la préécoute audio.
- Messages distincts lorsque FFmpeg ou le fichier source est introuvable.
- Décodage des messages d'erreur FFmpeg en UTF-8 avec remplacement des caractères invalides.
- Une annulation est désormais classée « Annulé » dans la file même lorsque le worker précise que le fichier partiel a été supprimé.

Validation : revue statique du code et contrôle des modifications GitHub. Le lecteur Qt Multimedia et les traitements complets doivent encore être exécutés sur un poste équipé de PySide6 et FFmpeg ; ils ne sont pas déclarés comme testés ici.


## Version 3.0 — refonte de l’interface

- Refonte visuelle sombre avec hiérarchie plus nette, contrastes renforcés, contrôles espacés et états interactifs cohérents.
- Fenêtre redimensionnable avec une taille minimale adaptée à la disposition.
- Onglet Conversion placé dans une zone défilante afin que les réglages restent accessibles même sur les écrans moins hauts.
- Panneaux de réglages et de pistes organisés dans un séparateur redimensionnable.
- Barre d’aide contextuelle persistante en bas de fenêtre : le survol ou le focus d’un réglage affiche une explication détaillée sans masquer les contrôles.
- Tableaux configurés pour le retour à la ligne et une lecture plus confortable.
- Studio vidéo rendu défilant ; commandes de découpe et outils regroupés en grille pour éviter les rangées de boutons qui débordent.
- Correction de la navigation après ajout à la file : l’application ouvre désormais l’onglet File d’attente.

La refonte a été appliquée au code source et relue statiquement. La validation visuelle et les tests d’interaction doivent encore être réalisés sur un poste Windows avec PySide6 et Qt Multimedia installés ; aucun rendu d’exécution n’est revendiqué à ce stade.
