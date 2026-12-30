import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from transcodestudio import engine  # noqa: E402

SRT = "1\n00:00:00,500 --> 00:00:02,500\nBonjour\n\n2\n00:00:03,000 --> 00:00:05,000\nAu revoir\n"


@pytest.fixture(scope="session")
def ffmpeg():
    exe = engine.find_binary("ffmpeg")
    if not exe or not engine.find_binary("ffprobe"):
        pytest.skip("FFmpeg / FFprobe requis")
    return exe


@pytest.fixture(scope="session")
def media_dir(tmp_path_factory):
    # Caractères piégeux pour les filtres FFmpeg et le concat.
    return tmp_path_factory.mktemp("Films d'été [test], 1;2")


@pytest.fixture(scope="session")
def sample(ffmpeg, media_dir):
    """Vidéo 6 s : 1 piste vidéo, audio stéréo FR + 5.1 EN, sous-titres FR."""
    srt = media_dir / "subs.fr.srt"
    srt.write_text(SRT, encoding="utf-8")
    path = media_dir / "L'exemple [1080p], v2.mkv"
    subprocess.run([ffmpeg, "-v", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-f", "lavfi", "-i", "anoisesrc=duration=6:amplitude=0.1",
                    "-i", str(srt),
                    "-map", "0", "-map", "1", "-map", "2", "-map", "3",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a:0", "aac", "-ac:a:0", "2",
                    "-c:a:1", "ac3", "-filter:a:1", "aformat=channel_layouts=5.1(side)", "-c:s", "srt",
                    "-metadata:s:a:0", "language=fre", "-metadata:s:a:1", "language=eng",
                    "-metadata:s:s:0", "language=fre", str(path)], check=True)
    return path
