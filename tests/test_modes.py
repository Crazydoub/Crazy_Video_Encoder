"""Modes Facile / Expert, réglages experts réels et précision de la mesure."""
from pathlib import Path

import pytest

from test_interface import app, wait, window  # noqa: F401  (fixtures partagées)

from transcodestudio import engine
from transcodestudio.command import (VIDEO_ENCODERS, Selection, Settings, build_command, check, encoder_options,
                                     target_bitrate, two_pass)
from transcodestudio.measure import measure, spread_order, windows


def encode(media, settings, folder: Path, name="s") -> Path:
    out = folder / f"{name}.{settings.container}"
    result = engine.run(build_command(media, Selection.everything(media), settings, str(out)))
    assert result.returncode == 0, result.stderr[-2000:]
    return out


@pytest.mark.parametrize("encoder", ["libx264", "libx265", "libsvtav1", "libvpx-vp9", "h264_nvenc", "hevc_nvenc"])
def test_every_expert_option_encodes(app, window, sample, tmp_path, encoder):
    wait(app, lambda: window.engine_ready)
    if encoder not in window.convert.panel.available:
        pytest.skip("encodeur absent de cette machine")
    values = {"gop": 48, "bframes": 2, "refs": 3, "maxrate": 4000, "bufsize": 8000, "lookahead": 16,
              "temporal_aq": True, "threads": 2}
    options = encoder_options(encoder)
    media = engine.probe(str(sample))
    base = dict(video_encoder=encoder, quality=VIDEO_ENCODERS[encoder].default_quality, speed="fast",
                audio_encoder="aac", volume=3, normalize=True, sample_rate=44100)
    numbers = {name: values[name] for name, choices in options.items() if not choices}
    encode(media, Settings(**base, **numbers), tmp_path, "nombres")
    for name, choices in options.items():
        for value in (choices if name != "preset" else (choices[0], choices[-2])):
            encode(media, Settings(**base, **{name: value}), tmp_path, f"{name}_{value}")


def test_easy_choices_become_settings(app, window):
    panel = window.convert.panel
    panel.set_mode("easy")
    for usage, container, video in (("balanced", "mkv", "libx265"), ("compatible", "mp4", "libx264"),
                                    ("remux", "mp4", "copy"), ("size", "mkv", "libx265")):
        panel.easy.usage.select(usage)
        s = panel.settings()
        assert (s.container, s.video_encoder) == (container, video)
    panel.easy.target.setValue(321)
    assert panel.settings().target_mb == 321
    panel.set_mode("expert")
    assert panel.settings().rate_mode == "size" and panel.settings().target_mb == 321


def test_explanations_can_be_hidden(app, window):
    panel = window.convert.panel
    panel.set_mode("expert")
    assert not panel.rate_mode.explanation.isHidden()
    panel.explain.setChecked(False)
    assert panel.rate_mode.explanation.isHidden() and panel.quality_box.explanation.isHidden()


def test_long_files_are_sampled():
    spans = windows(3600)
    assert len(spans) == 30 and spans[0][0] > 0 and spans[-1][0] + spans[-1][1] < 3600
    assert windows(20) == [(0.0, 20)]
    assert sorted(spread_order(30)) == list(range(30)) and spread_order(30)[:2] == [0, 15]


@pytest.fixture(scope="module")
def long_clip(tmp_path_factory):
    """Quatre minutes dont la complexité change : lisse, mire animée, bruit."""
    out = tmp_path_factory.mktemp("long") / "long.mkv"
    parts = ["color=c=navy:s=640x360:r=25:d=80", "testsrc2=s=640x360:r=25:d=100",
             "testsrc2=s=640x360:r=25:d=60,noise=alls=25:allf=t"]
    args = [engine.require_binary("ffmpeg"), "-v", "error", "-y"]
    for part in parts:
        args += ["-f", "lavfi", "-i", part]
    args += ["-f", "lavfi", "-i", "anoisesrc=color=pink:duration=240:sample_rate=48000", "-filter_complex",
             "[0][1][2]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3", "-c:v", "libx264", "-preset",
             "ultrafast", "-c:a", "aac", str(out)]
    assert engine.run(args).returncode == 0
    return out


@pytest.mark.parametrize("settings", [
    Settings(video_encoder="libx264", quality=23, speed="fast"),
    Settings(video_encoder="libx265", quality=26, speed="fast", container="mp4"),
    Settings(rate_mode="size", target_mb=20, video_encoder="libx264", speed="fast"),
    Settings(rate_mode="size", target_mb=20, video_encoder="libx265", speed="fast"),
], ids=["x264", "x265", "taille-x264", "taille-x265"])
def test_measure_matches_real_encode(long_clip, tmp_path, settings):
    media = engine.probe(str(long_clip))
    result = measure(media, Selection.everything(media), settings)
    real = encode(media, settings, tmp_path).stat().st_size
    if settings.rate_mode == "size":
        first, second = two_pass(build_command(media, Selection.everything(media), settings,
                                               str(tmp_path / "deux.mkv")), str(tmp_path / "stats"))
        for command in (first, second):
            done = engine.run(command)
            assert done.returncode == 0, done.stderr[-2000:]
        real = (tmp_path / "deux.mkv").stat().st_size
    error = (result.size - real) / real
    print(f"\nmesuré {result.size/1e6:.2f} Mo, réel {real/1e6:.2f} Mo, écart {error:+.1%}, "
          f"fourchette {result.low/1e6:.2f}-{result.high/1e6:.2f}")
    if settings.rate_mode == "size":
        print(f"débit visé {target_bitrate(media, Selection.everything(media), settings)} kb/s")
        assert abs(real / (20 * 1024 * 1024) - 1) < 0.03
    assert abs(error) < 0.15


def test_queue_runs_both_passes(app, window, sample):
    wait(app, lambda: window.engine_ready)
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    page.panel.set_mode("easy")
    page.panel.easy.usage.select("size")
    page.panel.easy.gpu.setChecked(False)
    page.panel.easy.target.setValue(5)
    page.enqueue([0], now=True)
    job = window.runner.jobs[0]
    assert job.analysis
    wait(app, lambda: job.status not in ("En attente", "Encodage"))
    assert job.status == "Terminé", job.log[-5:]


@pytest.fixture(scope="module")
def film_like(tmp_path_factory):
    """Images clés espacées de 10 s et pistes audio lourdes copiées, dont une sans débit déclaré."""
    out = tmp_path_factory.mktemp("film") / "film.mkv"
    args = [engine.require_binary("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24:d=180",
            "-f", "lavfi", "-i", "anoisesrc=color=pink:d=180:r=48000", "-filter_complex", "[1]asplit[a][b]",
            "-map", "0:v", "-map", "[a]", "-map", "[b]", "-c:v", "libx264", "-preset", "veryfast", "-g", "240",
            "-keyint_min", "240", "-sc_threshold", "0", "-c:a:0", "flac", "-c:a:1", "ac3", "-b:a:1", "448k", str(out)]
    assert engine.run(args).returncode == 0
    return out


@pytest.mark.parametrize("settings", [
    Settings(video_encoder="libx264", speed="fast", audio_encoder="copy"),
    Settings(container="mp4", video_encoder="copy", audio_encoder="copy"),
], ids=["son-copie", "tout-copie"])
def test_copied_tracks_are_not_counted_twice(film_like, tmp_path, settings):
    media = engine.probe(str(film_like))
    result = measure(media, Selection.everything(media), settings)
    real = encode(media, settings, tmp_path).stat().st_size
    print(f"\nmesuré {result.size/1e6:.2f} Mo, réel {real/1e6:.2f} Mo, écart {result.size/real-1:+.1%}")
    assert abs(result.size / real - 1) < 0.04


def test_size_is_measured_automatically_never_guessed(app, window, film_like):
    wait(app, lambda: window.engine_ready)
    page = window.convert
    page.auto_measure = True
    page.add_paths([str(film_like)])
    wait(app, lambda: page.files)
    assert "Calcul de la taille" in page.estimate.text()
    wait(app, lambda: "Taille mesurée" in page.estimate.text(), 240)


def test_quality_slider_goes_right_for_better(app, window, sample):
    wait(app, lambda: window.engine_ready)
    panel = window.convert.panel
    panel.set_mode("expert")
    panel.video_encoder.select("libx265")
    assert panel.quality.invertedAppearance()
    panel.quality.setValue(51)
    assert "très mauvaise" in panel.quality_hint.text()
    media = engine.probe(str(sample))
    warnings = check(media, Selection.everything(media), panel.settings())[1]
    assert any("très mauvaise" in w for w in warnings)
