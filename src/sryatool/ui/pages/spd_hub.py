"""Universal SPD / Unisoc Hub tab: dedicated, self-contained workspace for ALL SPD devices.

Covers every Unisoc/Spreadtrum model (Itel, Infinix, Tecno, Realme, Samsung, Xiaomi,
Motorola, Nokia, etc.) with:
- Universal chip preset selector (T603, T606/T612/T616, SC9863A, T615/T620, T820, SC9832E, SC7731E)
- Auto-detection of local FDL1/FDL2 binaries + direct one-click .pac FDL extraction
- Isolated single-session SPD operations: Read Info, Reset FRP, Wipe Cache, Factory Reset,
  and One-Click NV Identity Backup (l_fixnv1/2, prodnv)
"""

from __future__ import annotations

import os

from PySide6.QtCore import Signal, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.brand_loaders import find_brand_spd_fdls
from sryatool.core.pac_extractor import (
    chip_folder_slug,
    extract_fdl_from_pac,
    load_spd_profiles,
)
from sryatool.core.types import DeviceMode
from sryatool.firmware.validator import validate_spd_pac
from sryatool.ui.icons import icon
from sryatool.ui.present import info_lines
from sryatool.ui.strings import is_rtl, tr
from sryatool.ui.workers import InfoWorker, start_in_thread


class SpdHubPage(QWidget):
    """Dedicated Universal SPD / Unisoc servicing page for all brands."""

    busy_changed = Signal(bool)
    notice = Signal(str)
    info_read = Signal(object)
    run_profile = Signal(str)  # "spd_erase_frp" | "spd_clear_cache" | "spd_reset_data"
    open_backup_spd = Signal()
    open_settings = Signal()
    fdl_configured = Signal(str, str, str, str)  # fdl1_path, fdl1_addr, fdl2_path, fdl2_addr

    def __init__(self, engines, logbus, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._worker = None
        self._thread = None
        self._device_busy = False
        self.waiting = False
        self._brand = ""
        self.loaders_dir = ""
        self.bundle_dir = ""
        self._presets: list[dict] = []

        title = QLabel(tr("spd_hub_title"))
        title.setObjectName("PageTitle")
        subtitle = QLabel(tr("spd_hub_subtitle"))
        subtitle.setWordWrap(True)

        # --- Card 1: Universal Chip Preset & FDL1/FDL2 Loader Setup ---
        loader_box = QGroupBox(tr("spd_hub_loader_box"))
        loader_layout = QVBoxLayout(loader_box)
        loader_layout.setSpacing(8)

        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(tr("spd_preset")))
        self.preset_combo = QComboBox()
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        preset_row.addWidget(self.preset_combo, 1)
        loader_layout.addLayout(preset_row)

        self.addr_label = QLabel("FDL1: 0x5000  |  FDL2: 0x9efffe00")
        self.fdl_status = QLabel(tr("spd_hub_fdl_missing"))
        self.fdl_status.setWordWrap(True)
        loader_layout.addWidget(self.addr_label)
        loader_layout.addWidget(self.fdl_status)

        btn_row = QHBoxLayout()
        self.extract_pac_button = QPushButton(icon("usb"), tr("extract_pac_fdl"))
        self.extract_pac_button.setObjectName("Primary")
        self.extract_pac_button.clicked.connect(self._extract_from_pac)
        self.validate_pac_button = QPushButton(icon("info"), tr("spd_validate_pac"))
        self.validate_pac_button.clicked.connect(self._validate_pac)
        self.settings_button = QPushButton(icon("gear"), tr("spd_hub_open_settings"))
        self.settings_button.clicked.connect(self.open_settings.emit)
        btn_row.addWidget(self.extract_pac_button)
        btn_row.addWidget(self.validate_pac_button)
        btn_row.addWidget(self.settings_button)
        btn_row.addStretch()
        loader_layout.addLayout(btn_row)

        # --- Card 2: Dedicated Single-Session SPD Operations ---
        ops_box = QGroupBox(tr("spd_hub_ops_box"))
        ops_grid = QGridLayout(ops_box)
        ops_grid.setSpacing(8)

        self.read_info_button = _spd_btn("wait_spd", "info", self._toggle_read_info)
        self.frp_button = _spd_btn(
            "reset_frp_spd", "link", lambda: self.run_profile.emit("spd_erase_frp"), danger=True)
        self.cache_button = _spd_btn(
            "spd_hub_wipe_cache", "trash", lambda: self.run_profile.emit("spd_clear_cache"))
        self.format_button = _spd_btn(
            "format_data_spd", "trash", lambda: self.run_profile.emit("spd_reset_data"), danger=True)
        self.nv_backup_button = _spd_btn(
            "spd_hub_nv_backup", "chip", self.open_backup_spd.emit)

        for idx, btn in enumerate((
            self.read_info_button, self.frp_button,
            self.cache_button, self.format_button,
            self.nv_backup_button,
        )):
            ops_grid.addWidget(btn, idx // 2, idx % 2)

        # --- Card 3: Connection Guide & Engine Readiness ---
        guide_box = QGroupBox(tr("spd_hub_guide_box"))
        guide_layout = QVBoxLayout(guide_box)
        self.engine_status = QLabel()
        self.engine_status.setWordWrap(True)
        self.connect_guide = QLabel(tr("section_spd_hint"))
        self.connect_guide.setWordWrap(True)
        guide_layout.addWidget(self.engine_status)
        guide_layout.addWidget(self.connect_guide)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(loader_box)
        layout.addWidget(ops_box)
        layout.addWidget(guide_box)
        layout.addStretch()

        self.load_presets()
        self._update_buttons()

    @property
    def busy(self) -> bool:
        return self._thread is not None

    def set_brand(self, brand: str) -> None:
        self._brand = brand
        self._refresh_fdl_status()

    def set_device_busy(self, busy: bool) -> None:
        self._device_busy = busy
        self._update_buttons()

    def on_event(self, _event) -> None:
        pass

    def load_presets(self, loaders_dir: str = "", bundle_dir: str = "") -> None:
        if loaders_dir:
            self.loaders_dir = loaders_dir
        if bundle_dir:
            self.bundle_dir = bundle_dir
        self._presets = load_spd_profiles(self.loaders_dir or None, self.bundle_dir or None)
        self.preset_combo.blockSignals(True)
        self.preset_combo.clear()
        for preset in self._presets:
            models = ", ".join(preset.get("models", [])[:3])
            label = f"{preset['chip']}  —  {models}" if models else preset["chip"]
            self.preset_combo.addItem(label, preset)
        self.preset_combo.blockSignals(False)
        if self._presets:
            self._on_preset_changed(0, emit_signal=False)
        self._update_buttons()

    def select_chip(self, soc: str) -> bool:
        wanted = (soc or "").strip().lower()
        if not wanted:
            return False
        for idx in range(self.preset_combo.count()):
            data = self.preset_combo.itemData(idx)
            if isinstance(data, dict) and wanted in data.get("chip", "").lower():
                self.preset_combo.setCurrentIndex(idx)
                return True
        return False

    def _current_preset(self) -> dict | None:
        data = self.preset_combo.currentData()
        return data if isinstance(data, dict) else None

    def _on_preset_changed(self, _index: int, emit_signal: bool = True) -> None:
        preset = self._current_preset()
        if not preset:
            return
        a1 = preset.get("fdl1_addr", "0x5000")
        a2 = preset.get("fdl2_addr", "0x9efffe00")
        self.addr_label.setText(f"FDL1: {a1}  |  FDL2: {a2}")
        f1, f2 = find_brand_spd_fdls(self.loaders_dir, self._brand, preset["chip"])
        self._refresh_fdl_status(f1, f2)
        if emit_signal:
            self.fdl_configured.emit(f1, a1, f2, a2)

    def _refresh_fdl_status(self, f1: str = "", f2: str = "") -> None:
        preset = self._current_preset()
        if not f1 and not f2 and preset:
            f1, f2 = find_brand_spd_fdls(self.loaders_dir, self._brand, preset["chip"])
        if f1 and f2:
            self.fdl_status.setText(
                f"✔ {tr('spd_hub_fdl_ready')}: {os.path.basename(f1)} + {os.path.basename(f2)}"
            )
        else:
            self.fdl_status.setText(f"⚠ {tr('spd_hub_fdl_missing')}")

    def _validate_pac(self) -> None:
        pac_path, _ = QFileDialog.getOpenFileName(
            self, tr("spd_validate_pac"), "", "Unisoc Firmware (*.pac);;All Files (*)"
        )
        if not pac_path:
            return
        rep = validate_spd_pac(pac_path)
        lines = [f"━━━ {tr('spd_validate_pac')} ━━━", rep.summary]
        if rep.excluded_protected:
            lines.append(f"أقسام محمية مستبعدة: {', '.join(rep.excluded_protected)}")
        for err in rep.errors:
            lines.append(f"✖ {err}")
        for line in lines:
            self.logbus.log(line)
        self.fdl_status.setText(rep.summary)
        self.notice.emit("\n".join(lines))

    def _extract_from_pac(self) -> None:
        pac_path, _ = QFileDialog.getOpenFileName(
            self, tr("extract_pac_fdl"), "", "Unisoc Firmware (*.pac);;All Files (*)"
        )
        if not pac_path:
            return
        preset = self._current_preset()
        chip = preset["chip"] if preset else "custom"
        a1 = preset.get("fdl1_addr", "0x5000") if preset else "0x5000"
        a2 = preset.get("fdl2_addr", "0x9efffe00") if preset else "0x9efffe00"
        base = self.loaders_dir or os.path.join(os.path.expanduser("~"), "Syriatool", "loaders")
        out_dir = os.path.join(base, "spd", chip_folder_slug(chip))
        try:
            extracted = extract_fdl_from_pac(pac_path, out_dir)
        except Exception as exc:
            msg = f"✖ {tr('extract_pac_failed')}: {exc}"
            self.fdl_status.setText(msg)
            self.logbus.log(msg)
            return
        f1 = extracted.get("fdl1", "")
        f2 = extracted.get("fdl2", "")
        if f1 and f2:
            self._refresh_fdl_status(f1, f2)
            self.fdl_configured.emit(f1, a1, f2, a2)
            msg = f"✔ {tr('extract_pac_ok')}: {out_dir}"
            self.logbus.log(msg)
            self.notice.emit(msg)
        else:
            msg = f"✖ {tr('extract_pac_missing')}"
            self.fdl_status.setText(msg)
            self.logbus.log(msg)

    def _toggle_read_info(self) -> None:
        spd = getattr(self.engines, "spd", None)
        if self.waiting:
            self.cancel_wait()
        elif spd is not None and not self.busy and not self._device_busy:
            self.waiting = True
            self._worker = InfoWorker(spd, DeviceMode.SPD_DOWNLOAD)
            self._worker.finished.connect(self._on_info)
            self._thread = start_in_thread(self._worker, self, self._done)
            self._update_buttons()
            self.busy_changed.emit(True)
            self.notice.emit(tr("wait_hint"))

    def cancel_wait(self) -> None:
        self.read_info_button.setEnabled(False)
        spd = getattr(self.engines, "spd", None)
        if spd is not None:
            spd.cancel_read()

    @Slot(object)
    def _on_info(self, info) -> None:
        lines = info_lines(info)
        self.logbus.log(" | ".join(lines))
        if not info.extra.get("status"):
            self.logbus.log(tr("read_done"))
            self.info_read.emit(info)

    @Slot()
    def _done(self) -> None:
        self._worker = self._thread = None
        self.waiting = False
        self._update_buttons()
        self.busy_changed.emit(False)

    def _update_buttons(self) -> None:
        idle = not self.busy and not self._device_busy
        spd = getattr(self.engines, "spd", None)
        has_spd = spd is not None
        can_write = idle and has_spd and getattr(spd, "writing_enabled", False)

        self.read_info_button.setEnabled(self.waiting or (idle and has_spd))
        self.read_info_button.setText(tr("cancel" if self.waiting else "wait_spd"))
        self.frp_button.setEnabled(can_write)
        self.cache_button.setEnabled(can_write)
        self.format_button.setEnabled(can_write)
        self.nv_backup_button.setEnabled(idle and has_spd)
        self.extract_pac_button.setEnabled(idle)
        self.validate_pac_button.setEnabled(idle)

        if not has_spd:
            self.engine_status.setText(f"⚠ {tr('spd_no_engine')}")
        elif not getattr(spd, "writing_enabled", False):
            self.engine_status.setText(f"🔒 {tr('writing_locked')}")
        else:
            self.engine_status.setText(f"✔ {tr('spd_hub_engine_ready')}")


def _spd_btn(key: str, picture: str, action, danger: bool = False) -> QPushButton:
    button = QPushButton(icon(picture), tr(key))
    button.setObjectName("Danger" if danger else "Primary")
    button.clicked.connect(lambda _checked=False: action())
    return button
