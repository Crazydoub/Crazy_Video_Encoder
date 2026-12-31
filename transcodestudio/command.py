"""Formats de sortie, réglages et construction des commandes FFmpeg (sans Qt)."""
from __future__ import annotations

import os
import re
import shlex
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from .engine import MediaFile, Stream, require_binary

# ── Conteneurs ────────────────────────────────────────────────────────────────
# video / audio : familles de codecs acceptées ; subs : mode des sous-titres.


@dataclass(frozen=True)
class Container:
    label: str
    ext: str
    video: tuple[str, ...]
    audio: tuple[str, ...]
    default_audio: str
    subs: str = ""            # "mkv" | "mp4" | "webm" | ""
    multi_audio: bool = True


_ANY_AUDIO = ("aac", "opus", "mp3", "ac3", "eac3", "flac", "pcm_s16le", "vorbis", "dts", "truehd",
              "pcm_s24le", "mp2", "alac")
CONTAINERS: dict[str, Container] = {
    "mkv": Container("MKV — universel", "mkv", ("h264", "hevc", "av1", "vp9", "vp8", "mpeg4", "mpeg2video", "prores", "vc1"),
                     _ANY_AUDIO, "aac", "mkv"),
    "mp4": Container("MP4 — compatible partout", "mp4", ("h264", "hevc", "av1", "vp9", "mpeg4", "mpeg2video"),
                     ("aac", "mp3", "ac3", "eac3", "opus", "flac", "alac"), "aac", "mp4"),
    "mov": Container("MOV — montage / Apple", "mov", ("h264", "hevc", "mpeg4", "prores"),
                     ("aac", "mp3", "ac3", "pcm_s16le", "pcm_s24le", "alac"), "aac", "mp4"),
    "m4v": Container("M4V", "m4v", ("h264", "hevc", "mpeg4"), ("aac", "ac3", "mp3"), "aac", "mp4"),
    "webm": Container("WebM — web", "webm", ("vp9", "av1", "vp8"), ("opus", "vorbis"), "libopus", "webm"),
    "avi": Container("AVI — anciens lecteurs", "avi", ("mpeg4", "h264"), ("mp3", "ac3", "pcm_s16le"), "libmp3lame"),
    "ts": Container("MPEG-TS — diffusion", "ts", ("h264", "hevc", "mpeg2video"), ("aac", "mp3", "ac3", "eac3", "mp2"), "aac"),
    "flv": Container("FLV — streaming", "flv", ("h264",), ("aac", "mp3"), "aac", multi_audio=False),
    "gif": Container("GIF animé", "gif", ("gif",), (), ""),
    # Audio seul
    "mp3": Container("MP3 (audio)", "mp3", (), ("mp3",), "libmp3lame", multi_audio=False),
    "m4a": Container("M4A / AAC (audio)", "m4a", (), ("aac", "alac"), "aac"),
    "opus": Container("Opus (audio)", "opus", (), ("opus",), "libopus", multi_audio=False),
    "ogg": Container("OGG Vorbis (audio)", "ogg", (), ("vorbis", "opus", "flac"), "libvorbis", multi_audio=False),
    "flac": Container("FLAC sans perte (audio)", "flac", (), ("flac",), "flac", multi_audio=False),
    "wav": Container("WAV PCM (audio)", "wav", (), ("pcm_s16le", "pcm_s24le"), "pcm_s16le", multi_audio=False),
    "ac3": Container("AC-3 (audio)", "ac3", (), ("ac3",), "ac3", multi_audio=False),
    "mka": Container("MKA multipiste (audio)", "mka", (), _ANY_AUDIO, "flac"),
}

# ── Encodeurs vidéo ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class VideoEncoder:
    label: str
    family: str
    default_quality: int = 23
    quality_range: tuple[int, int] = (0, 51)


VIDEO_ENCODERS: dict[str, VideoEncoder] = {
    "libx265": VideoEncoder("H.265, processeur", "hevc", 23),
    "hevc_nvenc": VideoEncoder("H.265, NVIDIA", "hevc", 25),
    "hevc_qsv": VideoEncoder("H.265, Intel", "hevc", 25, (1, 51)),
    "hevc_amf": VideoEncoder("H.265, AMD", "hevc", 24),
    "libx264": VideoEncoder("H.264, processeur", "h264", 21),
    "h264_nvenc": VideoEncoder("H.264, NVIDIA", "h264", 23),
    "h264_qsv": VideoEncoder("H.264, Intel", "h264", 23, (1, 51)),
    "h264_amf": VideoEncoder("H.264, AMD", "h264", 22),
    "libsvtav1": VideoEncoder("AV1, processeur", "av1", 30, (1, 63)),
    "av1_nvenc": VideoEncoder("AV1, NVIDIA", "av1", 30),
    "av1_qsv": VideoEncoder("AV1, Intel", "av1", 28, (1, 51)),
    "av1_amf": VideoEncoder("AV1, AMD", "av1", 30),
    "libvpx-vp9": VideoEncoder("VP9, processeur", "vp9", 31, (0, 63)),
    "mpeg4": VideoEncoder("MPEG-4 (Xvid/DivX)", "mpeg4", 4, (1, 31)),
    "mpeg2video": VideoEncoder("MPEG-2", "mpeg2video", 4, (1, 31)),
    "prores_ks": VideoEncoder("Apple ProRes 422 — montage", "prores", 2, (0, 3)),
    "copy": VideoEncoder("Copier sans réencoder", "copy"),
}

AUDIO_ENCODERS: dict[str, tuple[str, str]] = {   # id → (libellé, famille)
    "copy": ("Copier (sans perte)", "copy"),
    "aac": ("AAC", "aac"),
    "libopus": ("Opus", "opus"),
    "libmp3lame": ("MP3", "mp3"),
    "ac3": ("AC-3 (Dolby Digital)", "ac3"),
    "eac3": ("E-AC-3", "eac3"),
    "libvorbis": ("Vorbis", "vorbis"),
    "flac": ("FLAC (sans perte)", "flac"),
    "alac": ("ALAC (sans perte)", "alac"),
    "pcm_s16le": ("PCM 16 bits", "pcm_s16le"),
    "pcm_s24le": ("PCM 24 bits", "pcm_s24le"),
}
LOSSLESS_AUDIO = {"flac", "alac", "pcm_s16le", "pcm_s24le"}


@dataclass
class Settings:
    """Réglages de sortie, communs à tous les fichiers (et enregistrables en profil)."""
    container: str = "mkv"
    video_encoder: str = "libx265"
    rate_mode: str = "quality"          # quality | bitrate | size
    target_mb: int = 1500               # taille visée en Mo (mode « size »)
    quality: int = 23
    video_bitrate: int = 5000           # kbit/s
    speed: str = "balanced"             # fast | balanced | slow
    audio_encoder: str = "aac"
    audio_bitrate: int = 192            # kbit/s
    audio_channels: int = 0             # 0 = source
    height: int = 0                     # 0 = source
    fps: str = ""
    ten_bit: bool = False
    tonemap: bool = False
    deinterlace: bool = False
    crop: str = ""
    rotate: int = 0
    grayscale: bool = False
    denoise: str = ""
    sharpen: str = ""
    keep_metadata: bool = True
    keep_chapters: bool = True
    hw_decode: bool = True
    extra: str = ""
    # Réglages experts : vide ou zéro = laisser l'encodeur décider.
    preset: str = ""
    tune: str = ""
    profile: str = ""
    level: str = ""
    gop: int = 0
    bframes: int = -1
    refs: int = 0
    maxrate: int = 0                    # kbit/s
    bufsize: int = 0                    # kbit
    lookahead: int = 0
    multipass: str = ""
    temporal_aq: bool = False
    sample_rate: int = 0
    volume: int = 0                     # dB
    normalize: bool = False
    threads: int = 0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name: f.type for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


@dataclass
class Selection:
    """Choix propres à un fichier : pistes, sous-titres, découpe."""
    audio: list[int] = field(default_factory=list)              # index de flux inclus
    default_audio: int | None = None
    subtitles: dict[int, str] = field(default_factory=dict)     # index → "keep" | "burn"
    external_subs: list[str] = field(default_factory=list)
    burn_external: str = ""
    start: float = 0.0
    end: float = 0.0                                            # 0 = fin du fichier

    @classmethod
    def everything(cls, media: MediaFile) -> "Selection":
        audio = [s.index for s in media.audio]
        default = next((s.index for s in media.audio if s.default), audio[0] if audio else None)
        return cls(audio=audio, default_audio=default, subtitles={s.index: "keep" for s in media.subtitles})


def output_duration(media: MediaFile, sel: Selection) -> float:
    end = sel.end if sel.end > 0 else media.duration
    if media.duration > 0:
        end = min(end, media.duration)
    return max(0.0, end - sel.start)


_X26X = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
_NVENC = ("p1", "p2", "p3", "p4", "p5", "p6", "p7")


def encoder_options(encoder: str) -> dict[str, tuple[str, ...]]:
    """Réglages experts réellement acceptés par un encodeur (valeurs possibles, () = nombre libre)."""
    options: dict[str, tuple[str, ...]] = {}
    if encoder in ("libx264", "libx265"):
        options = {"preset": _X26X, "gop": (), "bframes": (), "refs": (), "maxrate": (), "bufsize": ()}
        options["tune"] = (("film", "animation", "grain", "stillimage", "fastdecode", "zerolatency")
                           if encoder == "libx264" else ("grain", "animation", "fastdecode", "zerolatency"))
        if encoder == "libx264":
            options |= {"profile": ("baseline", "main", "high"), "level": ("3.0", "3.1", "4.0", "4.1", "5.0", "5.1")}
    elif encoder.endswith("_nvenc"):
        options = {"preset": _NVENC, "tune": ("hq", "ll", "ull"), "gop": (), "bframes": (), "maxrate": (),
                   "bufsize": (), "lookahead": (), "multipass": ("disabled", "qres", "fullres"),
                   "temporal_aq": ()}
        if encoder == "h264_nvenc":
            options |= {"profile": ("baseline", "main", "high"), "level": ("3.0", "3.1", "4.0", "4.1", "5.0", "5.1")}
    elif encoder.endswith("_qsv"):
        options = {"preset": ("veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"), "gop": (),
                   "bframes": (), "maxrate": (), "bufsize": ()}
    elif encoder == "libsvtav1":
        options = {"preset": tuple(str(n) for n in range(2, 14)), "gop": ()}
    elif encoder in ("libvpx-vp9", "mpeg4", "mpeg2video", "h264_amf", "hevc_amf", "av1_amf"):
        options = {"gop": (), "maxrate": (), "bufsize": ()}
    if encoder != "copy" and not encoder.endswith(("_nvenc", "_qsv", "_amf")):
        options["threads"] = ()
    return options


# ── Taille visée ─────────────────────────────────────────────────────────────

def audio_rate(media: MediaFile, sel: Selection, s: Settings) -> float:
    """Débit total attendu des pistes audio retenues, en bit/s."""
    cont = CONTAINERS[s.container]
    tracks = sel.audio if cont.audio else []
    total = 0.0
    for index in tracks if cont.multi_audio else tracks[:1]:
        stream = media.stream(index)
        encoder = track_audio_encoder(stream, s)
        if encoder == "copy":
            total += stream.bit_rate or 192000
        elif encoder in LOSSLESS_AUDIO:
            channels = s.audio_channels or stream.channels or 2
            rate = s.sample_rate or stream.sample_rate or 48000
            total += rate * channels * (24 if "24" in encoder else 16) * (1 if encoder.startswith("pcm") else 0.6)
        else:
            total += s.audio_bitrate * 1000
    return total


def target_bitrate(media: MediaFile, sel: Selection, s: Settings) -> int:
    """Débit vidéo (kbit/s) pour que le fichier complet fasse « target_mb » Mo (1 Mo = 1024² octets)."""
    duration = output_duration(media, sel)
    if duration <= 0:
        return 0
    return int((s.target_mb * 1024 * 1024 * 8 * 0.99 / duration - audio_rate(media, sel, s)) / 1000)


# ── Compatibilité ────────────────────────────────────────────────────────────

def encoder_fits(encoder: str, container: str) -> bool:
    if encoder == "copy":
        return bool(CONTAINERS[container].video)
    return VIDEO_ENCODERS[encoder].family in CONTAINERS[container].video


def audio_fits(encoder: str, container: str) -> bool:
    if encoder == "copy":
        return bool(CONTAINERS[container].audio)
    return AUDIO_ENCODERS[encoder][1] in CONTAINERS[container].audio


def track_audio_encoder(stream: Stream, settings: Settings) -> str:
    """Encodeur réellement appliqué à une piste (repli si la copie est impossible)."""
    cont = CONTAINERS[settings.container]
    wanted = settings.audio_encoder
    if wanted == "copy":
        downmix = settings.audio_channels and stream.channels > settings.audio_channels
        return "copy" if stream.codec in cont.audio and not downmix else cont.default_audio
    return wanted if audio_fits(wanted, settings.container) else cont.default_audio


def subtitle_codec(codec: str, container: str) -> str | None:
    """Codec de sortie d'une piste de sous-titres, ou None si le conteneur ne l'accepte pas."""
    mode = CONTAINERS[container].subs
    text = codec not in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub")
    if mode == "mkv":
        if codec == "mov_text":
            return "srt"
        return "srt" if codec == "external" else "copy"
    if mode == "mp4":
        return "mov_text" if text else None
    if mode == "webm":
        return "webvtt" if text else None
    return None


def quality_word(encoder: str, value: int) -> str:
    """Ce que vaut une valeur CRF / CQ pour cet encodeur, en clair (valeur basse = meilleure image)."""
    info = VIDEO_ENCODERS[encoder]
    low, high = info.quality_range
    gap = value - info.default_quality
    step = (high - info.default_quality) / 28          # 1.0 pour l'échelle 0-51 de x265
    if gap <= -7 * step:
        return "maximale, fichier très gros"
    if gap <= -3 * step:
        return "très haute"
    if gap <= 3 * step:
        return "haute, conseillée"
    if gap <= 7 * step:
        return "correcte"
    if gap <= 12 * step:
        return "faible"
    return "très mauvaise"


def check(media: MediaFile, sel: Selection, settings: Settings) -> tuple[list[str], list[str]]:
    """Retourne (erreurs bloquantes, avertissements)."""
    errors: list[str] = []
    warnings: list[str] = []
    cont = CONTAINERS[settings.container]
    video = media.video

    if sel.end > 0 and sel.end <= sel.start:
        errors.append("La fin de la découpe doit être après le début.")
    if media.duration and sel.start >= media.duration:
        errors.append("Le début de la découpe dépasse la durée du fichier.")

    if not cont.video:
        if not sel.audio:
            errors.append("Sortie audio : sélectionne au moins une piste audio.")
    elif video is None:
        if settings.container == "gif" or not sel.audio:
            errors.append("Ce fichier n'a pas de piste vidéo : choisis un format audio.")
    elif settings.container != "gif":      # le GIF a son propre encodeur, toujours réencodé
        if settings.video_encoder == "copy":
            if video.codec not in cont.video:
                errors.append(f"Le codec vidéo source « {video.codec} » ne peut pas être copié en {cont.ext.upper()}.")
            if _needs_filters(sel, settings):
                errors.append("Les filtres, le redimensionnement et l'incrustation exigent de réencoder la vidéo.")
        elif not encoder_fits(settings.video_encoder, settings.container):
            errors.append(f"{VIDEO_ENCODERS[settings.video_encoder].label} n'est pas compatible avec {cont.ext.upper()}.")
        if video.is_hdr and not settings.tonemap and settings.video_encoder != "copy":
            family = VIDEO_ENCODERS[settings.video_encoder].family
            if not settings.ten_bit or family == "h264":
                warnings.append("Source HDR : active la conversion HDR → SDR, ou garde le 10 bits en H.265/AV1.")

    if (cont.video and video and settings.rate_mode == "size" and settings.video_encoder != "copy"
            and settings.container != "gif" and media.duration and target_bitrate(media, sel, settings) < 50):
        errors.append("Taille visée trop petite pour cette durée : augmente-la ou réduis le son.")

    if (cont.video and video and settings.rate_mode == "quality" and settings.container != "gif"
            and settings.video_encoder not in ("copy", "prores_ks")
            and quality_word(settings.video_encoder, settings.quality) in ("faible", "très mauvaise")):
        warnings.append(f"Qualité d'image {quality_word(settings.video_encoder, settings.quality)} : "
                        "pousse le curseur « Qualité » vers la droite.")

    if sel.audio and cont.audio:
        if settings.audio_encoder == "copy":
            for index in sel.audio:
                stream = media.stream(index)
                used = track_audio_encoder(stream, settings)
                if used != "copy":
                    warnings.append(f"Piste audio {stream.codec} non copiable en {cont.ext.upper()} : réencodée en "
                                    f"{AUDIO_ENCODERS[used][0]}.")
        elif not audio_fits(settings.audio_encoder, settings.container):
            warnings.append(f"Codec audio remplacé par {AUDIO_ENCODERS[cont.default_audio][0]} "
                            f"pour le format {cont.ext.upper()}.")
        if not cont.multi_audio and len(sel.audio) > 1:
            if cont.video:
                warnings.append(f"{cont.ext.upper()} n'accepte qu'une piste audio : seule la première est conservée.")
            else:
                warnings.append("Un fichier distinct sera créé pour chaque piste audio.")

    if cont.video:
        for index, mode in sel.subtitles.items():
            stream = media.stream(index)
            if mode == "keep" and subtitle_codec(stream.codec, settings.container) is None:
                warnings.append(f"Sous-titre {stream.language} ({stream.codec}) non accepté en {cont.ext.upper()} : ignoré. "
                                "Choisis MKV ou incruste-le.")
        if sel.external_subs and not cont.subs:
            warnings.append(f"{cont.ext.upper()} n'accepte pas de sous-titres : les fichiers externes sont ignorés.")
    return errors, list(dict.fromkeys(warnings))


def _burned(sel: Selection) -> int | None:
    return next((i for i, mode in sel.subtitles.items() if mode == "burn"), None)


def _needs_filters(sel: Selection, s: Settings) -> bool:
    return bool(s.height or s.fps or s.tonemap or s.deinterlace or s.crop or s.rotate or s.grayscale
                or s.denoise or s.sharpen or _burned(sel) is not None or sel.burn_external)


# ── Construction ─────────────────────────────────────────────────────────────

def filter_escape(path: str) -> str:
    """Double échappement exigé par les filtres FFmpeg (valeur puis graphe)."""
    value = str(path).replace("\\", "/")
    value = re.sub(r"([\\':])", r"\\\1", value)
    return re.sub(r"([\\'\[\],;])", r"\\\1", value)


def _video_filters(media: MediaFile, sel: Selection, s: Settings) -> list[str]:
    filters: list[str] = []
    if s.deinterlace:
        filters.append("bwdif=mode=send_frame")
    if s.crop:
        filters.append(f"crop={s.crop}")
    if s.tonemap:
        filters += ["zscale=transfer=linear:npl=100", "format=gbrpf32le", "zscale=primaries=bt709",
                    "tonemap=tonemap=hable:desat=0", "zscale=transfer=bt709:matrix=bt709:range=tv",
                    "format=yuv420p10le"]
    if s.height:
        # Réduit seulement : jamais d'agrandissement implicite.
        filters.append(f"scale=-2:'min({s.height},ih)':flags=lanczos")
    if s.rotate == 90:
        filters.append("transpose=clock")
    elif s.rotate == 180:
        filters += ["hflip", "vflip"]
    elif s.rotate == 270:
        filters.append("transpose=cclock")
    if s.denoise:
        filters.append(f"hqdn3d={s.denoise}")
    if s.sharpen:
        filters.append(f"unsharp={s.sharpen}")
    if s.grayscale:
        filters.append("hue=s=0")

    text_sub = None
    burned = _burned(sel)
    if sel.burn_external:
        text_sub = f"subtitles=filename={filter_escape(sel.burn_external)}"
    elif burned is not None and media.stream(burned).is_text_subtitle:
        position = [x.index for x in media.subtitles].index(burned)
        text_sub = f"subtitles=filename={filter_escape(media.path)}:si={position}"
    if text_sub:
        # Avec -ss, les horodatages repartent de zéro : on les recale le temps du rendu.
        if sel.start:
            filters += [f"setpts=PTS+{sel.start:.3f}/TB", text_sub, f"setpts=PTS-{sel.start:.3f}/TB"]
        else:
            filters.append(text_sub)
    if s.fps:
        filters.append(f"fps={s.fps}")
    return filters


def pixel_format(encoder: str, s: Settings) -> str:
    family = VIDEO_ENCODERS[encoder].family
    if family == "prores":
        return "yuv422p10le"
    if s.ten_bit and family in ("hevc", "av1", "vp9"):
        return "p010le" if encoder.endswith(("_nvenc", "_qsv", "_amf")) else "yuv420p10le"
    if encoder.endswith(("_qsv", "_amf")):
        return "nv12"
    return "yuv420p"


def _expert_args(s: Settings) -> list[str]:
    allowed = encoder_options(s.video_encoder)
    args: list[str] = []
    for name, flag in (("tune", "-tune"), ("profile", "-profile:v"), ("level", "-level"), ("gop", "-g"),
                       ("refs", "-refs"), ("lookahead", "-rc-lookahead"), ("multipass", "-multipass"),
                       ("threads", "-threads")):
        value = getattr(s, name)
        if value and name in allowed and (not allowed[name] or value in allowed[name]):
            args += [flag, str(value)]
    if s.bframes >= 0 and "bframes" in allowed:
        args += ["-bf", str(s.bframes)]
    if s.temporal_aq and "temporal_aq" in allowed:
        args += ["-temporal-aq", "1"]
    if s.maxrate and "maxrate" in allowed:
        args += ["-maxrate", f"{s.maxrate}k", "-bufsize", f"{s.bufsize or s.maxrate * 2}k"]
    return args


def video_args(s: Settings) -> list[str]:
    enc, q = s.video_encoder, s.quality
    by_speed = lambda fast, balanced, slow: {"fast": fast, "balanced": balanced, "slow": slow}[s.speed]
    bitrate = s.rate_mode == "bitrate"
    rate = [f"-b:v", f"{s.video_bitrate}k"]
    args = ["-c:v", enc]
    if enc in ("libx264", "libx265"):
        args += ["-preset", by_speed("veryfast", "medium", "slow")]
        args += rate if bitrate else ["-crf", str(q)]
    elif enc == "libsvtav1":
        args += ["-preset", by_speed("10", "8", "5")]
        args += rate if bitrate else ["-crf", str(q)]
    elif enc == "libvpx-vp9":
        args += ["-deadline", "good", "-cpu-used", by_speed("4", "2", "1"), "-row-mt", "1"]
        args += rate if bitrate else ["-crf", str(q), "-b:v", "0"]
    elif enc.endswith("_nvenc"):
        args += ["-preset", by_speed("p2", "p5", "p7"), "-tune", "hq", "-rc", "vbr", "-spatial-aq", "1"]
        if bitrate:
            args += rate + ["-maxrate", f"{int(s.video_bitrate * 1.5)}k", "-bufsize", f"{s.video_bitrate * 2}k"]
        else:
            # Sans « -b:v 0 », NVENC plafonne à 2 Mbit/s et ignore en partie le CQ.
            args += ["-cq", str(q), "-b:v", "0"]
    elif enc.endswith("_qsv"):
        args += ["-preset", by_speed("veryfast", "medium", "slower")]
        args += rate if bitrate else ["-global_quality", str(q)]
    elif enc.endswith("_amf"):
        args += ["-quality", by_speed("speed", "balanced", "quality")]
        args += ["-rc", "vbr_peak"] + rate if bitrate else ["-rc", "cqp", "-qp_i", str(q), "-qp_p", str(q)]
    elif enc == "prores_ks":
        args += ["-profile:v", str(q)]
    else:   # mpeg4, mpeg2video
        args += rate if bitrate else ["-q:v", str(q)]
    if enc == "libvpx-vp9" and s.maxrate and not bitrate:
        args[args.index("-b:v") + 1] = f"{s.maxrate}k"      # VP9 refuse un plafond avec « -b:v 0 »
    # Un preset expert remplace celui déduit de la vitesse ; FFmpeg retient la dernière valeur.
    if s.preset and s.preset in encoder_options(enc).get("preset", ()):
        args[args.index("-preset") + 1] = s.preset
    return args + _expert_args(s)


def _audio_args(media: MediaFile, sel: Selection, s: Settings, tracks: list[int]) -> list[str]:
    args: list[str] = []
    for out, index in enumerate(tracks):
        stream = media.stream(index)
        encoder = track_audio_encoder(stream, s)
        args += [f"-c:a:{out}", encoder]
        if encoder == "copy":
            continue
        chain = []
        if s.volume:
            chain.append(f"volume={s.volume}dB")
        if s.normalize:
            chain.append("loudnorm=I=-16:TP=-1.5:LRA=11")
            chain.append(f"aresample={s.sample_rate or 48000}")      # loudnorm sort en 192 kHz
        channels = s.audio_channels if s.audio_channels and stream.channels > s.audio_channels else 0
        limit = {"libmp3lame": 2, "ac3": 6, "eac3": 6}.get(encoder)
        if limit and (channels or stream.channels) > limit:
            channels = limit
        if channels:
            args += [f"-ac:a:{out}", str(channels)]
        if encoder == "libopus":
            # libopus refuse les dispositions « 5.1(side) » courantes sur les films.
            chain.append("aformat=channel_layouts=7.1|5.1|stereo|mono")
        if chain:
            args += [f"-filter:a:{out}", ",".join(chain)]
        if s.sample_rate and encoder != "libopus":                   # Opus impose 48 kHz
            args += [f"-ar:a:{out}", str(s.sample_rate)]
        if encoder not in LOSSLESS_AUDIO:
            args += [f"-b:a:{out}", f"{s.audio_bitrate}k"]
    return args


def build_command(media: MediaFile, sel: Selection, s: Settings, output: str) -> list[str]:
    errors, _ = check(media, sel, s)
    if errors:
        raise ValueError("\n".join(errors))
    if s.rate_mode == "size":
        # Calculé sur la durée demandée ; « measure » fournit le débit déjà résolu.
        s = replace(s, rate_mode="bitrate", video_bitrate=max(50, target_bitrate(media, sel, s)))
    cont = CONTAINERS[s.container]
    video = media.video if cont.video else None
    copy_video = s.video_encoder == "copy" and s.container != "gif"
    encoder = "gif" if s.container == "gif" else s.video_encoder
    trim: list[str] = []
    if sel.start > 0:
        trim += ["-ss", f"{sel.start:.3f}"]
    if sel.end > 0:
        trim += ["-t", f"{output_duration(media, sel):.3f}"]

    args = [require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-v", "warning"]
    if video and s.hw_decode and encoder.endswith(("_nvenc", "_qsv", "_amf")):
        args += ["-hwaccel", "auto"]
    args += trim + ["-i", media.path]
    externals = sel.external_subs if cont.subs else []
    for sub in externals:
        args += (["-ss", f"{sel.start:.3f}"] if sel.start > 0 else []) + ["-i", sub]

    # Vidéo
    if video:
        filters = [] if copy_video else _video_filters(media, sel, s)
        burned = _burned(sel)
        bitmap = burned is not None and not media.stream(burned).is_text_subtitle
        if copy_video:
            args += ["-map", f"0:{video.index}", "-c:v", "copy"]
        else:
            head = f"[0:{video.index}]"
            if bitmap:
                # Les sous-titres image sont posés avant tout redimensionnement.
                head += f"[0:{burned}]overlay=eof_action=pass,"
            if encoder == "gif":
                chain = ",".join(filters or ["null"])
                if not s.fps:
                    chain += ",fps=12"
                graph = f"{head}{chain},split[a][b];[a]palettegen[p];[b][p]paletteuse[vout]"
                args += ["-filter_complex", graph, "-map", "[vout]", "-c:v", "gif"]
            else:
                filters += ["scale=trunc(iw/2)*2:trunc(ih/2)*2", f"format={pixel_format(encoder, s)}"]
                args += ["-filter_complex", f"{head}{','.join(filters)}[vout]", "-map", "[vout]"]
                args += video_args(s)
        if cont.ext in ("mp4", "mov", "m4v") and video_family(media, s) == "hevc":
            args += ["-tag:v", "hvc1"]

    # Audio
    tracks = list(sel.audio) if cont.audio else []
    if not cont.multi_audio:
        tracks = tracks[:1]
    for index in tracks:
        args += ["-map", f"0:{index}"]
    args += _audio_args(media, sel, s, tracks)

    # Sous-titres
    sub_out = 0
    if cont.video and cont.subs:
        for index, mode in sorted(sel.subtitles.items()):
            codec = subtitle_codec(media.stream(index).codec, s.container) if mode == "keep" else None
            if codec:
                args += ["-map", f"0:{index}", f"-c:s:{sub_out}", codec]
                sub_out += 1
        for number, sub in enumerate(externals, 1):
            args += ["-map", f"{number}:0", f"-c:s:{sub_out}", subtitle_codec("external", s.container)]
            language = re.search(r"[._ -]([a-z]{2,3})$", Path(sub).stem, re.IGNORECASE)
            if language:
                args += [f"-metadata:s:s:{sub_out}", f"language={language.group(1).lower()}"]
            sub_out += 1
        if s.container == "mkv" and sub_out:
            args += ["-map", "0:t?", "-c:t", "copy"]   # polices embarquées des sous-titres ASS

    # Métadonnées, chapitres, dispositions
    args += ["-map_metadata", "0" if s.keep_metadata else "-1",
             "-map_chapters", "0" if s.keep_chapters else "-1"]
    default = sel.default_audio if sel.default_audio in tracks else (tracks[0] if tracks else None)
    for out, index in enumerate(tracks):
        args += [f"-disposition:a:{out}", "default" if index == default else "0"]
        if not s.keep_metadata:
            args += [f"-metadata:s:a:{out}", f"language={media.stream(index).language}"]

    if cont.ext in ("mp4", "mov", "m4v", "m4a"):
        args += ["-movflags", "+faststart"]
    args += ["-max_muxing_queue_size", "2048"]
    if s.extra.strip():
        parts = shlex.split(s.extra, posix=os.name != "nt")
        args += [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]
    args += ["-progress", "pipe:1", "-nostats", str(output)]
    return args


TWO_PASS_ENCODERS = ("libx264", "libx265")


def needs_two_passes(media: MediaFile, s: Settings) -> bool:
    """Taille visée avec x264/x265 : deux passes, pour tomber juste."""
    return bool(s.rate_mode == "size" and s.video_encoder in TWO_PASS_ENCODERS and CONTAINERS[s.container].video
                and s.container != "gif" and media.video)


def two_pass(command: list[str], stats: str) -> tuple[list[str], list[str]]:
    """(analyse sans fichier produit, encodage final) à partir d'une commande en une passe."""
    body, output = command[:-1], command[-1]
    return (body + ["-pass", "1", "-passlogfile", stats, "-f", "null", "-"],
            body + ["-pass", "2", "-passlogfile", stats, output])


def pass_files(stats: str) -> list[str]:
    return [stats + suffix for suffix in ("-0.log", "-0.log.mbtree", "-0.log.cutree", "-0.log.temp",
                                          "-0.log.mbtree.temp", "-0.log.cutree.temp")]


def video_family(media: MediaFile, s: Settings) -> str:
    if s.video_encoder == "copy":
        return media.video.codec if media.video else ""
    return VIDEO_ENCODERS[s.video_encoder].family


def estimate_size(media: MediaFile, sel: Selection, s: Settings) -> tuple[float, bool]:
    """(octets, fiable). En qualité constante la taille dépend du contenu : estimation indicative."""
    cont = CONTAINERS[s.container]
    duration = output_duration(media, sel)
    total, reliable = 0.0, True
    video = media.video
    if cont.video and video:
        source = video.bit_rate or max(0.0, media.bit_rate - sum(a.bit_rate for a in media.audio))
        if s.video_encoder == "copy" and s.container != "gif":
            total += source
        elif s.rate_mode == "bitrate":
            total += s.video_bitrate * 1000
        elif s.rate_mode == "size" and s.container != "gif":
            total += max(50, target_bitrate(media, sel, s)) * 1000
            reliable = s.video_encoder in TWO_PASS_ENCODERS
        else:
            reliable = False
            enc = VIDEO_ENCODERS.get(s.video_encoder)
            family = enc.family if enc else ""
            # Bits par pixel à la qualité par défaut, corrigés de ±6 pts ≈ x2.
            bpp = {"h264": 0.09, "hevc": 0.055, "av1": 0.045, "vp9": 0.06}.get(family, 0.15)
            height = min(s.height, video.height) if s.height else video.height
            width = video.width * height / video.height if video.height else video.width
            factor = 2 ** ((enc.default_quality - s.quality) / 6) if family in ("h264", "hevc", "av1", "vp9") else 1
            total += bpp * factor * width * height * min(video.fps or 25, 120)
    total += audio_rate(media, sel, s)
    # Sans débit déclaré pour une piste copiée (fréquent en MKV : DTS-HD, FLAC…), le calcul n'est qu'une supposition.
    if cont.audio and any(track_audio_encoder(media.stream(i), s) in ("copy", *LOSSLESS_AUDIO) for i in sel.audio):
        reliable = reliable and all(media.stream(i).bit_rate and track_audio_encoder(media.stream(i), s) == "copy"
                                    for i in sel.audio)
    if cont.video and video and s.video_encoder == "copy" and s.container != "gif" and not video.bit_rate:
        reliable = False
    return duration * total / 8 * 1.01, reliable


BUILTIN_PROFILES: dict[str, dict] = {
    "Équilibré — H.265 MKV": {"container": "mkv", "video_encoder": "libx265", "quality": 23, "audio_encoder": "copy"},
    "Compatible partout — H.264 MP4": {"container": "mp4", "video_encoder": "libx264", "quality": 21, "audio_encoder": "aac"},
    "Compact — AV1 MKV": {"container": "mkv", "video_encoder": "libsvtav1", "quality": 30, "ten_bit": True,
                          "audio_encoder": "libopus", "audio_bitrate": 128},
    "Rapide GPU — H.265 NVENC": {"container": "mkv", "video_encoder": "hevc_nvenc", "quality": 25, "audio_encoder": "copy"},
    "Web — VP9 WebM": {"container": "webm", "video_encoder": "libvpx-vp9", "quality": 31,
                       "audio_encoder": "libopus", "audio_bitrate": 128},
    "Changer de conteneur (sans perte)": {"container": "mkv", "video_encoder": "copy", "audio_encoder": "copy"},
    "Extraire l'audio — MP3": {"container": "mp3", "audio_encoder": "libmp3lame", "audio_bitrate": 256},
    "Extraire l'audio — FLAC": {"container": "flac", "audio_encoder": "flac"},
}
