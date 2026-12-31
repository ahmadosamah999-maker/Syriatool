"""Settings page: the technician's files, SPD presets/PAC extraction, language and drivers."""

import os
from dataclasses import replace

from PySide6.QtCore import QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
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

from sryatool.core.drivers import describe_install
from sryatool.core.loader_downloader import download_mtk_loaders
from sryatool.core.loaders import LoaderError, import_da_folder
from sryatool.core.qcom_loaders import QcomLoaderError, import_firehose_folder
from sryatool.core.ota_updater import (
    DEFAULT_OTA_MANIFEST_URL,
    ota_summary_text,
    run_ota_update,
)
from sryatool.core.pac_extractor import (
    chip_folder_slug,
    extract_fdl_from_pac,
    find_local_spd_fdls,
    load_spd_profiles,
    parse_pac_header,
)
from sryatool.core.settings import Settings
from sryatool.ui.confirm import confirm
from sryatool.ui.present import import_summary
from sryatool.ui.strings import is_rtl, tr
from sryatool.ui.workers import DriverInstallWorker, start_in_thread

_DRIVERS = (
    ("driver_usbdk", "https://github.com/daynix/UsbDk/releases"),
    ("driver_google", "https://developer.android.com/studio/run/win-usb"),
)


class _FileRow(QWidget):
    """One file the technician supplies: its path, and buttons to set or clear it."""

    changed = Signal(str)

    def __init__(self, title: str, path: str):
        super().__init__()
        self.setObjectName("Plain")
        self._title = title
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
            "Binary (*.bin);;All files (*)")
        if path:
            self._set(path)

    def _set(self, path: str) -> None:
        self._show(path)
        self.changed.emit(path)

    def _show(self, path: str) -> None:
        self._path = path
        shown = os.path.normpath(path) if path else tr("file_not_set")
        if path and not os.path.isfile(path):
            shown += f"  ({tr('file_missing')})"
        self.label.setText(f"{self._title}:\n{shown}")
        self.clear_button.setEnabled(bool(path))


class _DownloadLoadersWorker(QObject):
    finished = Signal(object)

    def __init__(self, loaders_dir: str):
        super().__init__()
        self._loaders_dir = loaders_dir

    @Slot()
    def run(self) -> None:
        self.finished.emit(download_mtk_loaders(self._loaders_dir))


class _OtaUpdateWorker(QObject):
    finished = Signal(object)

    def __init__(self, user_config_dir: str, loaders_dir: str, manifest_url: str):
        super().__init__()
        self._user_config_dir = user_config_dir
        self._loaders_dir = loaders_dir
        self._manifest_url = manifest_url

    @Slot()
    def run(self) -> None:
        self.finished.emit(
            run_ota_update(self._user_config_dir, self._loaders_dir, self._manifest_url)
        )


class SettingsPage(QWidget):
    changed = Signal(object)  # Settings
    ota_completed = Signal(object)  # OtaUpdateResult

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.logbus = logbus
        self._settings = Settings()
        self._dl_worker = None
        self._dl_thread = None
        self._drv_worker = None
        self._drv_thread = None
        self._ota_worker = None
        self._ota_thread = None
        self.user_config_dir = ""  # set by the app
        self.bundle_dir = ""  # set by the app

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
        self.download_loaders_button = QPushButton(tr("download_loaders"))
        self.download_loaders_button.setObjectName("Primary")
        self.download_loaders_button.clicked.connect(self._download_loaders)
        self.mtk_transport = QComboBox()
        self.mtk_transport.addItem(tr("transport_auto"), "auto")
        self.mtk_transport.addItem(tr("transport_serial"), "serial")
        self.mtk_transport.addItem(tr("transport_usb"), "usb")
        transport_row = QHBoxLayout()
        transport_row.addWidget(QLabel(tr("mtk_transport")))
        transport_row.addWidget(self.mtk_transport, 1)
        files_layout.addLayout(transport_row)
        files_layout.addWidget(self.download_loaders_button)
        files_layout.addWidget(self.import_button)
        files_layout.addWidget(import_hint)
        files_layout.addWidget(self.import_result)

        self.spd_preset = QComboBox()
        self.fdl1 = _FileRow(tr("fdl1_file"), "")
        self.fdl2 = _FileRow(tr("fdl2_file"), "")
        self.fdl1_addr = QLineEdit("0x5000")
        self.fdl2_addr = QLineEdit("0x9efffe00")
        self.extract_pac_button = QPushButton(tr("extract_pac_fdl"))
        self.extract_pac_button.clicked.connect(self._extract_pac)
        self.spd_pac_result = QLabel()
        self.spd_pac_result.setWordWrap(True)
        self.spd_pac_result.hide()
        spd_hint = QLabel(tr("spd_files_hint"))
        spd_hint.setWordWrap(True)
        spd_box = QGroupBox(tr("spd_files"))
        spd_layout = QVBoxLayout(spd_box)
        spd_layout.addWidget(spd_hint)
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(tr("spd_preset")))
        preset_row.addWidget(self.spd_preset, 1)
        spd_layout.addLayout(preset_row)
        spd_layout.addWidget(self.extract_pac_button)
        spd_layout.addWidget(self.spd_pac_result)
        spd_layout.addWidget(self.fdl1)
        addr1_row = QHBoxLayout()
        addr1_row.addWidget(QLabel(tr("fdl1_addr")))
        addr1_row.addWidget(self.fdl1_addr, 1)
        spd_layout.addLayout(addr1_row)
        spd_layout.addWidget(self.fdl2)
        addr2_row = QHBoxLayout()
        addr2_row.addWidget(QLabel(tr("fdl2_addr")))
        addr2_row.addWidget(self.fdl2_addr, 1)
        spd_layout.addLayout(addr2_row)

        self.qcom_firehose = _FileRow(tr("qcom_firehose_file"), "")
        self.qcom_memory = QComboBox()
        self.qcom_memory.addItem(tr("qcom_mem_auto"), "auto")
        self.qcom_memory.addItem("UFS", "ufs")
        self.qcom_memory.addItem("eMMC", "emmc")
        self.import_firehose_button = QPushButton(tr("import_firehose"))
        self.import_firehose_button.clicked.connect(self._import_firehose)
        self.qcom_import_result = QLabel()
        self.qcom_import_result.setWordWrap(True)
        self.qcom_import_result.hide()
        qcom_hint = QLabel(tr("qcom_files_hint"))
        qcom_hint.setWordWrap(True)
        qcom_box = QGroupBox(tr("qcom_files"))
        qcom_layout = QVBoxLayout(qcom_box)
        qcom_layout.addWidget(qcom_hint)
        qcom_layout.addWidget(self.qcom_firehose)
        qmem_row = QHBoxLayout()
        qmem_row.addWidget(QLabel(tr("qcom_memory")))
        qmem_row.addWidget(self.qcom_memory, 1)
        qcom_layout.addLayout(qmem_row)
        qcom_layout.addWidget(self.import_firehose_button)
        qcom_layout.addWidget(self.qcom_import_result)

        self.ota_url = QLineEdit()
        self.ota_url.setPlaceholderText(DEFAULT_OTA_MANIFEST_URL)
        self.ota_update_button = QPushButton(tr("ota_update_now"))
        self.ota_update_button.setObjectName("Primary")
        self.ota_update_button.clicked.connect(self.trigger_ota_update)
        self.ota_result = QLabel()
        self.ota_result.setWordWrap(True)
        self.ota_result.hide()
        ota_hint = QLabel(tr("ota_hint"))
        ota_hint.setWordWrap(True)
        ota_box = QGroupBox(tr("ota_box"))
        ota_layout = QVBoxLayout(ota_box)
        ota_layout.addWidget(ota_hint)
        ota_row = QHBoxLayout()
        ota_row.addWidget(QLabel(tr("ota_url_label")))
        ota_row.addWidget(self.ota_url, 1)
        ota_layout.addLayout(ota_row)
        ota_layout.addWidget(self.ota_update_button)
        ota_layout.addWidget(self.ota_result)

        self.enable_write = QCheckBox(tr("enable_write"))
        write_hint = QLabel(tr("write_mode_hint"))
        write_hint.setWordWrap(True)
        write_box = QGroupBox(tr("write_mode"))
        write_layout = QVBoxLayout(write_box)
        write_layout.addWidget(self.enable_write)
        write_layout.addWidget(write_hint)

        self.language = QComboBox()
        self.language.addItem("العربية", "ar")
        self.language.addItem("English", "en")
        language_hint = QLabel(tr("language_hint"))
        language_box = QGroupBox(tr("language"))
        language_layout = QVBoxLayout(language_box)
        language_layout.addWidget(self.language)
        language_layout.addWidget(language_hint)

        self.theme = QComboBox()
        self.theme.addItem("أزرق (Blue)", "blue")
        self.theme.addItem("أسود (Black)", "black")
        self.theme.addItem("فاتح (Light)", "light")
        theme_box = QGroupBox("المظهر / Appearance")
        theme_layout = QVBoxLayout(theme_box)
        theme_layout.addWidget(self.theme)
        self.english_commands = QCheckBox("أوامر الأزرار بالإنجليزية / English command labels")
        theme_layout.addWidget(self.english_commands)

        drivers = QGroupBox(tr("drivers"))
        drivers_layout = QVBoxLayout(drivers)
        drivers_hint = QLabel(tr("drivers_hint"))
        drivers_hint.setWordWrap(True)
        drivers_layout.addWidget(drivers_hint)
        for key, url in _DRIVERS:
            link = QLabel(f'<a href="{url}">{tr(key)}</a>')
            link.setOpenExternalLinks(True)
            drivers_layout.addWidget(link)
        self.drivers_dir = ""  # set by the app
        self.open_drivers_button = QPushButton(tr("open_drivers"))
        self.open_drivers_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.drivers_dir)))
        self.install_drivers_button = QPushButton(tr("install_drivers"))
        self.install_drivers_button.clicked.connect(self._install_drivers)
        self.drivers_result = QLabel()
        self.drivers_result.setWordWrap(True)
        self.drivers_result.hide()
        driver_btns = QHBoxLayout()
        driver_btns.addWidget(self.install_drivers_button)
        driver_btns.addWidget(self.open_drivers_button)
        drivers_layout.addLayout(driver_btns)
        drivers_layout.addWidget(self.drivers_result)

        title = QLabel(tr("settings"))
        title.setObjectName("PageTitle")

        content = QWidget()
        boxes = QVBoxLayout(content)
        boxes.setContentsMargins(0, 0, 8, 0)
        for box in (ota_box, files, spd_box, qcom_box, write_box, language_box, theme_box, drivers):
            boxes.addWidget(box)
        boxes.addStretch()
        scroll = QScrollArea()  # a small window must not squeeze the texts
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addWidget(scroll)

        self.load_spd_presets()

        self.da.changed.connect(lambda path: self.change(da_file=path))
        self.preloader.changed.connect(lambda path: self.change(preloader_file=path))
        self.mtk_transport.currentIndexChanged.connect(
            lambda _index: self.change(mtk_transport=self.mtk_transport.currentData()))
        self.spd_preset.currentIndexChanged.connect(self._on_spd_preset_changed)
        self.fdl1.changed.connect(lambda path: self.change(spd_fdl1_file=path))
        self.fdl2.changed.connect(lambda path: self.change(spd_fdl2_file=path))
        self.fdl1_addr.editingFinished.connect(
            lambda: self.change(spd_fdl1_addr=self.fdl1_addr.text().strip() or "0x5000"))
        self.fdl2_addr.editingFinished.connect(
            lambda: self.change(spd_fdl2_addr=self.fdl2_addr.text().strip() or "0x9efffe00"))
        self.qcom_firehose.changed.connect(lambda path: self.change(qcom_firehose_file=path))
        self.qcom_memory.currentIndexChanged.connect(
            lambda _index: self.change(qcom_memory=self.qcom_memory.currentData()))
        self.ota_url.editingFinished.connect(
            lambda: self.change(ota_manifest_url=self.ota_url.text().strip()))
        self.enable_write.toggled.connect(self._on_enable_write_toggled)
        self.language.currentIndexChanged.connect(
            lambda _index: self.change(language=self.language.currentData()))
        self.theme.currentIndexChanged.connect(self._on_theme_changed)
        self.english_commands.toggled.connect(self._on_english_commands_toggled)

    def _on_theme_changed(self, _index: int) -> None:
        name = self.theme.currentData()
        self.change(theme=name)
        self._apply_theme(name)

    def _on_english_commands_toggled(self, on: bool) -> None:
        self.change(english_commands=on)
        from sryatool.ui.strings import cmd, set_english_commands
        set_english_commands(on)
        app = QApplication.instance()
        if app is not None:  # relabel every command button already on screen
            for widget in app.allWidgets():
                key = widget.property("cmdKey")
                if key and hasattr(widget, "setText"):
                    widget.setText(cmd(key))

    def _apply_theme(self, name: str) -> None:
        """Re-skin the whole app immediately, so the choice is visible at once."""
        from sryatool.ui.strings import is_rtl
        from sryatool.ui.theme import RTL_EXTRA, stylesheet
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(name) + (RTL_EXTRA if is_rtl() else ""))

    def load_spd_presets(self, loaders_dir: str = "", bundle_dir: str = "") -> None:
        """Populate SPD chip presets from ``spd_profiles.json`` without changing current settings."""
        if loaders_dir:
            self.loaders_dir = loaders_dir
        presets = load_spd_profiles(self.loaders_dir or None, bundle_dir or None)
        self.spd_preset.blockSignals(True)
        self.spd_preset.clear()
        self.spd_preset.addItem(tr("spd_preset_custom"), None)
        for preset in presets:
            models = ", ".join(preset.get("models", [])[:3])
            label = f"{preset['chip']} ({models})" if models else preset["chip"]
            self.spd_preset.addItem(label, preset)
        self.spd_preset.setCurrentIndex(0)
        self.spd_preset.blockSignals(False)

    def apply_spd_model_config(self, chip: str, fdl1_addr: str, fdl2_addr: str) -> None:
        """Auto-apply SPD FDL load addresses and local FDL binaries for a chosen model."""
        updates: dict[str, str] = {
            "spd_fdl1_addr": fdl1_addr,
            "spd_fdl2_addr": fdl2_addr,
        }
        self.fdl1_addr.blockSignals(True)
        self.fdl1_addr.setText(fdl1_addr)
        self.fdl1_addr.blockSignals(False)
        self.fdl2_addr.blockSignals(True)
        self.fdl2_addr.setText(fdl2_addr)
        self.fdl2_addr.blockSignals(False)
        f1, f2 = find_local_spd_fdls(self.loaders_dir, chip)
        if f1 and f2:
            self.fdl1._show(f1)
            self.fdl2._show(f2)
            updates["spd_fdl1_file"] = f1
            updates["spd_fdl2_file"] = f2
        self.change(**updates)

    def _on_spd_preset_changed(self, _index: int) -> None:
        preset = self.spd_preset.currentData()
        if not isinstance(preset, dict):
            return
        updates: dict[str, str] = {
            "spd_fdl1_addr": preset["fdl1_addr"],
            "spd_fdl2_addr": preset["fdl2_addr"],
        }
        self.fdl1_addr.blockSignals(True)
        self.fdl1_addr.setText(preset["fdl1_addr"])
        self.fdl1_addr.blockSignals(False)
        self.fdl2_addr.blockSignals(True)
        self.fdl2_addr.setText(preset["fdl2_addr"])
        self.fdl2_addr.blockSignals(False)

        f1, f2 = find_local_spd_fdls(self.loaders_dir, preset["chip"])
        if f1 and f2:
            self.fdl1._show(f1)
            self.fdl2._show(f2)
            updates["spd_fdl1_file"] = f1
            updates["spd_fdl2_file"] = f2
        self.change(**updates)

    def _extract_pac(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, tr("extract_pac_fdl"), self.loaders_dir,
            "Unisoc/SPD Firmware (*.pac);;All files (*)")
        if path:
            self.extract_pac_file(path)

    def extract_pac_file(self, pac_path: str) -> bool:
        """Extract raw FDL1/FDL2 from ``pac_path`` into ``loaders/spd/<chip>/`` and select them."""
        try:
            info = parse_pac_header(pac_path)
            preset = self.spd_preset.currentData()
            slug_source = (
                preset["chip"] if isinstance(preset, dict)
                else (info.product_name or os.path.splitext(os.path.basename(pac_path))[0])
            )
            base_dir = self.loaders_dir or os.path.dirname(os.path.abspath(pac_path))
            out_dir = os.path.join(base_dir, "spd", chip_folder_slug(slug_source))
            extracted = extract_fdl_from_pac(pac_path, out_dir)
        except (OSError, ValueError) as exc:
            text = f"{tr('extract_pac_failed')}: {exc}"
            self.spd_pac_result.setText(text)
            self.spd_pac_result.show()
            self.logbus.log(text)
            return False

        if not extracted:
            text = tr("extract_pac_missing")
            self.spd_pac_result.setText(text)
            self.spd_pac_result.show()
            self.logbus.log(text)
            return False

        updates: dict[str, str] = {}
        if "fdl1" in extracted:
            self.fdl1._show(extracted["fdl1"])
            updates["spd_fdl1_file"] = extracted["fdl1"]
        if "fdl2" in extracted:
            self.fdl2._show(extracted["fdl2"])
            updates["spd_fdl2_file"] = extracted["fdl2"]
        if updates:
            self.change(**updates)

        names = ", ".join(os.path.basename(p) for p in extracted.values())
        text = f"{tr('extract_pac_ok')}: {names} -> {os.path.normpath(out_dir)}"
        self.spd_pac_result.setText(text)
        self.spd_pac_result.show()
        self.logbus.log(text)
        return True

    def _on_enable_write_toggled(self, on: bool) -> None:
        if on and not confirm(
            self,
            tr("enable_write_confirm_title"),
            tr("enable_write_confirm_text"),
            tr("enable_write_confirm_action"),
        ):
            self.enable_write.blockSignals(True)
            self.enable_write.setChecked(False)
            self.enable_write.blockSignals(False)
            return
        self.change(enable_write=on)

    def _install_drivers(self) -> None:
        if self._drv_thread is not None:
            return
        self.install_drivers_button.setEnabled(False)
        self.drivers_result.setText(tr("drivers_installing"))
        self.drivers_result.show()
        self._drv_worker = DriverInstallWorker(self.drivers_dir)
        self._drv_worker.finished.connect(self._on_drivers_installed)
        self._drv_thread = start_in_thread(self._drv_worker, self, self._on_drivers_idle)

    @Slot(object)
    def _on_drivers_installed(self, result) -> None:
        text = "\n".join(line for line, _level in describe_install(result))
        self.drivers_result.setText(text)
        self.logbus.log(text)

    @Slot()
    def _on_drivers_idle(self) -> None:
        self._drv_worker = self._drv_thread = None
        self.install_drivers_button.setEnabled(True)

    def trigger_ota_update(self) -> None:
        """Start cloud OTA update in a background thread (safe to call from ModelsPage too)."""
        if self._ota_thread is not None:
            return
        self.ota_update_button.setEnabled(False)
        self.ota_result.setText(tr("ota_checking"))
        self.ota_result.show()
        self.logbus.log(tr("ota_checking"))
        cfg_dir = self.user_config_dir or os.path.join(
            os.path.expanduser("~"), "Syriatool", "config"
        )
        ldr_dir = self.loaders_dir or os.path.join(
            os.path.expanduser("~"), "Syriatool", "loaders"
        )
        url = self.ota_url.text().strip()
        self._ota_worker = _OtaUpdateWorker(cfg_dir, ldr_dir, url)
        self._ota_worker.finished.connect(self._on_ota_finished)
        self._ota_thread = start_in_thread(self._ota_worker, self, self._on_ota_idle)

    @Slot(object)
    def _on_ota_finished(self, result) -> None:
        lang = "ar" if is_rtl() else "en"
        text = ota_summary_text(result, lang)
        self.ota_result.setText(text)
        self.ota_result.show()
        self.logbus.log(text)
        self.ota_completed.emit(result)

    @Slot()
    def _on_ota_idle(self) -> None:
        self._ota_worker = self._ota_thread = None
        self.ota_update_button.setEnabled(True)

    def _download_loaders(self) -> None:
        if self._dl_thread is not None:
            return
        self.download_loaders_button.setEnabled(False)
        self.import_result.setText(tr("downloading_loaders"))
        self.import_result.show()
        self.logbus.log(tr("downloading_loaders"))
        self._dl_worker = _DownloadLoadersWorker(self.loaders_dir)
        self._dl_worker.finished.connect(self._on_loaders_downloaded)
        self._dl_thread = start_in_thread(self._dl_worker, self, self._on_dl_idle)

    @Slot(object)
    def _on_loaders_downloaded(self, result) -> None:
        if not result.ok:
            text = f"{tr('download_loaders_failed')}: {result.error}"
        else:
            parts = [import_summary(result.da_import)]
            if result.preloaders_added:
                parts.append(f"{tr('preloaders_added')}: {len(result.preloaders_added)}")
            text = "\n".join(parts)
        self.import_result.setText(text)
        self.import_result.show()
        self.logbus.log(text)

    @Slot()
    def _on_dl_idle(self) -> None:
        self._dl_worker = self._dl_thread = None
        self.download_loaders_button.setEnabled(True)

    def apply_qcom_model_config(self, memory: str) -> None:
        """Auto-apply Qualcomm storage memory type (ufs/emmc) for a chosen model."""
        mem = memory.lower() if memory and memory.lower() in ("ufs", "emmc") else "auto"
        idx = self.qcom_memory.findData(mem)
        if idx >= 0:
            self.qcom_memory.blockSignals(True)
            self.qcom_memory.setCurrentIndex(idx)
            self.qcom_memory.blockSignals(False)
        self.change(qcom_memory=mem)

    def _import_firehose(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("import_firehose"), self.loaders_dir)
        if not folder:
            return
        try:
            res = import_firehose_folder(folder, self.loaders_dir)
        except (OSError, QcomLoaderError) as exc:
            text = f"{tr('import_failed')}: {exc}"
        else:
            if res.added:
                chips = ", ".join(sorted({tag for _rel, tag in res.added}))
                text = f"{tr('import_firehose_ok')}: {chips} ({len(res.added)})"
            else:
                text = tr("import_firehose_none")
        self.qcom_import_result.setText(text)
        self.qcom_import_result.show()
        self.logbus.log(text)

    def _import_da(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("import_da"), self.loaders_dir)
        if not folder:
            return
        try:
            result = import_da_folder(folder, self.loaders_dir)
        except (OSError, LoaderError) as exc:
            text = f"{tr('import_failed')}: {exc}"
        else:
            text = import_summary(result)
        self.import_result.setText(text)
        self.import_result.show()
        self.logbus.log(text)

    def show_settings(self, settings: Settings) -> None:
        """Show ``settings`` without reporting them as a change."""
        self._settings = settings
        self.da._show(settings.da_file)
        self.preloader._show(settings.preloader_file)
        self.mtk_transport.blockSignals(True)
        self.mtk_transport.setCurrentIndex(self.mtk_transport.findData(settings.mtk_transport))
        self.mtk_transport.blockSignals(False)
        self.fdl1._show(settings.spd_fdl1_file)
        self.fdl2._show(settings.spd_fdl2_file)
        self.fdl1_addr.blockSignals(True)
        self.fdl1_addr.setText(settings.spd_fdl1_addr)
        self.fdl1_addr.blockSignals(False)
        self.fdl2_addr.blockSignals(True)
        self.fdl2_addr.setText(settings.spd_fdl2_addr)
        self.fdl2_addr.blockSignals(False)
        self.qcom_firehose._show(settings.qcom_firehose_file)
        self.qcom_memory.blockSignals(True)
        self.qcom_memory.setCurrentIndex(self.qcom_memory.findData(settings.qcom_memory))
        self.qcom_memory.blockSignals(False)
        self.ota_url.blockSignals(True)
        self.ota_url.setText(settings.ota_manifest_url)
        self.ota_url.blockSignals(False)
        self.enable_write.blockSignals(True)
        self.enable_write.setChecked(settings.enable_write)
        self.enable_write.blockSignals(False)
        self.language.blockSignals(True)
        self.language.setCurrentIndex(self.language.findData(settings.language))
        self.language.blockSignals(False)
        self.theme.blockSignals(True)
        self.theme.setCurrentIndex(self.theme.findData(settings.theme))
        self.theme.blockSignals(False)
        self.english_commands.blockSignals(True)
        self.english_commands.setChecked(settings.english_commands)
        self.english_commands.blockSignals(False)

    def change(self, **values) -> None:
        self._settings = replace(self._settings, **values)
        self.changed.emit(self._settings)
