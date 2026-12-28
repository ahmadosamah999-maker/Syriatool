"""Ask before something that changes the phone."""

from PySide6.QtWidgets import QMessageBox

from sryatool.ui.strings import tr


def confirm(parent, title: str, text: str, action: str) -> bool:
    """True only if ``action`` is clicked; Enter, Esc and closing mean no."""
    box = QMessageBox(QMessageBox.Icon.Warning, title, text, parent=parent)
    go = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    go.setObjectName("Danger")
    cancel = box.addButton(tr("cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is go
