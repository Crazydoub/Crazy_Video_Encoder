import json, os, shutil, subprocess, re, signal, time
from pathlib import Path

def find_binary(name, custom=""):
    if custom and Path(custom).is_file():
        return str(Path(custom))
    return shutil.which(name)

def run_json(args):
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or f"Commande échouée ({p.returncode})")
    return json.loads(p.stdout)

def probe(path, ffprobe=""):
    exe = find_binary("ffprobe", ffprobe)
    if not exe:
        raise RuntimeError("FFprobe introuvable. Installe FFmpeg ou indique son chemin dans Paramètres.")
    return run_json([exe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])

def encoders(ffmpeg=""):
    exe = find_binary("ffmpeg", ffmpeg)
    if not exe: return []
    p = subprocess.run([exe, "-hide_banner", "-encoders"], capture_output=True, text=True, errors="replace")
    out = p.stdout + p.stderr
    return [line.split()[1] for line in out.splitlines() if re.match(r"\s*[VAS\.]{6}\s+\S+", line)]

def hardware(ffmpeg=""):
    exe = find_binary("ffmpeg", ffmpeg)
    if not exe: return {}
    p = subprocess.run([exe, "-hide_banner", "-hwaccels"], capture_output=True, text=True, errors="replace")
    return {"hwaccels": [x.strip() for x in (p.stdout+p.stderr).splitlines()
                         if x.strip() and x.strip() not in ("Hardware acceleration methods:",)]}

def build_command(job, ffmpeg=""):
    exe = find_binary("ffmpeg", ffmpeg)
    if not exe: raise RuntimeError("FFmpeg introuvable.")
    available = set(encoders(ffmpeg))
    requested = job.get("video_codec", "libx264")
    if requested == "auto":
        requested = next((c for c in ("h264_nvenc", "h264_qsv", "h264_amf", "libx264") if c in available), "libx264")
    args = [exe, "-hide_banner", "-y", "-i", job["input"]]
    # Explicit stream selections use absolute FFmpeg stream indexes (0:<index>).
    selected_video = job.get("selected_video")
    selected_audio = job.get("selected_audio")
    selected_subtitles = job.get("selected_subtitles")
    if selected_video is not None:
        for idx in selected_video: args += ["-map", f"0:{idx}"]
    elif job.get("video_map"): args += ["-map", job["video_map"]]
    else: args += ["-map", "0:v?"]
    if selected_audio is not None:
        for idx in selected_audio: args += ["-map", f"0:{idx}"]
    elif job.get("audio_map"): args += ["-map", job["audio_map"]]
    else: args += ["-map", "0:a?"]
    if selected_subtitles is not None:
        for idx in selected_subtitles: args += ["-map", f"0:{idx}"]
    elif job.get("subtitle_map"): args += ["-map", job["subtitle_map"]]
    elif job.get("keep_subtitles"): args += ["-map", "0:s?"]
    args += ["-map_metadata", "0" if job.get("metadata", True) else "-1"]
    args += ["-c:v", requested or "copy"]
    acodec = job.get("audio_codec") or "copy"
    args += ["-c:a", acodec]
    if job.get("subtitle_codec") and job["subtitle_codec"] != "copy": args += ["-c:s", job["subtitle_codec"]]
    elif job.get("subtitle_codec") == "copy": args += ["-c:s", "copy"]
    if requested != "copy" and job.get("preset"): args += ["-preset", job["preset"]]
    if requested != "copy" and job.get("quality") is not None:
        # Quality switches are encoder-specific. Avoid passing x264's CRF option
        # to hardware encoders that expect CQ/global_quality instead.
        requested_mode = job.get("quality_mode", "-crf")
        if requested in ("h264_nvenc", "hevc_nvenc", "av1_nvenc") and requested_mode == "-crf":
            requested_mode = "-cq"
        elif requested in ("h264_qsv", "hevc_qsv", "av1_qsv") and requested_mode in ("-crf", "-cq"):
            requested_mode = "-global_quality"
        elif requested in ("h264_amf", "hevc_amf", "av1_amf") and requested_mode in ("-crf", "-cq", "-global_quality"):
            # AMF uses QP controls; a conservative constant-QP mapping is used.
            args += ["-rc", "cqp", "-qp_i", str(job["quality"]), "-qp_p", str(job["quality"])]
            requested_mode = None
        if requested_mode:
            args += [requested_mode, str(job["quality"])]
    if requested != "copy" and job.get("bitrate"): args += ["-b:v", job["bitrate"]]
    if acodec != "copy" and job.get("audio_bitrate"): args += ["-b:a", job["audio_bitrate"]]
    filters = []
    hdr_mode = job.get("hdr_mode", "preserve")
    if hdr_mode == "tonemap_sdr":
        # HDR10/BT.2020 PQ -> SDR Rec.709. Input transfer/primaries are explicit.
        filters.extend([
            "zscale=primariesin=bt2020:transferin=smpte2084:matrixin=bt2020nc:transfer=linear:npl=100",
            "format=gbrpf32le",
            "tonemap=tonemap=hable:desat=0",
            "zscale=primaries=bt709:transfer=bt709:matrix=bt709:range=tv",
            "format=yuv420p"
        ])
    if job.get("deinterlace"):
        filters.append("yadif")
    if job.get("crop"):
        filters.append("crop=" + job["crop"])
    if job.get("width") or job.get("height"):
        w = job.get("width") or -2; h = job.get("height") or -2
        filters.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease")
    if job.get("rotate") == "90": filters.append("transpose=1")
    elif job.get("rotate") == "180": filters.extend(["hflip", "vflip"])
    elif job.get("rotate") == "270": filters.append("transpose=2")
    if job.get("grayscale"): filters.append("hue=s=0")
    if job.get("denoise"): filters.append("hqdn3d=" + str(job["denoise"]))
    if job.get("sharpen"): filters.append("unsharp=" + str(job["sharpen"]))
    if filters:
        if requested == "copy":
            raise ValueError("Des filtres vidéo sont activés alors que le codec vidéo est réglé sur copy. Choisis un encodeur vidéo pour appliquer les filtres.")
        args += ["-vf", ",".join(filters)]
    if job.get("fps"): args += ["-r", str(job["fps"])]
    if job.get("pixel_format") and hdr_mode != "tonemap_sdr": args += ["-pix_fmt", job["pixel_format"]]
    if hdr_mode == "tag_sdr":
        args += ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709"]
    elif hdr_mode == "tag_hdr10":
        args += ["-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc"]
    if job.get("extra"):
        import shlex
        args += shlex.split(job["extra"], posix=(os.name != "nt"))
    args += ["-progress", "pipe:1", "-nostats", job["output"]]
    return args

def duration_seconds(data):
    try: return float(data.get("format", {}).get("duration", 0))
    except (TypeError, ValueError): return 0


def inspect_output(path, ffprobe=""):
    """Vérifie qu'un fichier de sortie est lisible et expose ses flux."""
    exe = find_binary("ffprobe", ffprobe)
    if not exe:
        raise RuntimeError("FFprobe introuvable : impossible de vérifier le fichier final.")
    p = Path(path)
    if not p.is_file() or p.stat().st_size <= 0:
        raise RuntimeError("Le fichier de sortie est absent ou vide.")
    data = run_json([
        exe, "-v", "error", "-show_entries",
        "format=duration,size,bit_rate,format_name:stream=codec_type,codec_name,width,height,sample_rate,channels",
        "-of", "json", str(p)
    ])
    streams = data.get("streams", [])
    if not streams:
        raise RuntimeError("FFprobe ne détecte aucun flux dans le fichier de sortie.")
    try:
        duration = float(data.get("format", {}).get("duration", 0) or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        raise RuntimeError("La durée du fichier final est nulle ou indéterminée.")
    return {"path": str(p), "size": p.stat().st_size, "duration": duration,
            "format": data.get("format", {}).get("format_name", "?"), "streams": streams}
