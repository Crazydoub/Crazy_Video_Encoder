"""Construit le logiciel autonome : dist/CrazyVideosConverter/ avec FFmpeg inclus.

Usage : python build.py   (nécessite PyInstaller ; FFmpeg pris dans vendor/ffmpeg, sinon sur le système)
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor" / "ffmpeg"
NAME = "CrazyVideosConverter"
SUFFIX = ".exe" if os.name == "nt" else ""


def vendor_ffmpeg() -> None:
    VENDOR.mkdir(parents=True, exist_ok=True)
    for tool in ("ffmpeg", "ffprobe"):
        target = VENDOR / (tool + SUFFIX)
        if target.is_file():
            continue
        found = shutil.which(tool)
        if not found:
            sys.exit(f"{tool} introuvable : installe FFmpeg ou place-le dans {VENDOR}.")
        source = Path(found).resolve()
        shutil.copy2(source, target)
        # La licence GPL doit accompagner les binaires redistribués.
        for name in ("LICENSE", "README.txt"):
            for folder in (source.parent, source.parent.parent):
                if (folder / name).is_file():
                    shutil.copy2(folder / name, VENDOR / name)
                    break


def main() -> None:
    import PyInstaller.__main__

    vendor_ffmpeg()
    args = ["--noconfirm", "--clean", "--windowed", "--name", NAME]
    for tool in ("ffmpeg", "ffprobe"):
        args += ["--add-binary", f"{VENDOR / (tool + SUFFIX)}{os.pathsep}ffmpeg"]
    for name in ("LICENSE", "README.txt"):
        if (VENDOR / name).is_file():
            args += ["--add-data", f"{VENDOR / name}{os.pathsep}ffmpeg"]
    assets = ROOT / "transcodestudio" / "assets"
    args += ["--icon", str(assets / "icon.ico"), "--add-data", f"{assets}{os.pathsep}transcodestudio/assets"]
    args.append(str(ROOT / "main.py"))
    os.chdir(ROOT)
    PyInstaller.__main__.run(args)
    print(f"\nLogiciel prêt : {ROOT / 'dist' / NAME / (NAME + SUFFIX)}")


if __name__ == "__main__":
    main()
