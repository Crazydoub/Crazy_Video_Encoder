"""Traitements des outils : découpe, assemblage, scènes, qualité, intégrité, vignettes (sans Qt)."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from .engine import MediaFile, probe, require_binary, run

_PROGRESS = ["-progress", "pipe:1", "-nostats"]


def segment_command(media: MediaFile, start: float, end: float, output: str, precise: bool) -> list[str]:
    if start < 0 or end <= start:
        raise ValueError(f"Bornes invalides : {start:.3f} – {end:.3f}")
    command = [require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-v", "warning",
               "-ss", f"{start:.3f}", "-i", media.path, "-t", f"{end - start:.3f}",
               "-map", "0:V?", "-map", "0:a?", "-map", "0:s?"]
    if precise:
        command += ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                    "-c:s", "copy"]
    else:
        command += ["-c", "copy", "-avoid_negative_ts", "make_zero"]
    return command + _PROGRESS + [output]


def join_command(paths: list[str], output: str) -> tuple[list[str], str, float]:
    """(commande, manifeste temporaire, durée totale). Les fichiers doivent être de même format."""
    infos = [probe(p) for p in paths]
    signature = lambda m: [(s.kind, s.codec, s.width, s.height, s.channels) for s in m.streams
                           if s.kind in ("video", "audio") and not s.attached_pic]
    different = [m.name for m in infos[1:] if signature(m) != signature(infos[0])]
    if different:
        raise ValueError("Assemblage sans réencodage impossible : pistes différentes de la première vidéo pour "
                         + ", ".join(different) + ". Convertis-les d'abord avec les mêmes réglages.")
    handle, manifest = tempfile.mkstemp(suffix=".ffconcat", prefix="transcodestudio_")
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        for path in paths:
            quoted = str(Path(path).resolve()).replace("\\", "/").replace("'", "'\\''")
            file.write(f"file '{quoted}'\n")
    command = [require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-v", "warning",
               "-f", "concat", "-safe", "0", "-i", manifest, "-map", "0:V?", "-map", "0:a?", "-map", "0:s?",
               "-c", "copy", *_PROGRESS, output]
    return command, manifest, sum(m.duration for m in infos)


def detect_scenes(media: MediaFile, threshold: float, minimum: float = 1.0) -> list[tuple[float, float]]:
    result = run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-i", media.path, "-an", "-sn",
                  "-vf", f"select='gt(scene,{threshold:.3f})',showinfo", "-f", "null", os.devnull])
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:])
    bounds = [0.0]
    for value in re.findall(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)", result.stderr):
        time = float(value)
        if time - bounds[-1] >= minimum and media.duration - time >= minimum:
            bounds.append(time)
    bounds.append(media.duration)
    return list(zip(bounds, bounds[1:]))


def compare_quality(reference: str, encoded: str) -> str:
    a, b = probe(reference), probe(encoded)
    if not a.video or not b.video:
        raise ValueError("Les deux fichiers doivent contenir une piste vidéo.")
    if (a.video.width, a.video.height) != (b.video.width, b.video.height):
        raise ValueError(f"Résolutions différentes : {a.video.width}×{a.video.height} contre "
                         f"{b.video.width}×{b.video.height}.")
    graph = (f"[0:{a.video.index}]setpts=PTS-STARTPTS,format=yuv420p,split[r1][r2];"
             f"[1:{b.video.index}]setpts=PTS-STARTPTS,format=yuv420p,split[d1][d2];"
             "[d1][r1]ssim=shortest=1;[d2][r2]psnr=shortest=1")
    result = run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-i", reference, "-i", encoded,
                  "-filter_complex", graph, "-an", "-sn", "-f", "null", os.devnull])
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:])
    ssim = re.findall(r"SSIM.*?All:\s*([0-9.]+)", result.stderr)
    psnr = re.findall(r"PSNR.*?average:\s*([0-9.]+|inf)", result.stderr)
    if not ssim or not psnr:
        raise RuntimeError("FFmpeg n'a pas retourné les mesures attendues.")
    saved = (1 - b.size / a.size) * 100 if a.size else 0
    return (f"Source : {a.name}\nEncodage : {b.name}\n"
            f"SSIM : {float(ssim[-1]):.5f}  (1 = identique ; au-delà de 0,98 la différence est très faible)\n"
            f"PSNR : {psnr[-1]} dB  (plus élevé = plus fidèle)\n"
            f"Gain de taille : {saved:.1f} %")


def verify_integrity(path: str) -> str:
    result = run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-i", path,
                  "-map", "0:V?", "-map", "0:a?", "-f", "null", os.devnull])
    errors = result.stderr.strip()
    if result.returncode or errors:
        return f"Des erreurs ont été détectées dans {Path(path).name} :\n{errors[-4000:]}"
    return f"Aucune erreur de décodage dans {Path(path).name}."


def make_thumbnails(media: MediaFile, folder: str, every: float) -> str:
    if not media.video:
        raise ValueError("Ce fichier n'a pas de piste vidéo.")
    target = Path(folder) / f"{Path(media.path).stem}_vignettes"
    target.mkdir(parents=True, exist_ok=True)
    result = run([require_binary("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-y", "-i", media.path,
                  "-map", f"0:{media.video.index}", "-vf", f"fps=1/{every},scale=480:-2", "-q:v", "3",
                  str(target / "vignette_%04d.jpg")])
    if result.returncode:
        raise RuntimeError(result.stderr[-2000:])
    return f"{len(list(target.glob('vignette_*.jpg')))} vignette(s) dans {target}"
