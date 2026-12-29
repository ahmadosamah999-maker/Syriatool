"""Services section: the chips the program knows, and whether you have a DA for each.

Reference only: nothing here drives a phone. The coverage column reads the loaders
index, so "all devices" becomes a short, finite checklist of chips.
"""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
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
from sryatool.core.loaders import INDEX_NAME, LoaderError, load_index
from sryatool.ui.strings import tr

_GREEN, _RED, _MUTED = QColor("#2e7d32"), QColor("#c62828"), QColor("#5b6c88")


class ServicesPage(QWidget):
    def __init__(self, _engines, _logbus, parent=None):
        super().__init__(parent)
        self.loaders_dir = ""  # set by the app; empty means coverage is unknown

        hint = QLabel(tr("chips_hint"))
        hint.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("chips_search"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.summary = QLabel()
        self.summary.setWordWrap(True)

        rows = [("MediaTek", " / ".join(names), f"0x{code:04X}", code)
                for code, names in phone_chips()]
        rows += [("SPD / Unisoc", " / ".join(names), "\u2014", None)
                 for names in SPD_CHIPS]
        self._codes = [code for _kind, _names, _hw, code in rows]
        self.table = QTableWidget(len(rows), 4)
        self.table.setHorizontalHeaderLabels(
            [tr("chips_kind"), tr("chips_names"), tr("hwcode"), tr("chips_have")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)  # the long names
        for row, (kind, names, hw, _code) in enumerate(rows):
            for column, text in enumerate((kind, names, hw, "")):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.search)
        layout.addWidget(self.summary)
        layout.addWidget(self.table, 1)
        self.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()  # a DA imported meanwhile may have changed the coverage

    def refresh(self) -> None:
        """Mark each MediaTek chip with whether its DA file is in the loaders folder."""
        covered = self._covered()
        have = total = 0
        for row, code in enumerate(self._codes):
            item = self.table.item(row, 3)
            if code is None:  # SPD: the FDL files are set per session in the settings
                item.setText(tr("chips_via_settings"))
                item.setForeground(_MUTED)
                continue
            total += 1
            if covered is None:
                item.setText("\u2014")
                item.setForeground(_MUTED)
            elif code in covered:
                item.setText(f"\u2713 {tr('chips_yes')}")
                item.setForeground(_GREEN)
                have += 1
            else:
                item.setText(f"\u2717 {tr('chips_no')}")
                item.setForeground(_RED)
        if covered is None:
            self.summary.setText(tr("chips_no_dir"))
        else:
            self.summary.setText(tr("chips_have_summary").format(have=have, total=total))

    def _covered(self) -> set[int] | None:
        """The hw codes with a DA file present; None if it can't be told."""
        if not self.loaders_dir:
            return None
        path = os.path.join(self.loaders_dir, INDEX_NAME)
        if not os.path.exists(path):
            return set()
        try:
            entries = load_index(path)
        except LoaderError:
            return None
        covered: set[int] = set()
        for entry in entries:
            da = entry.files.get("da")
            if da and os.path.isfile(da):
                covered |= entry.hw_codes
        return covered

    def _filter(self, text: str) -> None:
        wanted = text.strip().lower()
        for row in range(self.table.rowCount()):
            names = " ".join(self.table.item(row, column).text() for column in range(3))
            self.table.setRowHidden(row, wanted not in names.lower())
