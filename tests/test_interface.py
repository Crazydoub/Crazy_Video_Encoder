"""Parcours complet de l'interface, sans écran."""
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from transcodestudio import ui  # noqa: E402
from transcodestudio.runner import CANCELLED, DONE  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, condition, timeout=90):
    end = time.time() + timeout
    while not condition():
        assert time.time() < end, "délai dépassé"
        app.processEvents()
        time.sleep(0.01)


@pytest.fixture
def window(app, tmp_path, monkeypatch, ffmpeg):
    # Ne touche pas aux réglages réels de l'utilisateur.
    monkeypatch.setattr(ui, "CONFIG_PATH", tmp_path / "config.json")
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QtWidgets.QMessageBox, name,
                            lambda *a, _n=name: pytest.fail(f"{_n}: {a[2]}") if _n != "information" else None)
    w = ui.MainWindow()
    w.show()
    wait(app, lambda: w.engine_ready)
    w.convert.output.setText(str(tmp_path / "out"))
    w.convert.same_folder.setChecked(False)
    w.convert.auto_measure = False          # les tests qui en ont besoin la réactivent
    yield w
    w.runner.shutdown()
    w.close()


def test_single_file_with_track_choice(app, window, sample):
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    assert page.audio_table.rowCount() == 2
    assert page.subs_table.rowCount() == 1

    page.audio_table.cellWidget(0, 0).findChild(QtWidgets.QCheckBox).setChecked(False)
    assert len(page.files[0][1].audio) == 1
    page.panel.profile.setCurrentIndex(page.panel.profile.findText("Compatible partout — H.264 MP4"))
    page.panel.apply_selected_profile()
    page.encode_now.click()
    wait(app, lambda: window.runner.jobs and window.runner.jobs[0].status not in ("En attente", "Encodage"))
    job = window.runner.jobs[0]
    assert job.status == DONE, job.log
    assert Path(job.output).is_file() and not Path(job.partial).exists()


def test_queue_runs_all_and_does_not_overwrite(app, window, sample):
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    page.panel.profile.setCurrentIndex(page.panel.profile.findText("Changer de conteneur (sans perte)"))
    page.panel.apply_selected_profile()
    page.queue_all.click()
    page.queue_all.click()
    jobs = window.runner.jobs
    assert len({j.output for j in jobs}) == 2
    window.runner.parallel = 2
    window.runner.start()
    wait(app, lambda: all(j.status == DONE for j in jobs))


def test_one_audio_file_per_track(app, window, sample):
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    page.panel.set_mode("expert")
    page.panel.container.select("mp3")
    page.queue_all.click()
    assert len(window.runner.jobs) == 2


def test_cancel_removes_partial_file(app, window, sample):
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    page.panel.set_mode("expert")
    page.panel.container.select("mkv")
    page.panel.video_encoder.select("libx265")
    page.panel.speed.select("slow")
    page.encode_now.click()
    job = window.runner.jobs[0]
    window.runner.cancel(job)
    wait(app, lambda: not window.runner.busy)
    assert job.status == CANCELLED
    assert not Path(job.output).exists() and not Path(job.partial).exists()


def test_audio_preview_plays_and_seeks(app, window, sample):
    from PySide6.QtMultimedia import QMediaDevices
    if QMediaDevices.defaultAudioOutput().isNull():
        pytest.skip("aucune sortie audio")
    page = window.convert
    page.add_paths([str(sample)])
    wait(app, lambda: page.files)
    player = page.player
    player.volume.setValue(0)
    page._listen(1, page.files[0][0].audio[1].index)
    assert player.playing
    start = player.position
    wait(app, lambda: player.position > start + 0.4, 15)
    player.seek(4.0)
    assert player.playing
    wait(app, lambda: player.position > 4.2, 15)
    wait(app, lambda: not player.playing, 15)     # s'arrête seul en fin de piste
    wait(app, lambda: player.frame.pixmap() and not player.frame.pixmap().isNull(), 15)


def test_subtitle_actions_and_apply_to_all(app, window, sample, tmp_path):
    import shutil
    other = tmp_path / "episode2.mkv"
    shutil.copy(sample, other)
    page = window.convert
    page.add_paths([str(sample), str(other)])
    wait(app, lambda: len(page.files) == 2)
    page.subs_table.cellWidget(0, 2).select("burn")
    app.processEvents()
    assert list(page.files[0][1].subtitles.values()) == ["burn"]
    page._attach_subtitles([str(sample.parent / "subs.fr.srt")])
    page.subs_table.cellWidget(1, 2).select("burn")          # une seule incrustation à la fois
    app.processEvents()
    assert list(page.files[0][1].subtitles.values()) == ["off"]
    assert page.files[0][1].burn_external
    page.audio_table.cellWidget(0, 0).findChild(QtWidgets.QCheckBox).setChecked(False)
    page.apply_tracks_to_all()
    assert [page.files[1][0].stream(i).language for i in page.files[1][1].audio] == ["eng"]


def test_tools_export_segments(app, window, sample, tmp_path, monkeypatch):
    page = window.tools
    page.load_media(str(sample))
    wait(app, lambda: page.media)
    page._set_segments([(0.0, 2.0), (2.0, 4.0)])
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "cuts"))
    page.export_segments()
    jobs = window.runner.jobs
    wait(app, lambda: all(j.status == DONE for j in jobs))
    assert len(jobs) == 2 and all(Path(j.output).is_file() for j in jobs)
