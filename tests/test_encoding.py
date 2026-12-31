"""Encodages réels : chaque format, chaque encodeur disponible, chaque option."""
import struct
import subprocess

import pytest

from transcodestudio import engine, tools
from transcodestudio.command import (BUILTIN_PROFILES, CONTAINERS, VIDEO_ENCODERS, Selection, Settings,
                                     build_command, check, encoder_fits)


@pytest.fixture(scope="module")
def media(sample):
    return engine.probe(str(sample))


@pytest.fixture(scope="module")
def encoders(ffmpeg):
    return engine.detect_encoders()


def encode(media, sel, settings, out):
    result = engine.run(build_command(media, sel, settings, str(out)))
    assert result.returncode == 0, result.stderr[-3000:]
    return engine.probe(str(out))


def first_encoder(container):
    cont = CONTAINERS[container]
    if not cont.video or container == "gif":
        return "copy"
    order = ("libx264", "libvpx-vp9", "mpeg4")
    return next(e for e in order if encoder_fits(e, container))


@pytest.mark.parametrize("container", list(CONTAINERS))
@pytest.mark.parametrize("audio", ["default", "copy"])
def test_every_container(media, tmp_path, container, audio):
    cont = CONTAINERS[container]
    settings = Settings(container=container, video_encoder=first_encoder(container), speed="fast",
                        audio_encoder="copy" if audio == "copy" else (cont.default_audio or "copy"))
    sel = Selection.everything(media)
    if not cont.video and not cont.multi_audio:
        sel.audio = sel.audio[1:]           # la piste 5.1, la plus délicate
    out = encode(media, sel, settings, tmp_path / f"out.{cont.ext}")
    expected = 0 if not cont.audio else (len(sel.audio) if cont.multi_audio else 1)
    assert len(out.audio) == expected
    assert bool(out.video) == bool(cont.video)
    if cont.subs:
        assert len(out.subtitles) == 1


@pytest.mark.parametrize("encoder", [e for e in VIDEO_ENCODERS if e != "copy"])
@pytest.mark.parametrize("mode", ["quality", "bitrate"])
def test_every_video_encoder(media, encoders, tmp_path, encoder, mode):
    if encoder not in encoders:
        pytest.skip(f"{encoder} indisponible sur cette machine")
    info = VIDEO_ENCODERS[encoder]
    settings = Settings(video_encoder=encoder, quality=info.default_quality, rate_mode=mode, video_bitrate=800,
                        speed="fast", ten_bit=info.family in ("hevc", "av1", "vp9"))
    out = encode(media, Selection.everything(media), settings, tmp_path / "out.mkv")
    assert out.video.codec in (info.family, "mpeg2video")


@pytest.mark.parametrize("codec", ["aac", "libopus", "libmp3lame", "ac3", "eac3", "libvorbis", "flac", "pcm_s16le"])
def test_every_audio_codec(media, tmp_path, codec):
    settings = Settings(video_encoder="copy", audio_encoder=codec)
    out = encode(media, Selection.everything(media), settings, tmp_path / "out.mkv")
    assert len(out.audio) == 2


def test_track_choice_and_default(media, tmp_path):
    english = media.audio[1].index
    sel = Selection(audio=[english], default_audio=english)
    out = encode(media, sel, Settings(video_encoder="copy", audio_encoder="copy"), tmp_path / "o.mkv")
    assert [a.language for a in out.audio] == ["eng"]
    assert out.audio[0].default
    assert not out.subtitles


def test_no_audio(media, tmp_path):
    out = encode(media, Selection(), Settings(video_encoder="copy"), tmp_path / "o.mp4")
    assert not out.audio


@pytest.mark.parametrize("start", [0.0, 2.0])
def test_burn_text_subtitle_from_awkward_path(media, tmp_path, start):
    sel = Selection.everything(media)
    sel.subtitles = {media.subtitles[0].index: "burn"}
    sel.start = start
    out = encode(media, sel, Settings(video_encoder="libx264", speed="fast"), tmp_path / "o.mkv")
    assert not out.subtitles


def test_burn_and_add_external_subtitle(media, media_dir, tmp_path):
    srt = str(media_dir / "subs.fr.srt")
    sel = Selection(burn_external=srt, external_subs=[srt], start=1.0, end=4.0)
    out = encode(media, sel, Settings(container="mp4", video_encoder="libx264", speed="fast"), tmp_path / "o.mp4")
    assert [s.codec for s in out.subtitles] == ["mov_text"]
    assert out.duration == pytest.approx(3.0, abs=0.3)


def pgs_file(path):
    """Sous-titre image PGS minimal : un rectangle blanc de 100×40 affiché à partir de 0 s."""
    def segment(kind, payload, pts=0):
        return b"PG" + struct.pack(">IIBH", pts, 0, kind, len(payload)) + payload

    width, height = 100, 40
    line = bytes([0x00, 0xC0 | (width >> 8), width & 0xFF, 1, 0x00, 0x00])
    rle = line * height
    data = segment(0x16, struct.pack(">HHBHBBBB", 320, 240, 0x10, 0, 0x80, 0, 0, 1)
                   + struct.pack(">HBBHH", 0, 0, 0, 10, 10))
    data += segment(0x17, struct.pack(">BBHHHH", 1, 0, 10, 10, width, height))
    data += segment(0x14, bytes([0, 0, 1, 235, 128, 128, 255]))
    data += segment(0x15, struct.pack(">HBB", 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, "big")
                    + struct.pack(">HH", width, height) + rle)
    data += segment(0x80, b"")
    path.write_bytes(data)


def test_burn_bitmap_subtitle(ffmpeg, tmp_path):
    sup, source, out = tmp_path / "s.sup", tmp_path / "bitmap.mkv", tmp_path / "o.mkv"
    pgs_file(sup)
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:size=320x240:duration=3",
                    "-i", str(sup), "-map", "0", "-map", "1", "-c:v", "libx264", "-c:s", "copy", str(source)],
                   check=True)
    media = engine.probe(str(source))
    track = media.subtitles[0]
    assert not track.is_text_subtitle
    encode(media, Selection(subtitles={track.index: "burn"}), Settings(video_encoder="libx264"), out)
    frame = subprocess.run([ffmpeg, "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1",
                            "-vf", "crop=1:1:60:30,format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, check=True).stdout
    assert frame[0] > 200      # le rectangle blanc est bien dans l'image


def test_filters_resize_and_tonemap(media, tmp_path):
    settings = Settings(video_encoder="libx264", speed="fast", height=240, fps="15", rotate=90, grayscale=True,
                        deinterlace=True, denoise="2.0:1.5:6:6", sharpen="5:5:0.5:5:5:0.0", crop="600:300:0:0")
    out = encode(media, Selection.everything(media), settings, tmp_path / "o.mkv")
    assert out.video.width == 240
    assert out.video.fps == pytest.approx(15)


def test_hdr_to_sdr(ffmpeg, tmp_path):
    if not engine.has_filter("zscale"):
        pytest.skip("zscale absent")
    hdr = tmp_path / "hdr.mkv"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:duration=1",
                    "-vf", "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc,format=yuv420p10le",
                    "-c:v", "libx265", "-preset", "ultrafast", str(hdr)], check=True)
    media = engine.probe(str(hdr))
    assert media.video.is_hdr
    out = encode(media, Selection(), Settings(video_encoder="libx264", tonemap=True), tmp_path / "o.mkv")
    assert not out.video.is_hdr


@pytest.mark.parametrize("name", list(BUILTIN_PROFILES))
def test_builtin_profiles(media, tmp_path, name):
    settings = Settings.from_dict({**BUILTIN_PROFILES[name], "speed": "fast"})
    sel = Selection.everything(media)
    if not CONTAINERS[settings.container].video:
        sel.audio = sel.audio[:1]
    encode(media, sel, settings, tmp_path / f"o.{CONTAINERS[settings.container].ext}")


def test_incompatible_settings_are_refused(media):
    errors, _ = check(media, Selection.everything(media), Settings(container="webm", video_encoder="copy"))
    assert errors
    errors, _ = check(media, Selection.everything(media), Settings(video_encoder="copy", height=240))
    assert errors
    errors, _ = check(media, Selection(), Settings(container="mp3"))
    assert errors


def test_tools(media, sample, tmp_path):
    part = tmp_path / "part.mkv"
    for precise in (False, True):
        assert engine.run(tools.segment_command(media, 1, 3, str(part), precise)).returncode == 0
    command, manifest, duration = tools.join_command([str(sample), str(sample)], str(tmp_path / "joined.mkv"))
    result = engine.run(command)
    assert result.returncode == 0, result.stderr
    assert engine.probe(str(tmp_path / "joined.mkv")).duration == pytest.approx(duration, abs=0.5)
    assert tools.detect_scenes(media, 0.3)[-1][1] == media.duration
    assert "SSIM" in tools.compare_quality(str(sample), str(sample))
    assert "Aucune erreur" in tools.verify_integrity(str(sample))
    assert "vignette" in tools.make_thumbnails(media, str(tmp_path), 2)
