import os
import sys

# Qt's multimedia backend may try to create a GLX context when the first video
# is played. On systems (and in the AppImage) without a working GLX setup this
# aborts the whole process. QtWidgets itself renders with the raster engine, so
# disabling the XCB GL integration is safe and makes video playback reliable.
os.environ.setdefault("QT_XCB_GL_INTEGRATION", "none")

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from malka.ui.image_utils import app_icon
from malka.ui.main_window import MainWindow


def main():
    # Enable high DPI scaling
    app = QApplication(sys.argv)
    app.setApplicationName("Malka")
    app.setOrganizationName("MalkaMusic")
    app.setWindowIcon(app_icon())

    # Set default modern font
    font = QFont("Segoe UI", 9)
    app.setFont(font)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
