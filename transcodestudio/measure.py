"""Estimation mesurée : on encode de courts extraits avec les réglages exacts, puis on extrapole."""
from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path

from .command import (CONTAINERS, Selection, Settings, build_command, estimate_size, needs_two_passes,
                      output_duration, target_bitrate)
from .engine import NO_WINDOW, MediaFile, require_binary, run

SEGMENTS = 30
SEGMENT_SECONDS = 1.0          # court : l'image clé de départ est repondérée (voir _packets)
WHOLE_BELOW = 30.0             # en dessous, on encode tout le fichier
FIRST_RESULT = 10              # extraits avant d'afficher un premier chiffre
ENOUGH = 20                    # à partir de là, on s'arrête si la fourchette est serrée
TIGHT = 0.05
WORKERS = max(1, min(4, (os.cpu_count() or 4) // 4))
KEY_INTERVAL = 250             # images entre deux images clés, réglage habituel des encodeurs
# Octets d'emballage par paquet (image ou bloc de son), selon le conteneur.
PACKET_OVERHEAD = {"mkv": 9, "mka": 9, "webm": 9, "mp4": 12, "mov": 12, "m4v": 12, "m4a": 12, "avi": 24,
                   "flv": 15, "ts": 40, "ogg": 2, "opus": 2}


class Cancelled(Exception):
    pass


class _Either:
    """Arrêt demandé par l'utilisateur ou parce que la précision est atteinte."""

    def __init__(self, *events):
        self.events = events

    def is_set(self) -> bool:
        return any(e.is_set() for e in self.events)


@dataclass
class Measure:
    size: float                # octets attendus
    low: float
    high: float
    exact: bool                # tout le contenu a été encodé


def windows(duration: float) -> list[tuple[float, float]]:
    """Extraits (début, longueur) répartis sur toute la durée ; le fichier entier s'il est court."""
    if duration <= WHOLE_BELOW:
        return [(0.0, duration)]
    length = min(SEGMENT_SECONDS, duration / SEGMENTS)
    step = duration / SEGMENTS
    return [(step * i + (step - length) / 2, length) for i in range(SEGMENTS)]


def spread_order(count: int) -> list[int]:
    """Ordre de traitement : les premiers extraits couvrent déjà tout le film."""
    order: list[int] = []
    stride = count
    while len(order) < count:
        stride = max(1, stride // 2)
        order += [i for i in range(0, count, stride) if i not in order]
    return order


def _execute(command: list[str], cancel: threading.Event) -> None:
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=log, stdin=subprocess.DEVNULL,
                                   creationflags=NO_WINDOW)
        while True:
            try:
                process.wait(0.2)
                break
            except subprocess.TimeoutExpired:
                if cancel.is_set():
                    process.kill()
                    process.wait()
                    raise Cancelled
        if process.returncode:
            log.seek(0)
            raise RuntimeError(log.read().decode("utf-8", "replace")[-800:] or "FFmpeg a échoué")


def _packets(path: Path, length: float, whole: bool, key_interval: int) -> tuple[float, float]:
    """(octets utiles par seconde, paquets par seconde) du fichier, sans l'emballage.

    Une piste copiée commence à l'image clé qui précède l'extrait : elle couvre plus que la durée demandée.
    Chaque piste est donc rapportée à la durée qu'elle couvre réellement. Et la première image d'une vidéo
    réencodée est forcément une image clé, bien plus grosse : elle ne compte qu'à sa fréquence normale.
    """
    result = run([require_binary("ffprobe"), "-v", "error", "-show_entries",
                  "packet=codec_type,stream_index,pts_time,dts_time,duration_time,size", "-of", "compact=p=0",
                  str(path)])
    streams: dict[str, dict] = {}
    for line in result.stdout.splitlines():
        packet = dict(part.split("=", 1) for part in line.split("|") if "=" in part)
        if "size" not in packet:
            continue
        entry = streams.setdefault(packet.get("stream_index", "0"), {
            "video": packet.get("codec_type") == "video", "first_size": int(packet["size"]),
            "bytes": 0, "count": 0, "first": math.inf, "last": -math.inf})
        entry["bytes"] += int(packet["size"])
        entry["count"] += 1
        time = packet.get("pts_time", "N/A")
        time = packet.get("dts_time", "N/A") if time == "N/A" else time
        if time != "N/A":
            duration = packet.get("duration_time", "N/A")
            entry["first"] = min(entry["first"], float(time))
            entry["last"] = max(entry["last"], float(time) + (0.0 if duration == "N/A" else float(duration)))
    rate = packets = 0.0
    for stream in streams.values():
        size, count = stream["bytes"], stream["count"]
        # Fichier entier encodé, ou image unique (pochette) : la durée demandée fait foi.
        span = length if whole or count < 2 or stream["last"] <= stream["first"] else stream["last"] - stream["first"]
        if stream["video"] and key_interval and not whole and count > 1:
            others = (size - stream["first_size"]) / (count - 1)
            per_frame = others + max(0.0, stream["first_size"] - others) / key_interval
            size = per_frame * count
        rate += size / span
        packets += count / span
    return rate, packets


def _extras(media: MediaFile, sel: Selection, settings: Settings) -> float:
    """Sous-titres, polices jointes et fichiers externes : trop clairsemés pour être échantillonnés."""
    cont = CONTAINERS[settings.container]
    if not cont.video or not cont.subs:
        return 0.0
    kept = {i for i, mode in sel.subtitles.items() if mode == "keep"}
    share = output_duration(media, sel) / media.duration if media.duration else 1.0
    result = run([require_binary("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", media.path])
    total = 0.0
    for stream in json.loads(result.stdout or "{}").get("streams", []):
        tags = {k.upper().split("-")[0]: v for k, v in stream.get("tags", {}).items()}
        if stream.get("index") in kept:
            bitmap = stream.get("codec_name") in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle")
            guess = (media.duration or 0) * (3000 if bitmap else 12)
            total += float(tags.get("NUMBER_OF_BYTES", guess)) * share
        elif stream.get("codec_type") == "attachment" and settings.container == "mkv" and (kept or sel.external_subs):
            total += stream.get("extradata_size", 0)
    total += sum(Path(p).stat().st_size for p in sel.external_subs if Path(p).is_file()) * share
    return total


def _conclude(samples: dict[int, tuple[float, float]], spans, duration: float, extras: float,
              exact: bool) -> Measure:
    """Extrapole à partir des extraits déjà encodés (numéro → débit, emballage)."""
    ordered = [samples[i] for i in sorted(samples)]
    rates = [rate for rate, _ in ordered]
    mean = sum(rates) / len(rates)
    size = (mean + sum(o for _, o in ordered) / len(ordered)) * duration + extras
    if exact:
        margin = size * 0.01
    else:
        # Extraits régulièrement espacés : l'écart entre voisins mesure mieux l'incertitude que l'écart global.
        variance = sum((b - a) ** 2 for a, b in zip(rates, rates[1:])) / max(1, 2 * (len(rates) - 1))
        sampled = sum(spans[i][1] for i in samples) / duration
        student = 3.2 if len(rates) < ENOUGH else 2.05
        margin = student * math.sqrt(variance / len(rates) * max(0.0, 1 - sampled)) * duration + size * 0.04
    return Measure(size, max(0.0, size - margin), size + margin, exact)


def measure(media: MediaFile, sel: Selection, settings: Settings, progress=lambda done, total, partial=None: None,
            cancel: threading.Event | None = None) -> Measure:
    """Encode les extraits en parallèle ; « progress » reçoit un chiffre provisoire dès les premiers."""
    cancel = cancel or threading.Event()
    cont = CONTAINERS[settings.container]
    duration = output_duration(media, sel)
    if duration <= 0:
        raise ValueError("Durée inconnue : impossible d'échantillonner ce fichier.")
    if needs_two_passes(media, settings):
        # Deux passes : l'encodeur répartit le débit pour atteindre la cible, rien à échantillonner.
        size = estimate_size(media, sel, settings)[0]
        return Measure(size, size * 0.98, size * 1.02, False)
    if settings.rate_mode == "size":
        settings = replace(settings, rate_mode="bitrate",
                           video_bitrate=max(50, target_bitrate(media, sel, settings)))
    # Formats audio à piste unique : un fichier par piste cochée.
    tracks = ([[i] for i in sel.audio] if not cont.video and not cont.multi_audio else [list(sel.audio)])
    burn = {i: m for i, m in sel.subtitles.items() if m == "burn"}
    spans = windows(duration)
    exact = len(spans) == 1
    reencoded = cont.video and settings.video_encoder not in ("copy", "prores_ks") and settings.container != "gif"
    key_interval = (settings.gop or KEY_INTERVAL) if reencoded else 0
    extras = _extras(media, sel, settings)
    stop = threading.Event()

    with tempfile.TemporaryDirectory(prefix="cvc_mesure_") as folder:
        def sample(number: int) -> tuple[float, float]:
            start, length = spans[number]
            rate = packets = 0.0
            for track_number, chosen in enumerate(tracks):
                if stop.is_set() or cancel.is_set():
                    raise Cancelled
                part = Selection(audio=chosen, default_audio=chosen[0] if chosen else None, subtitles=burn,
                                 burn_external=sel.burn_external, start=sel.start + start,
                                 end=sel.start + start + length)
                out = Path(folder) / f"extrait{number}_{track_number}.{cont.ext}"
                _execute(build_command(media, part, settings, str(out)), _Either(cancel, stop))
                track_rate, track_packets = _packets(out, length, exact, key_interval)
                rate += track_rate
                packets += track_packets
                out.unlink(missing_ok=True)
            return rate, packets * PACKET_OVERHEAD.get(cont.ext, 0)

        samples: dict[int, tuple[float, float]] = {}
        with ThreadPoolExecutor(WORKERS) as pool:
            pending = {pool.submit(sample, i): i for i in spread_order(len(spans))}
            progress(0, len(spans), None)
            try:
                for future in as_completed(pending):
                    samples[pending[future]] = future.result()
                    result = _conclude(samples, spans, duration, extras, exact)
                    progress(len(samples), len(spans), result if len(samples) >= FIRST_RESULT else None)
                    if len(samples) >= ENOUGH and (result.high - result.size) / result.size <= TIGHT:
                        break
            finally:
                stop.set()                      # arrête les extraits devenus inutiles
                for future in pending:
                    future.cancel()
    if cancel.is_set():
        raise Cancelled
    return _conclude(samples, spans, duration, extras, exact)
