"""Ask where to save a text file, and save it."""

import os

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QFileDialog, QWidget

from sryatool.core.support import write_text
from sryatool.ui.problems import explain
from sryatool.ui.strings import tr


def save_text_as(parent: QWidget, title: str, file_name: str, text: str, log) -> None:
    """Offer the desktop first; ``log`` gets the path or the reason it failed."""
    folder = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.DesktopLocation)
    path, _filter = QFileDialog.getSaveFileName(
        parent, title, os.path.join(folder, file_name), "Text (*.txt)")
    if not path:
        return
    try:
        write_text(path, text)
    except OSError as exc:
        log(f"{tr('save_failed')}: {explain(str(exc))}")
        return
    log(f"{tr('saved_to')}: {path}")
