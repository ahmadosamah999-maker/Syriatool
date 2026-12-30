"""Models tab: DFT-Pro style model selector, security analyzer, connect guide & custom ops."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.models_db import ModelCatalog, ModelProfile, load_models_db
from sryatool.core.security_inspector import SecurityReport, inspect_security
from sryatool.core.types import DeviceInfo
from sryatool.ui.icons import icon
from sryatool.ui.strings import is_rtl, tr

_OP_META: dict[str, tuple[str, str, bool]] = {
    "read_info": ("op_read_info", "info", False),
    "backup_partitions": ("backup", "chip", False),
    "mtk_flash_scatter": ("mtk_flash", "usb", True),
    "mtk_erase_frp": ("reset_frp_mtk", "link", True),
    "mtk_clear_cache": ("op_wipe_cache", "trash", False),
    "mtk_fix_logo_hang": ("format_data_mtk", "trash", True),
    "mtk_unlock_bootloader": ("op_unlock_bl", "power", True),
    "mtk_lock_bootloader": ("op_lock_bl", "power", True),
    "spd_erase_frp": ("reset_frp_spd", "link", True),
    "spd_clear_cache": ("op_wipe_cache", "trash", False),
    "spd_reset_data": ("format_data_spd", "trash", True),
    "qcom_erase_frp": ("reset_frp_qcom", "link", True),
    "qcom_clear_cache": ("op_wipe_cache", "trash", False),
    "qcom_reset_data": ("format_data_qcom", "trash", True),
    "adb_frp_reset": ("reset_frp_adb", "link", True),
    "fastboot_erase_frp": ("op_fb_frp", "link", True),
    "fastboot_erase_config": ("op_fb_config", "link", True),
    "fastboot_unlock_bootloader": ("op_unlock_bl", "power", True),
}

_BADGE_STYLES = {
    "safe": "background: #e6f4ea; color: #137333; border: 1px solid #81c995; border-radius: 5px; padding: 6px 10px; font-weight: 700;",
    "caution": "background: #fef7e0; color: #b06000; border: 1px solid #fdd663; border-radius: 5px; padding: 6px 10px; font-weight: 700;",
    "restricted": "background: #fce8e6; color: #c5221f; border: 1px solid #f28b82; border-radius: 5px; padding: 6px 10px; font-weight: 700;",
}


class ModelsPage(QWidget):
    """Browse 60+ models by brand/search, view security & connect steps, run tailored ops."""

    model_selected = Signal(object)  # ModelProfile
    run_profile = Signal(str)        # maintenance profile id
    open_page = Signal(str)          # page name (backup, mtk_flash, settings)
    read_device = Signal(str)        # "mtk" | "spd" | "adb"
    ota_requested = Signal()         # trigger cloud OTA update

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self.catalog = ModelCatalog()
        self._current: ModelProfile | None = None
        self._last_info: DeviceInfo | None = None
        self._device_busy = False
        self.op_buttons: dict[str, QPushButton] = {}

        title = QLabel(tr("models"))
        title.setObjectName("PageTitle")

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText(tr("models_search_hint"))
        self.search_box.setClearButtonEnabled(True)
        self.search_box.textChanged.connect(self._refresh_list)

        self.brand_filter = QComboBox()
        self.brand_filter.currentIndexChanged.connect(self._refresh_list)

        self.count_label = QLabel()
        self.ota_button = QPushButton(icon("restart"), tr("ota_short"))
        self.ota_button.setObjectName("Primary")
        self.ota_button.clicked.connect(self.ota_requested.emit)
        top_bar = QHBoxLayout()
        top_bar.addWidget(self.search_box, 2)
        top_bar.addWidget(self.brand_filter, 1)
        top_bar.addWidget(self.count_label)
        top_bar.addWidget(self.ota_button)

        self.model_list = QListWidget()
        self.model_list.setMinimumWidth(220)
        self.model_list.currentItemChanged.connect(self._on_list_changed)

        # Right/detail card inside scroll area
        detail_widget = QWidget()
        detail_layout = QVBoxLayout(detail_widget)
        detail_layout.setContentsMargins(6, 4, 6, 4)
        detail_layout.setSpacing(8)

        self.model_title = QLabel(tr("models_pick_hint"))
        self.model_title.setObjectName("PageTitle")
        self.model_title.setWordWrap(True)

        self.spec_label = QLabel()
        self.spec_label.setWordWrap(True)

        self.security_badge = QLabel()
        self.security_badge.setWordWrap(True)
        self.security_details = QLabel()
        self.security_details.setWordWrap(True)
        sec_box = QGroupBox(tr("security_box"))
        sec_layout = QVBoxLayout(sec_box)
        sec_layout.addWidget(self.security_badge)
        sec_layout.addWidget(self.security_details)

        self.connect_label = QLabel()
        self.connect_label.setWordWrap(True)
        connect_box = QGroupBox(tr("connect_guide_box"))
        connect_layout = QVBoxLayout(connect_box)
        connect_layout.addWidget(self.connect_label)

        self.loader_label = QLabel()
        self.loader_label.setWordWrap(True)
        self.apply_button = QPushButton(icon("gear"), tr("apply_model_config"))
        self.apply_button.setObjectName("Primary")
        self.apply_button.clicked.connect(self._apply_current)
        loader_box = QGroupBox(tr("loader_box"))
        loader_layout = QVBoxLayout(loader_box)
        loader_layout.addWidget(self.loader_label)
        loader_layout.addWidget(self.apply_button)

        ops_box = QGroupBox(tr("model_ops_box"))
        self.ops_layout = QGridLayout(ops_box)
        self.ops_layout.setSpacing(6)

        detail_layout.addWidget(self.model_title)
        detail_layout.addWidget(self.spec_label)
        detail_layout.addWidget(sec_box)
        detail_layout.addWidget(connect_box)
        detail_layout.addWidget(loader_box)
        detail_layout.addWidget(ops_box)
        detail_layout.addStretch()

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(detail_widget)

        split = QHBoxLayout()
        split.setSpacing(8)
        split.addWidget(self.model_list, 4)
        split.addWidget(scroll, 6)

        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(top_bar)
        layout.addLayout(split, 1)

        try:
            self.load()
        except (OSError, ValueError):
            pass

    def load(self, path: str | None = None, bundle_dir: str | None = None) -> None:
        """Load models database from ``path`` (or default config/models_db.json)."""
        self.catalog = load_models_db(path=path, bundle_dir=bundle_dir)
        self.brand_filter.blockSignals(True)
        self.brand_filter.clear()
        self.brand_filter.addItem(tr("filter_all"), "all")
        for brand in self.catalog.brands():
            self.brand_filter.addItem(brand, brand)
        self.brand_filter.blockSignals(False)
        self._refresh_list()

    def filter_brand(self, brand: str | None) -> None:
        """Select ``brand`` in the brand dropdown (called when user clicks top Brand tab)."""
        target = brand or "all"
        idx = self.brand_filter.findData(target)
        if idx < 0:
            for i in range(self.brand_filter.count()):
                if str(self.brand_filter.itemData(i)).casefold() == target.casefold():
                    idx = i
                    break
        if idx >= 0 and idx != self.brand_filter.currentIndex():
            self.brand_filter.setCurrentIndex(idx)

    def set_device_busy(self, busy: bool) -> None:
        self._device_busy = busy
        self._update_op_states()

    def current_model(self) -> ModelProfile | None:
        return self._current

    def select_model(self, model_id: str) -> bool:
        """Select a model by ID across the catalog (clearing search/brand filter if needed)."""
        profile = self.catalog.get(model_id)
        if profile is None:
            return False
        if self._find_list_row(model_id) < 0:
            self.search_box.blockSignals(True)
            self.search_box.clear()
            self.search_box.blockSignals(False)
            self.brand_filter.blockSignals(True)
            self.brand_filter.setCurrentIndex(0)
            self.brand_filter.blockSignals(False)
            self._refresh_list()
        row = self._find_list_row(model_id)
        if row >= 0:
            self.model_list.setCurrentRow(row)
            return True
        return False

    def update_live_security(self, info: DeviceInfo) -> SecurityReport:
        """Strictly match connected device info (never conflating models by SoC alone)."""
        self._last_info = info
        res = self.catalog.strict_match_device(info)
        matches = list(res.matches)
        matched = matches[0] if len(matches) == 1 else (
            self._current if self._current in matches else (matches[0] if matches else None)
        )
        if len(matches) == 1 and res.confidence in ("exact_model", "partial_model"):
            self.select_model(matches[0].id)
        report = inspect_security(info=info, model=matched or self._current)
        if self._current is not None:
            self._render_security(report)
            if res.confidence == "soc_candidates_only" and res.requires_confirmation:
                prev = self.security_details.text()
                warn = f"⚠ {tr('soc_only_match_warn')}"
                self.security_details.setText(f"{warn}\n{prev}" if prev else warn)
        return report

    def _find_list_row(self, model_id: str) -> int:
        for i in range(self.model_list.count()):
            item = self.model_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == model_id:
                return i
        return -1

    def _refresh_list(self) -> None:
        brand = self.brand_filter.currentData()
        query = self.search_box.text()
        matches = self.catalog.search(query=query, brand=brand)
        self.model_list.blockSignals(True)
        self.model_list.clear()
        for m in matches:
            plat_tag = "MTK" if m.platform == "mtk" else ("QCOM" if m.platform == "qcom" else "SPD")
            item = QListWidgetItem(f"{m.name}\n{m.model}  •  {plat_tag} {m.soc}")
            item.setData(Qt.ItemDataRole.UserRole, m.id)
            self.model_list.addItem(item)
        self.model_list.blockSignals(False)
        self.count_label.setText(f"{len(matches)} / {len(self.catalog)}")
        if matches:
            self.model_list.setCurrentRow(0)
            self._show_model(matches[0])
        else:
            self._current = None
            self.model_title.setText(tr("models_no_match"))
            self.spec_label.setText("")
            self.security_badge.setText("")
            self.security_badge.setStyleSheet("")
            self.security_details.setText("")
            self.connect_label.setText("")
            self.loader_label.setText("")
            self.apply_button.setEnabled(False)
            self._rebuild_ops(())

    def _on_list_changed(self, current: QListWidgetItem | None, _prev) -> None:
        if current is None:
            return
        mid = current.data(Qt.ItemDataRole.UserRole)
        profile = self.catalog.get(mid)
        if profile is not None:
            self._show_model(profile)

    def _show_model(self, profile: ModelProfile) -> None:
        self._current = profile
        lang = "ar" if is_rtl() else "en"
        self.model_title.setText(profile.display_title())
        plat_name = (
            "MediaTek (MTK)" if profile.platform == "mtk"
            else "Qualcomm EDL 9008" if profile.platform == "qcom"
            else "Unisoc / SPD"
        )
        hw = f" ({profile.hw_code})" if profile.hw_code else ""
        board = f"  |  Board: {profile.board_id}" if profile.board_id else ""
        eng = f"  |  {profile.engine}" if profile.engine else ""
        self.spec_label.setText(
            f"{tr('brand')}: {profile.brand}  |  {plat_name}  |  {profile.soc}{hw}  |  {profile.storage}{board}{eng}\n"
            f"{profile.test_status_label(lang)}"
        )
        self.connect_label.setText(profile.connect_hint(lang))

        if profile.platform == "mtk":
            da_mode = profile.loader.get("da_mode", "v5").upper()
            pre = profile.loader.get("preloader_hint") or "—"
            sec_mode = (
                "BROM Mode" if profile.security.brom_status == "open"
                else "Preloader / DA V6"
            )
            self.loader_label.setText(f"Mode: {sec_mode}  |  DA: {da_mode}  |  Preloader: {pre}")
        elif profile.platform == "qcom":
            fh = profile.loader.get("firehose_hint") or "Auto (HWID / PK_HASH)"
            mem = profile.loader.get("memory", "auto").upper()
            self.loader_label.setText(f"Firehose: {fh}  |  Memory: {mem}")
        else:
            a1 = profile.loader.get("fdl1_addr", "0x5000")
            a2 = profile.loader.get("fdl2_addr", "0x9efffe00")
            self.loader_label.setText(f"FDL1: {a1}  |  FDL2: {a2}")

        self.apply_button.setEnabled(True)
        report = inspect_security(info=self._last_info, model=profile)
        self._render_security(report)
        self._rebuild_ops(profile.operations)

    def _render_security(self, report: SecurityReport) -> None:
        lang = "ar" if is_rtl() else "en"
        self.security_badge.setText(report.summary(lang))
        self.security_badge.setStyleSheet(_BADGE_STYLES.get(report.level, _BADGE_STYLES["caution"]))
        lines = [*report.details(lang), *report.recommendations(lang)]
        if self._current and self._current.security.notes(lang):
            note = self._current.security.notes(lang)
            if note not in lines:
                lines.append(note)
        self.security_details.setText("\n".join(lines))

    def _rebuild_ops(self, operations: tuple[str, ...]) -> None:
        while self.ops_layout.count():
            item = self.ops_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.op_buttons.clear()
        for idx, op_id in enumerate(operations):
            key, pic, danger = _OP_META.get(op_id, ("run_now", "chip", False))
            btn = QPushButton(icon(pic), tr(key))
            btn.setObjectName("Danger" if danger else "Primary")
            btn.clicked.connect(lambda _checked=False, op=op_id: self._trigger_op(op))
            self.ops_layout.addWidget(btn, idx // 2, idx % 2)
            self.op_buttons[op_id] = btn
        self._update_op_states()

    def _update_op_states(self) -> None:
        if self._current is None:
            return
        idle = not self._device_busy
        mtk = getattr(self.engines, "mtk", None)
        spd = getattr(self.engines, "spd", None)
        qcom = getattr(self.engines, "qcom", None)
        mtk_write = mtk is not None and getattr(mtk, "writing_enabled", False)
        spd_write = spd is not None and getattr(spd, "writing_enabled", False)
        qcom_write = qcom is not None and getattr(qcom, "writing_enabled", False)
        plat_engine = mtk if self._current.platform == "mtk" else (qcom if self._current.platform == "qcom" else spd)
        for op_id, btn in self.op_buttons.items():
            if not idle:
                btn.setEnabled(False)
            elif op_id in ("read_info", "backup_partitions"):
                btn.setEnabled(plat_engine is not None)
            elif op_id.startswith("mtk_"):
                btn.setEnabled(mtk_write)
            elif op_id.startswith("spd_"):
                btn.setEnabled(spd_write)
            elif op_id.startswith("qcom_"):
                btn.setEnabled(qcom_write)
            elif op_id.startswith("adb_"):
                btn.setEnabled(getattr(self.engines, "adb", None) is not None)
            elif op_id.startswith("fastboot_"):
                btn.setEnabled(getattr(self.engines, "fastboot", None) is not None)
            else:
                btn.setEnabled(True)

    def _apply_current(self) -> None:
        if self._current is None:
            return
        self.model_selected.emit(self._current)
        self.logbus.log(f"{tr('model_applied')}: {self._current.display_title()}")

    def _trigger_op(self, op_id: str) -> None:
        if self._current is None or self._device_busy:
            return
        # Ensure the selected model's platform & loader settings are active first!
        self.model_selected.emit(self._current)
        if op_id == "read_info":
            self.read_device.emit(self._current.platform)
        elif op_id == "backup_partitions":
            self.open_page.emit("backup")
        elif op_id == "mtk_flash_scatter":
            self.open_page.emit("mtk_flash")
        else:
            self.run_profile.emit(op_id)
