"""Services section: the chips the program knows. Reference only, nothing here runs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.chips import SPD_CHIPS, phone_chips
from sryatool.ui.strings import tr


class ServicesPage(QWidget):
    def __init__(self, _engines, _logbus, parent=None):
        super().__init__(parent)
        hint = QLabel(tr("chips_hint"))
        hint.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("chips_search"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)

        rows = [("MediaTek", " / ".join(names), f"0x{code:04X}")
                for code, names in phone_chips()]
        rows += [("SPD / Unisoc", " / ".join(names), "—") for names in SPD_CHIPS]
        self.table = QTableWidget(len(rows), 3)
        self.table.setHorizontalHeaderLabels(
            [tr("chips_kind"), tr("chips_names"), tr("hwcode")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)  # the long names
        for row, texts in enumerate(rows):
            for column, text in enumerate(texts):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.search)
        layout.addWidget(self.table, 1)

    def _filter(self, text: str) -> None:
        wanted = text.strip().lower()
        for row in range(self.table.rowCount()):
            names = " ".join(self.table.item(row, column).text() for column in range(3))
            self.table.setRowHidden(row, wanted not in names.lower())
