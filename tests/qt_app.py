"""One shared QApplication for the GUI tests, on Qt's offscreen platform (no windows appear)."""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402


def qt_app() -> QApplication:
    return QApplication.instance() or QApplication(sys.argv[:1])
