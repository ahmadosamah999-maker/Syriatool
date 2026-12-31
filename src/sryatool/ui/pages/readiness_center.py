"""Readiness Center tab: 1. Drivers Doctor -> 2. Files & Loaders Vault -> 3. Verified Ops & QCOM XML Flash."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.brand_loaders import import_brand_loaders
from sryatool.core.drivers import (
    DriverAuditReport,
    audit_windows_drivers,
    install_inf_drivers,
    launch_driver_installer,
    open_device_manager,
)
from sryatool.core.qcom_flash_worker import QcomFlashParams, QcomFlashWorker
from sryatool.core.readiness import evaluate_readiness, inspect_any_firmware
from sryatool.engines.qcom_backend import parse_rawprogram_xml
from sryatool.scatter.parser import is_protected
from sryatool.ui.confirm import confirm
from sryatool.ui.icons import icon
from sryatool.ui.present import result_lines, size_text
from sryatool.ui.strings import is_rtl, tr
from sryatool.ui.workers import start_in_thread


class _DriverAuditWorker(QObject):
    finished = Signal(object)

    def __init__(self, drivers_dir: str):
        super().__init__()
        self._drivers_dir = drivers_dir

    @Slot()
    def run(self) -> None:
        self.finished.emit(audit_windows_drivers(self._drivers_dir))


class _DriverInstallWorker(QObject):
    finished = Signal(object)

    def __init__(self, drivers_dir: str):
        super().__init__()
        self._drivers_dir = drivers_dir

    @Slot()
    def run(self) -> None:
        self.finished.emit(install_inf_drivers(self._drivers_dir))


class QcomXmlFlashDialog(QDialog):
    """Guarded Qualcomm EDL rawprogram*.xml flash dialog (EFS/modemst/persist permanently locked)."""

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._xml_path = ""
        self._fw_dir = ""
        self._items = []
        self._worker = None
        self._thread = None

        self.setWindowTitle(tr("qcom_xml_flash_title"))
        self.setMinimumSize(640, 480)

        self.pick_button = QPushButton(icon("folder"), tr("qcom_pick_xml"))
        self.pick_button.clicked.connect(self._pick_xml)
        self.path_label = QLabel(tr("qcom_xml_hint"))
        self.path_label.setWordWrap(True)

        self.part_list = QListWidget()
        self.part_list.itemChanged.connect(lambda _i: self._update_controls())

        self.flash_button = QPushButton(icon("flash"), tr("flash_selected"))
        self.flash_button.setObjectName("Danger")
        self.flash_button.clicked.connect(self._confirm_and_flash)
        self.close_button = QPushButton(tr("cancel"))
        self.close_button.clicked.connect(self.reject)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)

        btns = QHBoxLayout()
        btns.addWidget(self.flash_button, 1)
        btns.addWidget(self.close_button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.pick_button)
        layout.addWidget(self.path_label)
        layout.addWidget(self.part_list, 1)
        layout.addWidget(self.progress)
        layout.addWidget(self.status_label)
        layout.addLayout(btns)
        self._update_controls()

    def load_xml(self, xml_path: str) -> bool:
        self.part_list.clear()
        self._items = []
        self._xml_path = ""
        self._fw_dir = ""
        try:
            with open(xml_path, encoding="utf-8-sig") as handle:
                items = parse_rawprogram_xml(handle.read())
        except Exception as exc:
            self.status_label.setText(f"✖ {exc}")
            self._update_controls()
            return False
        self._xml_path = xml_path
        self._fw_dir = os.path.dirname(os.path.abspath(xml_path))
        self._items = items
        self.path_label.setText(f"{xml_path} ({len(items)} partitions)")
        for item in items:
            prot = is_protected(item.label, "qcom")
            img_exists = os.path.isfile(os.path.join(self._fw_dir, item.filename))
            mark = f"  {tr('protected_mark')}" if prot else ("" if img_exists else f"  ({tr('no_image_mark')})")
            text = f"{item.label}  —  {item.filename}  ({size_text(item.size_bytes)}){mark}"
            row = QListWidgetItem(text)
            if not prot and img_exists:
                row.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(Qt.CheckState.Checked)
            else:
                row.setFlags(Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(Qt.CheckState.Unchecked)
            self.part_list.addItem(row)
        self._update_controls()
        return True

    def selected_labels(self) -> list[str]:
        out: list[str] = []
        for idx, item in enumerate(self._items):
            row = self.part_list.item(idx)
            if row and row.checkState() == Qt.CheckState.Checked and not is_protected(item.label, "qcom"):
                out.append(item.label)
        return out

    def _pick_xml(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("qcom_pick_xml"), self._fw_dir, "Qualcomm rawprogram (*.xml);;All Files (*)"
        )
        if path:
            self.load_xml(path)

    def _update_controls(self) -> None:
        busy = self._thread is not None
        qcom = getattr(self.engines, "qcom", None)
        can_write = qcom is not None and getattr(qcom, "writing_enabled", False)
        self.pick_button.setEnabled(not busy)
        self.part_list.setEnabled(not busy)
        self.close_button.setEnabled(not busy)
        self.flash_button.setEnabled(not busy and can_write and bool(self.selected_labels()))
        if not can_write and not busy:
            self.status_label.setText(tr("writing_locked" if qcom is not None else "qcom_no_engine"))

    def _confirm_and_flash(self) -> None:
        labels = self.selected_labels()
        qcom = getattr(self.engines, "qcom", None)
        if not labels or qcom is None or not getattr(qcom, "writing_enabled", False):
            return
        preview = ", ".join(labels[:8]) + (f" (+{len(labels) - 8})" if len(labels) > 8 else "")
        body = f"{tr('flash_confirm_intro')}\n• Qualcomm EDL XML: {os.path.basename(self._xml_path)}\n• {preview}\n• {tr('preflight_verify_note')}"
        if not confirm(self, tr("flash_confirm_title"), body, tr("flash_selected")):
            return
        params = QcomFlashParams(
            xml_path=self._xml_path,
            firmware_dir=self._fw_dir,
            selected_labels=labels,
            lock_manager=getattr(self.engines, "locks", None),
            report_store=getattr(self.engines, "report_store", None),
        )
        self.progress.setValue(0)
        self.status_label.setText(tr("wait_hint"))
        self._worker = QcomFlashWorker(qcom, params)
        self._worker.progress.connect(lambda _n, pct: self.progress.setValue(max(0, min(100, pct))))
        self._worker.line.connect(self.logbus.log)
        self._worker.finished.connect(self._on_finished)
        self._thread = start_in_thread(self._worker, self, self._on_idle)
        self._update_controls()

    @Slot(object)
    def _on_finished(self, result) -> None:
        self.status_label.setText("\n".join(result_lines(result)))
        if result.ok:
            self.progress.setValue(100)

    @Slot()
    def _on_idle(self) -> None:
        self._worker = self._thread = None
        self._update_controls()


class ReadinessCenterPage(QWidget):
    """3-Priority Servicing Center: 1. Drivers Doctor -> 2. Files & Loaders -> 3. Verified Ops."""

    open_page = Signal(str)
    download_mtk_requested = Signal()
    ota_requested = Signal()
    loaders_changed = Signal()

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.drivers_dir = ""
        self.loaders_dir = ""
        self.bundle_dir = ""
        self._settings = None
        self._brand = "Samsung"
        self._platform = "mtk"
        self._last_driver_report: DriverAuditReport | None = None
        self._chip: dict = {}  # live-read chip identifiers for per-chip loader resolution
        self._worker = None
        self._thread = None

        # --- Top 3-Priority Readiness Cards (1. Drivers -> 2. Files -> 3. Ops) ---
        strip = QHBoxLayout()
        strip.setSpacing(6)
        self.stage_cards: dict[str, tuple[QFrame, QLabel, QLabel]] = {}
        for key in ("drivers", "files", "operations"):
            card = QFrame()
            card.setObjectName("ReadinessCard")
            card.setProperty("state", "warn")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(8, 6, 8, 6)
            cl.setSpacing(2)
            t_lbl = QLabel()
            t_lbl.setObjectName("SectionSubTitle")
            d_lbl = QLabel()
            d_lbl.setObjectName("MutedHint")
            d_lbl.setWordWrap(True)
            cl.addWidget(t_lbl)
            cl.addWidget(d_lbl)
            strip.addWidget(card, 1)
            self.stage_cards[key] = (card, t_lbl, d_lbl)

        # --- PRIORITY 1: DRIVERS DOCTOR ---
        drv_box = QGroupBox(tr("readiness_sec_drivers"))
        drv_l = QVBoxLayout(drv_box)
        drv_l.setSpacing(6)
        self.drivers_table = QTableWidget(0, 4)
        self.drivers_table.setHorizontalHeaderLabels([
            tr("drv_col_name"),
            tr("drv_col_vid"),
            tr("drv_col_status"),
            tr("drv_col_detail"),
        ])
        self.drivers_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.drivers_table.verticalHeader().hide()
        self.drivers_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.drivers_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.drivers_table.setMinimumHeight(175)

        self.problem_label = QLabel()
        self.problem_label.setObjectName("Danger")
        self.problem_label.setWordWrap(True)
        self.problem_label.hide()

        drv_btns = QHBoxLayout()
        self.scan_drivers_button = QPushButton(icon("usb"), tr("drv_scan_now"))
        self.scan_drivers_button.setObjectName("Primary")
        self.scan_drivers_button.clicked.connect(self.scan_drivers)
        self.install_inf_button = QPushButton(icon("download"), tr("install_drivers"))
        self.install_inf_button.setObjectName("StartBtn")
        self.install_inf_button.clicked.connect(self._install_inf_drivers)
        self.run_exe_button = QPushButton(icon("gear"), tr("drv_run_installer"))
        self.run_exe_button.clicked.connect(self._run_selected_installer)
        self.devmgmt_button = QPushButton(icon("shield"), tr("drv_open_devmgmt"))
        self.devmgmt_button.clicked.connect(self._open_devmgmt)
        self.open_drv_dir_button = QPushButton(icon("folder"), tr("open_drivers"))
        self.open_drv_dir_button.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.drivers_dir))
        )
        for b in (
            self.scan_drivers_button, self.install_inf_button,
            self.run_exe_button, self.devmgmt_button, self.open_drv_dir_button,
        ):
            drv_btns.addWidget(b)
        drv_l.addWidget(self.drivers_table)
        drv_l.addWidget(self.problem_label)
        drv_l.addLayout(drv_btns)

        # --- PRIORITY 2: FILES & LOADERS VAULT ---
        files_box = QGroupBox(tr("readiness_sec_files"))
        files_l = QVBoxLayout(files_box)
        files_l.setSpacing(6)
        self.files_summary = QLabel()
        self.files_summary.setWordWrap(True)
        self.firmware_result = QLabel()
        self.firmware_result.setObjectName("PreflightCard")
        self.firmware_result.setWordWrap(True)
        self.firmware_result.hide()

        file_btns = QHBoxLayout()
        self.import_brand_button = QPushButton(icon("folder"), tr("import_brand_loaders"))
        self.import_brand_button.setObjectName("Primary")
        self.import_brand_button.clicked.connect(self._import_brand_loaders)
        self.download_mtk_button = QPushButton(icon("download"), tr("download_loaders"))
        self.download_mtk_button.clicked.connect(self.download_mtk_requested.emit)
        self.ota_sync_button = QPushButton(icon("restart"), tr("ota_update_now"))
        self.ota_sync_button.clicked.connect(self.ota_requested.emit)
        self.validate_fw_button = QPushButton(icon("check"), tr("validate_any_firmware"))
        self.validate_fw_button.clicked.connect(self._validate_any_firmware)
        for b in (
            self.import_brand_button, self.download_mtk_button,
            self.ota_sync_button, self.validate_fw_button,
        ):
            file_btns.addWidget(b)
        files_l.addWidget(self.files_summary)
        files_l.addLayout(file_btns)
        files_l.addWidget(self.firmware_result)

        # --- PRIORITY 3: VERIFIED OPERATIONS & QCOM XML FLASH ---
        ops_box = QGroupBox(tr("readiness_sec_ops"))
        ops_l = QVBoxLayout(ops_box)
        ops_l.setSpacing(6)
        self.ops_summary = QLabel()
        self.ops_summary.setWordWrap(True)
        ops_btns = QHBoxLayout()
        self.qcom_xml_flash_button = QPushButton(icon("flash"), tr("qcom_xml_flash_title"))
        self.qcom_xml_flash_button.setObjectName("Danger")
        self.qcom_xml_flash_button.clicked.connect(self.open_qcom_xml_flash)
        self.goto_backup_button = QPushButton(icon("backup"), tr("backup"))
        self.goto_backup_button.clicked.connect(lambda: self.open_page.emit("backup"))
        self.goto_tools_button = QPushButton(icon("chip"), tr("tools"))
        self.goto_tools_button.setObjectName("Primary")
        self.goto_tools_button.clicked.connect(lambda: self.open_page.emit("device_info"))
        for b in (self.goto_tools_button, self.goto_backup_button, self.qcom_xml_flash_button):
            ops_btns.addWidget(b)
        ops_l.addWidget(self.ops_summary)
        ops_l.addLayout(ops_btns)

        inner = QWidget()
        inner_l = QVBoxLayout(inner)
        inner_l.setContentsMargins(0, 0, 4, 0)
        inner_l.setSpacing(8)
        inner_l.addLayout(strip)
        inner_l.addWidget(drv_box)
        inner_l.addWidget(files_box)
        inner_l.addWidget(ops_box)
        inner_l.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.refresh_summary()

    def configure(self, loaders_dir: str, drivers_dir: str, bundle_dir: str = "", settings=None) -> None:
        self.loaders_dir = loaders_dir
        self.drivers_dir = drivers_dir
        self.bundle_dir = bundle_dir
        if settings is not None:
            self._settings = settings
        self.refresh_summary()

    def set_context(self, brand: str, platform: str, settings=None) -> None:
        self._brand = brand
        self._platform = platform
        self._chip = {}  # a new brand/chip selection invalidates any previously read device chip
        if settings is not None:
            self._settings = settings
        self.refresh_summary()

    def set_device_chip(self, info) -> None:
        """Remember the chip read live from a device so readiness can check the exact
        loader for THIS chip (Chimera-style). Safe for any DeviceInfo; never raises."""
        chip: dict = {}
        extra = getattr(info, "extra", None) or {}
        hwcode = extra.get("hwcode")
        if hwcode:
            try:
                chip["chip_hwcode"] = int(str(hwcode), 16)
            except (ValueError, TypeError):
                pass
        if getattr(info, "chipset", None):
            chip["chip_chipset"] = info.chipset
        if getattr(info, "model", None):
            chip["chip_model"] = info.model
        if extra.get("hwid"):
            chip["qcom_hwid"] = str(extra["hwid"])
        if extra.get("pk_hash"):
            chip["qcom_pk_hash"] = str(extra["pk_hash"])
        self._chip = chip
        self.refresh_summary()

    def refresh_summary(self) -> None:
        rep = evaluate_readiness(
            brand=self._brand,
            platform=self._platform,
            loaders_dir=self.loaders_dir,
            driver_report=self._last_driver_report,
            settings=self._settings,
            engines=self.engines,
            **self._chip,
        )
        lang = "ar" if is_rtl() else "en"
        for stage in (rep.drivers_stage, rep.files_stage, rep.ops_stage):
            card, t_lbl, d_lbl = self.stage_cards[stage.key]
            t_lbl.setText(stage.title(lang))
            d_lbl.setText(stage.detail(lang))
            card.setProperty("state", stage.state)
            card.style().unpolish(card)
            card.style().polish(card)

        self.files_summary.setText(
            f"{rep.files_stage.detail(lang)}\n"
            f"DA: {rep.global_da_count + rep.brand_da_count}  |  "
            f"Preloader: {rep.global_preloader_count + rep.brand_preloader_count}  |  "
            f"SPD FDL: {'✔' if rep.spd_fdl_ready else '✖'}  |  "
            f"Firehose: {rep.qcom_firehose_count}"
        )
        hints_txt = ("\n• " + "\n• ".join(rep.action_hints)) if rep.action_hints else ""
        self.ops_summary.setText(f"{rep.ops_stage.detail(lang)}{hints_txt}")

        qcom = getattr(self.engines, "qcom", None)
        self.qcom_xml_flash_button.setEnabled(qcom is not None)

    def scan_drivers(self) -> None:
        if self._thread is not None:
            return
        self.scan_drivers_button.setEnabled(False)
        self._worker = _DriverAuditWorker(self.drivers_dir)
        self._worker.finished.connect(self._on_driver_audit)
        self._thread = start_in_thread(self._worker, self, self._on_worker_idle)

    @Slot(object)
    def _on_driver_audit(self, report: DriverAuditReport) -> None:
        self._last_driver_report = report
        ar = is_rtl()
        self.drivers_table.setRowCount(len(report.checks))
        status_labels = {
            "installed": ("✔ مثبّت", "✔ Installed"),
            "linux_native": ("✔ جاهز (Linux)", "✔ Linux Native"),
            "local_ready": ("📦 متوفر للتثبيت", "📦 Local Ready"),
            "missing": ("✖ ناقص", "✖ Missing"),
            "problem": ("⚠ خطأ تعريف", "⚠ Driver Error"),
        }
        for row, chk in enumerate(report.checks):
            st_pair = status_labels.get(chk.status, (chk.status, chk.status))
            vals = (
                chk.spec.name_ar if ar else chk.spec.name_en,
                chk.spec.vid_hint,
                st_pair[0] if ar else st_pair[1],
                chk.detail,
            )
            for col, val in enumerate(vals):
                self.drivers_table.setItem(row, col, QTableWidgetItem(val))
        if report.problem_devices:
            lines = [f"⚠ {p.name} ({p.status})" for p in report.problem_devices[:4]]
            self.problem_label.setText("\n".join(lines))
            self.problem_label.show()
        else:
            self.problem_label.hide()
        self.logbus.log(
            f"✔ فحص التعريفات: {report.installed_count}/{len(report.checks)} جاهز"
            + (f" | أجهزة بأخطاء: {len(report.problem_devices)}" if report.problem_devices else "")
        )
        self.refresh_summary()

    def _install_inf_drivers(self) -> None:
        if self._thread is not None:
            return
        self.install_inf_button.setEnabled(False)
        self._worker = _DriverInstallWorker(self.drivers_dir)
        self._worker.finished.connect(self._on_driver_install)
        self._thread = start_in_thread(self._worker, self, self._on_worker_idle)

    @Slot(object)
    def _on_driver_install(self, res) -> None:
        parts = []
        if res.installed:
            parts.append(f"✔ {tr('drivers_installed')}: {', '.join(res.installed)}")
        if res.failed:
            parts.append(f"✖ {tr('drivers_failed')}: {'; '.join(res.failed)}")
        self.logbus.log(" | ".join(parts) or tr("drivers_failed"))
        self.scan_drivers()

    def _run_selected_installer(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("drv_run_installer"), self.drivers_dir, "Driver Installers (*.exe *.msi);;All Files (*)"
        )
        if not path:
            return
        _ok, msg = launch_driver_installer(path)
        self.logbus.log(msg)

    def _open_devmgmt(self) -> None:
        _ok, msg = open_device_manager()
        self.logbus.log(msg)

    def _import_brand_loaders(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, f"{tr('import_brand_loaders')} — {self._brand}")
        if not folder:
            return
        base = self.loaders_dir or os.path.join(os.path.expanduser("~"), "Syriatool", "loaders")
        res = import_brand_loaders(folder, base, self._brand)
        self.logbus.log(res.summary("ar" if is_rtl() else "en"))
        self.refresh_summary()
        self.loaders_changed.emit()

    def _validate_any_firmware(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            tr("validate_any_firmware"),
            "",
            "Supported Firmware (*.txt *.pac *.xml *.tar *.tar.md5);;All Files (*)",
        )
        if not paths:
            return
        rep = inspect_any_firmware(paths)
        lines = [rep.summary]
        if rep.excluded_protected:
            lines.append(f"أقسام محمية مستبعدة تلقائيًا: {', '.join(rep.excluded_protected)}")
        for err in rep.errors:
            lines.append(f"✖ {err}")
        for warn in rep.warnings:
            lines.append(f"⚠ {warn}")
        text = "\n".join(lines)
        self.firmware_result.setText(text)
        self.firmware_result.show()
        self.logbus.log(text)

    def open_qcom_xml_flash(self) -> None:
        dlg = QcomXmlFlashDialog(self.engines, self.logbus, self)
        dlg.exec()
        self.refresh_summary()

    @Slot()
    def _on_worker_idle(self) -> None:
        self._worker = self._thread = None
        self.scan_drivers_button.setEnabled(True)
        self.install_inf_button.setEnabled(True)
