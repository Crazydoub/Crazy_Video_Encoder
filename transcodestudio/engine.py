"""Accès à FFmpeg / FFprobe : découverte, analyse des médias, capacités réelles."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Évite l'apparition d'une console à chaque appel sous Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

TEXT_SUBTITLES = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "microdvd",
                  "subviewer", "subviewer1", "sami", "realtext", "jacosub", "mpl2", "pjs", "vplayer", "stl"}
BITMAP_SUBTITLES = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}

# Chemins personnalisés, renseignés par les réglages de l'application.
custom_paths = {"ffmpeg": "", "ffprobe": ""}


# FFmpeg livré avec le logiciel : dans le paquet autonome, sinon dans vendor/ à côté des sources.
BUNDLED_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent / "vendor")) / "ffmpeg"


def find_binary(name: str) -> str | None:
    """Ordre : chemin choisi dans Réglages, FFmpeg embarqué, puis celui du système."""
    custom = custom_paths.get(name, "")
    if custom and Path(custom).is_file():
        return str(Path(custom))
    bundled = BUNDLED_DIR / (f"{name}.exe" if os.name == "nt" else name)
    if bundled.is_file():
        return str(bundled)
    return shutil.which(name)


def require_binary(name: str) -> str:
    exe = find_binary(name)
    if not exe:
        raise RuntimeError(f"{name} est introuvable. Installe FFmpeg ou indique son chemin dans Réglages.")
    return exe


def run(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)


def _number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _ratio(value: str | None) -> float:
    try:
        num, den = str(value).split("/")
        return float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


@dataclass
class Stream:
    index: int
    kind: str                 # video | audio | subtitle | attachment | data
    codec: str
    language: str = "und"
    title: str = ""
    channels: int = 0
    layout: str = ""
    sample_rate: int = 0
    bit_rate: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    pix_fmt: str = ""
    color_transfer: str = ""
    default: bool = False
    forced: bool = False
    attached_pic: bool = False

    @property
    def is_text_subtitle(self) -> bool:
        return self.codec in TEXT_SUBTITLES

    @property
    def is_hdr(self) -> bool:
        return self.color_transfer in ("smpte2084", "arib-std-b67")


@dataclass
class MediaFile:
    path: str
    duration: float = 0.0
    size: int = 0
    format_name: str = ""
    bit_rate: float = 0.0
    streams: list[Stream] = field(default_factory=list)

    @property
    def name(self) -> str:
        return Path(self.path).name

    @property
    def video(self) -> Stream | None:
        return next((s for s in self.streams if s.kind == "video" and not s.attached_pic), None)

    @property
    def audio(self) -> list[Stream]:
        return [s for s in self.streams if s.kind == "audio"]

    @property
    def subtitles(self) -> list[Stream]:
        return [s for s in self.streams if s.kind == "subtitle"]

    def stream(self, index: int) -> Stream | None:
        return next((s for s in self.streams if s.index == index), None)


def parse_probe(path: str, data: dict) -> MediaFile:
    fmt = data.get("format", {})
    media = MediaFile(path=str(path), duration=_number(fmt.get("duration")), size=int(_number(fmt.get("size"))),
                      format_name=fmt.get("format_name", ""), bit_rate=_number(fmt.get("bit_rate")))
    for raw in data.get("streams", []):
        tags = {k.lower(): v for k, v in raw.get("tags", {}).items()}
        disp = raw.get("disposition", {})
        media.streams.append(Stream(
            index=int(raw.get("index", 0)),
            kind=raw.get("codec_type", "data"),
            codec=raw.get("codec_name", "?"),
            language=tags.get("language", "und"),
            title=tags.get("title", ""),
            channels=int(_number(raw.get("channels"))),
            layout=raw.get("channel_layout", ""),
            sample_rate=int(_number(raw.get("sample_rate"))),
            # Les MKV stockent souvent le débit dans le tag « BPS ».
            bit_rate=_number(raw.get("bit_rate") or tags.get("bps") or tags.get("bps-eng")),
            width=int(_number(raw.get("width"))),
            height=int(_number(raw.get("height"))),
            fps=_ratio(raw.get("avg_frame_rate")) or _ratio(raw.get("r_frame_rate")),
            pix_fmt=raw.get("pix_fmt", ""),
            color_transfer=raw.get("color_transfer", ""),
            default=bool(disp.get("default")),
            forced=bool(disp.get("forced")),
            attached_pic=bool(disp.get("attached_pic")),
        ))
    return media


def probe(path: str) -> MediaFile:
    result = run([require_binary("ffprobe"), "-v", "error", "-show_format", "-show_streams",
                  "-of", "json", str(path)], timeout=120)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"FFprobe a échoué ({result.returncode})")
    media = parse_probe(path, json.loads(result.stdout or "{}"))
    if not any(s.kind in ("video", "audio") for s in media.streams):
        raise RuntimeError("Aucune piste vidéo ou audio détectée.")
    return media


def listed_encoders() -> set[str]:
    exe = find_binary("ffmpeg")
    if not exe:
        return set()
    out = run([exe, "-hide_banner", "-encoders"], timeout=30).stdout
    return set(re.findall(r"^\s*[VAS][A-Z\.]{5}\s+(\S+)", out, re.MULTILINE))


def encoder_works(name: str) -> bool:
    """Un encodeur matériel peut être compilé dans FFmpeg sans que le GPU le gère : on l'essaie."""
    exe = find_binary("ffmpeg")
    if not exe:
        return False
    try:
        return run([exe, "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=size=640x360:rate=10",
                    "-frames:v", "3", "-pix_fmt", "yuv420p", "-c:v", name, "-f", "null", os.devnull],
                   timeout=20).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


HARDWARE_SUFFIXES = ("_nvenc", "_qsv", "_amf", "_videotoolbox")


def detect_encoders() -> set[str]:
    """Encodeurs réellement utilisables sur cette machine."""
    listed = listed_encoders()
    return {e for e in listed if not e.endswith(HARDWARE_SUFFIXES) or encoder_works(e)}


def has_filter(name: str) -> bool:
    exe = find_binary("ffmpeg")
    if not exe:
        return False
    out = run([exe, "-hide_banner", "-filters"], timeout=30).stdout
    return re.search(rf"\s{re.escape(name)}\s", out) is not None


def human_size(size: float) -> str:
    if size >= 1e9:
        return f"{size / 1e9:.2f} Go"
    if size >= 1e6:
        return f"{size / 1e6:.1f} Mo"
    return f"{size / 1e3:.0f} Ko"


def human_time(seconds: float) -> str:
    total = max(0, int(seconds))
    h, m, s = total // 3600, total // 60 % 60, total % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
