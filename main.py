import sys

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtWidgets import QApplication

from transcodestudio.ui import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Crazy Videos Converter")
    app.setOrganizationName("CrazyVideosConverter")
    # Boîtes de dialogue standard de Qt en français.
    translator = QTranslator(app)
    if translator.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    window = MainWindow()
    window.show()
    # Fichiers passés en argument (ou glissés sur le lanceur).
    if len(sys.argv) > 1:
        window.convert.add_paths(sys.argv[1:])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
