"""Settings page: the technician's files, the language and driver links."""

import os
from dataclasses import replace

import sryatool

from PySide6.QtCore import QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.settings import Settings
from sryatool.core.updates import check_latest
from sryatool.ui.present import import_summary
from sryatool.ui.problems import explain
from sryatool.ui.strings import tr
from sryatool.ui.workers import ImportWorker, UpdateWorker, start_in_thread

_DRIVERS = (
    ("driver_usbdk", "https://github.com/daynix/UsbDk/releases"),
    ("driver_google", "https://developer.android.com/studio/run/win-usb"),
)


class _FileRow(QWidget):
    """One file the technician supplies: its path, and buttons to set or clear it."""

    changed = Signal(str)

    def __init__(self, title: str, path: str, kind: str = "Binary (*.bin)",
                 unset: str = "file_not_set"):
        super().__init__()
        self.setObjectName("Plain")
        self._title = title
        self._kind = kind
        self._unset = unset  # what an empty path means
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.pick_button = QPushButton(tr("pick_file"))
        self.pick_button.clicked.connect(self._pick)
        self.clear_button = QPushButton(tr("clear_file"))
        self.clear_button.clicked.connect(lambda: self._set(""))

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.pick_button)
        layout.addWidget(self.clear_button)
        self._show(path)

    def _pick(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, self._title, os.path.dirname(self._path),
            f"{self._kind};;All files (*)")
        if path:
            self._set(path)

    def _set(self, path: str) -> None:
        self._show(path)
        self.changed.emit(path)

    def _show(self, path: str) -> None:
        self._path = path
        shown = os.path.normpath(path) if path else tr(self._unset)
        if path and not os.path.isfile(path):
            shown += f"  ({tr('file_missing')})"
        self.label.setText(f"{self._title}:\n{shown}")
        self.clear_button.setEnabled(bool(path))


class SettingsPage(QWidget):
    changed = Signal(object)  # Settings

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.logbus = logbus
        self._settings = Settings()
        self._worker = None
        self._thread = None
        self._update_worker = None
        self._update_thread = None
        self._update_info = None

        updates = self._updates_box()

        self.da = _FileRow(tr("da_file"), "")
        self.preloader = _FileRow(tr("preloader_file"), "")
        files_hint = QLabel(tr("files_hint"))
        files_hint.setWordWrap(True)
        files = QGroupBox(tr("mtk_files"))
        files_layout = QVBoxLayout(files)
        files_layout.addWidget(files_hint)
        files_layout.addWidget(self.da)
        files_layout.addWidget(self.preloader)
        self.loaders_dir = ""  # set by the app
        self.loaders_button = QPushButton(tr("open_loaders"))
        self.loaders_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.loaders_dir)))
        files_layout.addWidget(self.loaders_button)
        self.import_button = QPushButton(tr("import_da"))
        self.import_button.clicked.connect(self._import_da)
        import_hint = QLabel(tr("import_da_hint"))
        import_hint.setWordWrap(True)
        self.import_result = QLabel()
        self.import_result.setWordWrap(True)
        self.import_result.hide()
        files_layout.addWidget(self.import_button)
        files_layout.addWidget(import_hint)
        files_layout.addWidget(self.import_result)

        spd_hint = QLabel(tr("spd_files_hint"))
        spd_hint.setWordWrap(True)
        program = "Programs (*.exe)"
        self.spd_dump = _FileRow(tr("spd_dump_file"), "", program, "clear_unset")
        self.fdl1 = _FileRow(tr("fdl1_file"), "", unset="clear_unset")
        self.fdl2 = _FileRow(tr("fdl2_file"), "", unset="clear_unset")
        self.fdl1_addr, self.fdl2_addr = QLineEdit(), QLineEdit()
        spd = QGroupBox(tr("spd_files"))
        spd_layout = QVBoxLayout(spd)
        spd_layout.addWidget(spd_hint)
        spd_layout.addWidget(self.spd_dump)
        for name, row, address in (("fdl1_addr", self.fdl1, self.fdl1_addr),
                                   ("fdl2_addr", self.fdl2, self.fdl2_addr)):
            address.setPlaceholderText("0x…")
            address.setMaxLength(10)
            line = QHBoxLayout()
            line.addWidget(QLabel(tr(name)))
            line.addWidget(address, 1)
            spd_layout.addWidget(row)
            spd_layout.addLayout(line)

        self.adb = _FileRow(tr("adb_file"), "", program, "tool_default")
        self.fastboot = _FileRow(tr("fastboot_file"), "", program, "tool_default")
        google = QGroupBox(tr("google_files"))
        google_layout = QVBoxLayout(google)
        google_layout.addWidget(self.adb)
        google_layout.addWidget(self.fastboot)

        self.language = QComboBox()
        self.language.addItem("العربية", "ar")
        self.language.addItem("English", "en")
        language_hint = QLabel(tr("language_hint"))
        language_box = QGroupBox(tr("language"))
        language_layout = QVBoxLayout(language_box)
        language_layout.addWidget(self.language)
        language_layout.addWidget(language_hint)

        drivers = QGroupBox(tr("drivers"))
        drivers_layout = QVBoxLayout(drivers)
        drivers_hint = QLabel(tr("drivers_hint"))
        drivers_hint.setWordWrap(True)
        drivers_layout.addWidget(drivers_hint)
        for key, url in _DRIVERS:
            link = QLabel(f'<a href="{url}">{tr(key)}</a>')
            link.setOpenExternalLinks(True)
            drivers_layout.addWidget(link)

        title = QLabel(tr("settings"))
        title.setObjectName("PageTitle")

        content = QWidget()
        boxes = QVBoxLayout(content)
        boxes.setContentsMargins(0, 0, 8, 0)
        for box in (updates, files, spd, google, language_box, drivers):
            boxes.addWidget(box)
        boxes.addStretch()
        self._file_boxes = (files, spd, google)
        self.scroll = scroll = QScrollArea()  # a small window must not squeeze the texts
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(scroll)

        self._rows = {"da_file": self.da, "preloader_file": self.preloader,
                      "spd_dump_file": self.spd_dump, "fdl1_file": self.fdl1,
                      "fdl2_file": self.fdl2, "adb_file": self.adb,
                      "fastboot_file": self.fastboot}
        self._addresses = {"fdl1_addr": self.fdl1_addr, "fdl2_addr": self.fdl2_addr}
        for name, row in self._rows.items():
            row.changed.connect(lambda path, n=name: self.change(**{n: path}))
        for name, field in self._addresses.items():
            field.editingFinished.connect(
                lambda n=name, f=field: self.change(**{n: f.text().strip()}))
        self.language.currentIndexChanged.connect(
            lambda _index: self.change(language=self.language.currentData()))

    def _updates_box(self) -> QGroupBox:
        self.update_label = QLabel(f"{tr('current_version')}: {sryatool.__version__}")
        self.update_label.setWordWrap(True)
        self.check_button = QPushButton(tr("check_update"))
        self.check_button.clicked.connect(self._check_update)
        self.download_button = QPushButton(tr("download_update"))
        self.download_button.setObjectName("Primary")
        self.download_button.clicked.connect(self._download_update)
        self.download_button.hide()
        box = QGroupBox(tr("updates"))
        layout = QVBoxLayout(box)
        layout.addWidget(self.update_label)
        buttons = QHBoxLayout()
        buttons.addWidget(self.check_button)
        buttons.addWidget(self.download_button)
        buttons.addStretch()
        layout.addLayout(buttons)
        return box

    def _check_update(self) -> None:
        if self._update_thread is not None:
            return
        self.check_button.setEnabled(False)
        self.download_button.hide()
        self.update_label.setText(tr("checking_update"))
        self._update_worker = UpdateWorker(sryatool.__version__, check_latest)
        self._update_worker.finished.connect(self._on_update)
        self._update_thread = start_in_thread(
            self._update_worker, self, self._update_done)

    @Slot(object)
    def _on_update(self, info) -> None:
        self._update_info = info
        messages = {
            "available": tr("update_available").format(version=info.latest or "?"),
            "current": tr("update_current"), "no_release": tr("update_none"),
            "offline": tr("update_offline"), "error": tr("update_error")}
        self.update_label.setText(messages.get(info.status, tr("update_error")))
        self.download_button.setVisible(info.status == "available" and bool(info.url))

    @Slot()
    def _update_done(self) -> None:
        self._update_worker = self._update_thread = None
        self.check_button.setEnabled(True)

    def _download_update(self) -> None:
        if self._update_info is not None and self._update_info.url:
            QDesktopServices.openUrl(QUrl(self._update_info.url))

    def _import_da(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("import_da"), self.loaders_dir)
        if not folder:
            return
        self.import_button.setEnabled(False)
        self.import_result.setText(tr("importing"))
        self.import_result.show()
        self._worker = ImportWorker(folder, self.loaders_dir)
        self._worker.finished.connect(self._on_import)
        self._thread = start_in_thread(self._worker, self, self._on_imported)

    @property
    def importing(self) -> bool:
        return self._thread is not None

    @Slot(object)
    def _on_import(self, result) -> None:
        text = (f"{tr('import_failed')}: {explain(result)}" if isinstance(result, str)
                else import_summary(result))
        self.import_result.setText(text)
        self.logbus.log(text)

    @Slot()
    def _on_imported(self) -> None:
        self._worker = self._thread = None
        self.import_button.setEnabled(True)

    def set_device_busy(self, busy: bool) -> None:
        """A running job must finish with the loaders and tools it started with."""
        for box in self._file_boxes:
            box.setEnabled(not busy)

    def show_settings(self, settings: Settings) -> None:
        """Show ``settings`` without reporting them as a change."""
        self._settings = settings
        for name, row in self._rows.items():
            row._show(getattr(settings, name))
        for name, field in self._addresses.items():
            field.setText(getattr(settings, name))
        self.language.blockSignals(True)
        self.language.setCurrentIndex(self.language.findData(settings.language))
        self.language.blockSignals(False)

    def change(self, **values) -> None:
        self._settings = replace(self._settings, **values)
        self.changed.emit(self._settings)
