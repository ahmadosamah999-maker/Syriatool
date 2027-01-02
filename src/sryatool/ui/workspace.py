"""Workspace window: clean Chimera-style waiting screen + 3-column tiled workbench.

Flow: when no phone is connected, the screen stays completely clean and uncluttered
("Waiting for phone"). The moment any phone connects (MTP/WPD, ADB, Fastboot,
MTK BROM/Preloader, Qualcomm EDL 9008, Unisoc SPD, or Samsung Download), the
window switches automatically to the Chimera-style workbench:
  * Left:   Phone Identity & full Hardware/Security specification card (incl. Samsung BIT)
  * Centre: Module category tabs + 2-column grid of color-coded procedure tiles
  * Right:  Selected procedure card, live progress bar, confirmation gate & Start button
  * Bottom: Live dark operation console with status indicator and Copy/Clear controls
"""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import sryatool
from sryatool.core.licensing import device_fingerprint, device_fingerprint_for
from sryatool.core.security_inspector import parse_samsung_bit
from sryatool.core.types import DeviceMode
from sryatool.detect.usb_ids import vendor_name
from sryatool.ui import workspace_catalog as cat
from sryatool.ui.console import Console
from sryatool.ui.present import (
    MTK_MODES,
    AutoConnect,
    DevicePresence,
    format_soc_display,
    info_lines,
)

AUTO_CHECK_MS = 1000
_AUTO_MODES = (*MTK_MODES, DeviceMode.ADB, DeviceMode.FASTBOOT)

_MODE_TO_PLATFORM = {
    DeviceMode.ADB: cat.ADB,
    DeviceMode.FASTBOOT: cat.FASTBOOT,
    DeviceMode.MTK_BROM: cat.MTK,
    DeviceMode.MTK_PRELOADER: cat.MTK,
    DeviceMode.SPD_DOWNLOAD: cat.SPD,
    DeviceMode.QUALCOMM_EDL: cat.QCOM,
    DeviceMode.SAMSUNG_DOWNLOAD: cat.SAMSUNG,
    DeviceMode.MTP: cat.MTP,
}
_MODE_KNOWS_MODEL = {cat.ADB, cat.FASTBOOT, cat.SAMSUNG, cat.MTP}

THEMES = {
    "Black": {
        "bg": "#0B0F17", "panel": "#121824", "card": "#1A2233", "card_hover": "#222D42",
        "sel": "#24324D", "text": "#F1F5F9", "muted": "#94A3B8", "line": "#253147",
        "accent": "#F59E0B", "on": "#0B0F17", "good": "#10B981", "warn": "#F59E0B",
        "red": "#EF4444", "redbtn": "#DC2626", "con": "#070A10", "swatch": "#0F172A",
        "pill_bg": "#1E293B", "badge_ok_bg": "#064E3B", "badge_warn_bg": "#451A03",
        "badge_red_bg": "#450A0A",
    },
    "Blue": {
        "bg": "#081736", "panel": "#0E224A", "card": "#153066", "card_hover": "#1D3E80",
        "sel": "#234C9C", "text": "#F8FAFC", "muted": "#B6CBEF", "line": "#244482",
        "accent": "#38BDF8", "on": "#04122B", "good": "#34D399", "warn": "#FBBF24",
        "red": "#F87171", "redbtn": "#E11D48", "con": "#050F26", "swatch": "#1D4ED8",
        "pill_bg": "#17356E", "badge_ok_bg": "#064E3B", "badge_warn_bg": "#451A03",
        "badge_red_bg": "#4C0519",
    },
    "Light": {
        "bg": "#F1F5F9", "panel": "#FFFFFF", "card": "#F8FAFC", "card_hover": "#EFF6FF",
        "sel": "#DBEAFE", "text": "#0F172A", "muted": "#475569", "line": "#CBD5E1",
        "accent": "#2563EB", "on": "#FFFFFF", "good": "#059669", "warn": "#D97706",
        "red": "#DC2626", "redbtn": "#DC2626", "con": "#0F172A", "swatch": "#FFFFFF",
        "pill_bg": "#E2E8F0", "badge_ok_bg": "#D1FAE5", "badge_warn_bg": "#FEF3C7",
        "badge_red_bg": "#FEE2E2",
    },
}

_LEVEL_COLOR = {cat.SAFE: "good", cat.CAUTION: "warn", cat.CONFIRM: "red"}
_CAT_GLYPH = {
    cat.INFO: "ℹ",
    cat.FLASH: "⚡",
    cat.BACKUP: "💾",
    cat.REBOOT: "↻",
    cat.SECURITY: "🛡",
}


def _clear(layout) -> None:
    """Remove and delete every widget or nested layout item."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


class WorkspaceWindow(QMainWindow):
    """Self-contained Chimera-style workspace shell. All dependencies are passed in."""

    run_operation = Signal(str)
    adb_scan = Signal()
    com_scan = Signal()
    mtp_scan = Signal()
    install_drivers = Signal()
    read_requested = Signal(object)
    wait_mtk = Signal()
    stop_requested = Signal()
    settings_requested = Signal()
    smart_driver_requested = Signal(object)
    update_requested = Signal()
    auto_read_changed = Signal(bool)
    busy_changed = Signal(bool)
    closed = Signal()

    def __init__(self, engines=None, logbus=None, run=None, runner=None, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._run = run
        self._runner = runner
        self._dynamic: dict = {}
        self._theme = "Black"
        self._platform: str | None = None
        self._mode = None
        self._info = None
        self._device_fp = ""
        self._model_known = False
        self._category = cat.INFO
        self._op_key: str | None = None
        self._op_busy = False
        self._stoppable = False
        self._closing = False
        self.presence = DevicePresence()
        self._auto = AutoConnect()
        self._auto.enabled = True
        self._follow_later = False
        self._same_phone_until = 0.0
        self._last_problem = None
        self._auto_reading = False
        self._missing_driver_ids: list[str] = []

        self.setWindowTitle(f"Syriatool Pro v{sryatool.__version__}")
        self.resize(1360, 880)
        self.setMinimumSize(1040, 680)

        self.console = Console()
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_header())

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_connect())
        self._pages.addWidget(self._build_work())
        column.addWidget(self._build_driver_banner())
        column.addWidget(self._pages, 1)

        console_wrap = QFrame()
        console_wrap.setObjectName("WsConsoleWrap")
        console_wrap.setFixedHeight(216)
        cwl = QVBoxLayout(console_wrap)
        cwl.setContentsMargins(0, 0, 0, 0)
        cwl.setSpacing(0)
        cwl.addWidget(self._build_console_bar())
        cwl.addWidget(self.console, 1)
        column.addWidget(console_wrap)
        self.setCentralWidget(central)

        self._apply_theme()
        self._show_connect()
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self._consider(changed=False))
        self._timer.start(AUTO_CHECK_MS)

    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("WsHeader")
        header.setFixedHeight(54)

        emblem = QLabel("⚡")
        emblem.setObjectName("WsEmblem")
        emblem.setAlignment(Qt.AlignmentFlag.AlignCenter)
        emblem.setFixedSize(30, 30)

        logo = QLabel("SYRIATOOL")
        logo.setObjectName("WsLogo")

        version_pill = QLabel(f"PRO v{sryatool.__version__}")
        version_pill.setObjectName("WsVersionPill")

        licence = QLabel("Trial · وضع تجريبي")
        licence.setObjectName("WsPill")

        self._adb_button = QPushButton("ADB")
        self._adb_button.setObjectName("WsGhost")
        self._adb_button.setToolTip("Scan / trigger ADB RSA authorization")
        self._adb_button.clicked.connect(self.adb_scan.emit)

        self._com_button = QPushButton("COM")
        self._com_button.setObjectName("WsGhost")
        self._com_button.setToolTip("Scan active serial COM ports (MTK/SPD/QCOM/Samsung)")
        self._com_button.clicked.connect(self.com_scan.emit)

        self._mtp_button = QPushButton("MTP")
        self._mtp_button.setObjectName("WsGhost")
        self._mtp_button.setToolTip(
            "Read a running phone in File transfer / MTP mode (USB debugging off).")
        self._mtp_button.clicked.connect(self.mtp_scan.emit)

        self._update_button = QPushButton("تحديث · Update")
        self._update_button.setObjectName("WsUpdateBtn")
        self._update_button.setToolTip(
            "Check & download the newest Syriatool release at max speed (8 connections + resume).")
        self._update_button.clicked.connect(self.update_requested.emit)

        self._settings_button = QPushButton("Settings")
        self._settings_button.setObjectName("WsGhost")
        self._settings_button.clicked.connect(self.settings_requested.emit)

        self._stop_button = QPushButton("■ Stop")
        self._stop_button.setObjectName("WsStopBtn")
        self._stop_button.clicked.connect(self.stop_requested.emit)
        self._stop_button.hide()

        self._theme_buttons: dict[str, QPushButton] = {}
        theme_group = QButtonGroup(self)
        theme_group.setExclusive(True)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(4)
        for name in THEMES:
            dot = QPushButton()
            dot.setObjectName("WsSwatch")
            dot.setCheckable(True)
            dot.setFixedSize(QSize(22, 22))
            dot.setChecked(name == self._theme)
            dot.setToolTip(f"Theme: {name}")
            swatch = THEMES[name]["swatch"]
            dot.setStyleSheet(
                f"#WsSwatch {{ background: {swatch}; border-radius: 11px;"
                f" border: 2px solid rgba(148,163,184,0.45); }}"
                f"#WsSwatch:checked {{ border: 3px solid #F59E0B; }}"
            )
            dot.clicked.connect(lambda _checked=False, n=name: self._set_theme(n))
            theme_group.addButton(dot)
            theme_row.addWidget(dot)
            self._theme_buttons[name] = dot

        row = QHBoxLayout(header)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(8)
        row.addWidget(emblem)
        row.addWidget(logo)
        row.addWidget(version_pill)
        row.addWidget(licence)
        row.addStretch(1)
        row.addWidget(self._stop_button)
        row.addWidget(self._adb_button)
        row.addWidget(self._com_button)
        row.addWidget(self._mtp_button)
        row.addLayout(theme_row)
        row.addWidget(self._update_button)
        row.addWidget(self._settings_button)
        return header

    def _build_console_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("WsConsoleBar")
        bar.setFixedHeight(30)
        row = QHBoxLayout(bar)
        row.setContentsMargins(14, 0, 14, 0)
        row.setSpacing(8)
        self._console_status = QLabel("● READY · جاهز")
        self._console_status.setObjectName("WsConsoleStatus")
        title = QLabel("Live Log · السجل المباشر")
        title.setObjectName("WsConsoleTitle")
        copy_btn = QPushButton("Copy")
        copy_btn.setObjectName("WsMiniBtn")
        copy_btn.clicked.connect(self._copy_console)
        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("WsMiniBtn")
        clear_btn.clicked.connect(self._clear_console)
        row.addWidget(self._console_status)
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(copy_btn)
        row.addWidget(clear_btn)
        return bar

    def _copy_console(self) -> None:
        clip = QApplication.clipboard()
        if clip is not None:
            clip.setText(self.console.view.toPlainText())

    def _clear_console(self) -> None:
        self.console.view.clear()

    def _build_connect(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 24, 24, 16)
        outer.setSpacing(12)
        outer.addStretch(1)

        radar_ring = QLabel("◎")
        radar_ring.setObjectName("WsRadarRing")
        radar_ring.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Waiting for phone… · بانتظار توصيل الهاتف")
        title.setObjectName("WsH1")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("MTP · ADB · MediaTek · Samsung · Qualcomm · SPD")
        subtitle.setObjectName("WsMuted")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._found_label = QLabel()
        self._found_label.setObjectName("WsFoundBanner")
        self._found_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._found_label.setWordWrap(True)
        self._found_label.setMaximumWidth(640)
        self._found_label.hide()

        outer.addWidget(radar_ring)
        outer.addWidget(title)
        outer.addWidget(subtitle)
        found_row = QHBoxLayout()
        found_row.addStretch(1)
        found_row.addWidget(self._found_label)
        found_row.addStretch(1)
        outer.addLayout(found_row)
        outer.addStretch(1)

        strip = QFrame()
        strip.setObjectName("WsConnectStrip")
        srow = QHBoxLayout(strip)
        srow.setContentsMargins(14, 8, 14, 8)
        srow.setSpacing(10)

        self._auto_box = QCheckBox("Auto-detect & read · قراءة تلقائية")
        self._auto_box.setObjectName("WsMutedCheck")
        self._auto_box.setChecked(True)
        self._auto_box.toggled.connect(self._toggle_auto)

        self._wait_button = QPushButton("⚡ Wait MTK (Off)")
        self._wait_button.setObjectName("WsGhost")
        self._wait_button.clicked.connect(self.wait_mtk.emit)

        self._install_drivers_button = QPushButton("Drivers · التعريفات")
        self._install_drivers_button.setObjectName("WsGhost")
        self._install_drivers_button.clicked.connect(self.install_drivers.emit)

        srow.addWidget(self._auto_box)
        srow.addStretch(1)
        srow.addWidget(self._wait_button)
        srow.addWidget(self._install_drivers_button)
        outer.addWidget(strip)
        return page

    def _build_work(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)

        top = QWidget()
        top_row = QHBoxLayout(top)
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(0)
        top_row.addWidget(self._build_device_panel())
        top_row.addWidget(self._build_center(), 1)
        top_row.addWidget(self._build_action_panel())
        column.addWidget(top, 1)
        return page

    def _build_device_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("WsSide")
        panel.setFixedWidth(296)
        box = QVBoxLayout(panel)
        box.setContentsMargins(16, 16, 16, 16)
        box.setSpacing(10)

        hero = QFrame()
        hero.setObjectName("WsDeviceHero")
        hb = QVBoxLayout(hero)
        hb.setContentsMargins(14, 12, 14, 12)
        hb.setSpacing(4)

        self._conn_label = QLabel("● CONNECTED")
        self._conn_label.setObjectName("WsConnBadge")
        self._chip_cap = QLabel("Connected Device")
        self._chip_cap.setObjectName("WsMuted")
        self._chip_value = QLabel("—")
        self._chip_value.setObjectName("WsChip")
        self._chip_value.setWordWrap(True)

        hb.addWidget(self._conn_label)
        hb.addWidget(self._chip_cap)
        hb.addWidget(self._chip_value)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        rows_host = QWidget()
        rows_wrap = QVBoxLayout(rows_host)
        rows_wrap.setContentsMargins(0, 0, 0, 0)
        rows_wrap.setSpacing(0)
        self._rows_box = QVBoxLayout()
        self._rows_box.setContentsMargins(0, 0, 0, 0)
        self._rows_box.setSpacing(4)
        rows_wrap.addLayout(self._rows_box)
        rows_wrap.addStretch(1)
        scroll.setWidget(rows_host)

        self._model_button = QPushButton("✓ Confirm model")
        self._model_button.setObjectName("WsAccent")
        self._model_button.setMinimumHeight(36)
        self._model_button.clicked.connect(self._confirm_model)

        disconnect = QPushButton("Disconnect · فصل العرض")
        disconnect.setObjectName("WsGhost")
        disconnect.clicked.connect(lambda: self._show_connect())

        box.addWidget(hero)
        box.addWidget(scroll, 1)
        box.addWidget(self._model_button)
        box.addWidget(disconnect)
        return panel

    def _build_center(self) -> QWidget:
        center = QWidget()
        box = QVBoxLayout(center)
        box.setContentsMargins(20, 16, 20, 14)
        box.setSpacing(14)

        self._tab_row = QHBoxLayout()
        self._tab_row.setSpacing(8)
        box.addLayout(self._tab_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner_wrap = QVBoxLayout(inner)
        inner_wrap.setContentsMargins(0, 0, 4, 0)
        inner_wrap.setSpacing(0)

        self._ops_box = QGridLayout()
        self._ops_box.setContentsMargins(0, 0, 0, 0)
        self._ops_box.setHorizontalSpacing(10)
        self._ops_box.setVerticalSpacing(10)
        inner_wrap.addLayout(self._ops_box)
        inner_wrap.addStretch(1)

        scroll.setWidget(inner)
        box.addWidget(scroll, 1)
        return center

    def _build_action_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("WsSide")
        panel.setFixedWidth(310)
        box = QVBoxLayout(panel)
        box.setContentsMargins(16, 16, 16, 16)
        box.setSpacing(12)

        cap = QLabel("PROCEDURE · العملية المحددة")
        cap.setObjectName("WsSectionCap")

        detail_card = QFrame()
        detail_card.setObjectName("WsActionCard")
        dc = QVBoxLayout(detail_card)
        dc.setContentsMargins(16, 14, 16, 14)
        dc.setSpacing(8)

        self._sel_badge = QLabel("READY")
        self._sel_badge.setObjectName("WsLevelBadge")
        self._sel_badge.setProperty("level", "good")

        self._sel_title = QLabel("—")
        self._sel_title.setObjectName("WsH2")
        self._sel_title.setWordWrap(True)

        self._sel_note = QLabel("")
        self._sel_note.setObjectName("WsMuted")
        self._sel_note.setWordWrap(True)

        dc.addWidget(self._sel_badge, 0, Qt.AlignmentFlag.AlignLeft)
        dc.addWidget(self._sel_title)
        dc.addWidget(self._sel_note)

        self._progress_bar = QProgressBar()
        self._progress_bar.setObjectName("WsProgress")
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(True)
        self._progress_bar.setFormat("%p%")
        self._progress_bar.hide()

        self._confirm_box = QCheckBox(
            "I confirm the customer owns this phone and agrees to this operation.")
        self._confirm_box.setObjectName("WsConfirm")
        self._confirm_box.toggled.connect(lambda _on: self._refresh_start())

        self._start_button = QPushButton("Start")
        self._start_button.setObjectName("WsStart")
        self._start_button.setMinimumHeight(50)
        self._start_button.clicked.connect(self._start)

        box.addWidget(cap)
        box.addWidget(detail_card)
        box.addWidget(self._progress_bar)
        box.addWidget(self._confirm_box)
        box.addWidget(self._start_button)
        box.addStretch(1)
        return panel

    def _build_driver_banner(self) -> QFrame:
        self._driver_banner = QFrame()
        self._driver_banner.setObjectName("WsDriverBanner")
        row = QHBoxLayout(self._driver_banner)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(10)
        self._driver_banner_label = QLabel("")
        self._driver_banner_label.setObjectName("WsDriverBannerText")
        self._driver_banner_label.setWordWrap(True)
        self._driver_fix_button = QPushButton("⬇ تثبيت التعريف المطلوب")
        self._driver_fix_button.setObjectName("WsAccent")
        self._driver_fix_button.clicked.connect(
            lambda: self.smart_driver_requested.emit(list(self._missing_driver_ids))
        )
        row.addWidget(self._driver_banner_label, 1)
        row.addWidget(self._driver_fix_button)
        self._driver_banner.hide()
        return self._driver_banner

    @Slot(object)
    def set_driver_diagnosis(self, diag) -> None:
        """Show or hide the smart driver banner from a ConnectedDriverReport."""
        if diag is None or not getattr(diag, "actionable", False):
            self._missing_driver_ids = []
            self._driver_banner.hide()
            return
        self._missing_driver_ids = list(getattr(diag, "missing_ids", ()))
        summary = getattr(diag, "summary_ar", "") or "تعريف مطلوب للجهاز المتصل."
        self._driver_banner_label.setText(f"⚠ {summary}")
        has_auto = bool(getattr(diag, "local_ready", None) or getattr(diag, "direct_downloadable", None))
        self._driver_fix_button.setText(
            "⬇ تثبيت التعريف المطلوب" if has_auto else "🌐 فتح صفحة التعريف الرسمية"
        )
        self._driver_banner.show()

    def _show_connect(self) -> None:
        if hasattr(self, "_driver_banner"):
            self._missing_driver_ids = []
            self._driver_banner.hide()
        self._platform = None
        self._mode = None
        self._info = None
        self._device_fp = ""
        self._model_known = False
        self._last_problem = None
        self._auto.should_read(None, changed=True)
        self.console.withdraw()
        mode, vid, pid = self.presence.target or (None, 0, 0)
        if mode is DeviceMode.UNKNOWN:
            brand_hint = vendor_name(vid)
            prefix = f"{brand_hint} ({vid:04X}:{pid:04X})" if brand_hint else f"USB {vid:04X}:{pid:04X}"
            self._found_label.setText(
                f"{prefix} connected (charging / non-service mode). "
                "Switch phone to File Transfer (MTP), enable USB debugging (ADB), "
                "or enter Flash/Download mode."
            )
            self._found_label.setVisible(True)
        else:
            self._found_label.setText("")
            self._found_label.setVisible(False)
        self._pages.setCurrentIndex(0)

    def _show_work(self) -> None:
        self._pages.setCurrentIndex(1)

    def handle_event(self, event) -> None:
        self.handle_events([event])

    def handle_events(self, events) -> None:
        if any([self.presence.update(event) for event in events]):
            self._follow()

    @Slot()
    def _follow(self) -> None:
        if self._op_busy:
            self._follow_later = True
            return
        self._follow_later = False
        mode, vid, pid = self.presence.target or (None, 0, 0)
        platform = _MODE_TO_PLATFORM.get(mode)
        if platform is None:
            if self._platform is not None:
                self.console.say("Phone disconnected", "WARN")
            self._show_connect()
            return
        if (platform == cat.MTK and self._platform == cat.MTK and self._info is not None
                and time.monotonic() < self._same_phone_until):
            self._mode = mode
            self._rebuild_rows(vid, pid)
            return
        self._enter(platform, mode, vid, pid)
        self._consider(changed=True)

    def _enter(self, platform: str, mode, vid: int = 0, pid: int = 0) -> None:
        self._platform = platform
        self._mode = mode
        self._info = None
        self._last_problem = None
        self._device_fp = device_fingerprint(
            platform, f"{vid:04x}:{pid:04x}:{getattr(mode, 'name', '')}")
        self._model_known = platform in _MODE_KNOWS_MODEL
        self._conn_label.setText(f"● CONNECTED · {platform.upper()}")
        self._chip_value.setText(self._chip_for(mode))
        self._rebuild_rows(vid, pid)
        self._model_button.setVisible(not self._model_known)
        self._category = cat.categories_for(platform)[0]
        self._rebuild_tabs()
        self._rebuild_ops()
        self._show_work()
        self.console.say(f"Device ready on {platform.upper()} ({mode.name})", "OK")

    def _consider(self, changed: bool) -> None:
        if self._op_busy or self._platform is None:
            return
        if self._mode is DeviceMode.MTP:
            if changed and self._auto.enabled:
                self._auto_reading = True
                self.read_requested.emit(DeviceMode.MTP)
            return
        if self._mode not in _AUTO_MODES:
            if changed and self._auto.enabled:
                self.console.say("Press Read Info to read this phone.")
            return
        wanted = self._auto.should_read(self._mode, changed)
        if self._mode is DeviceMode.FASTBOOT:
            wanted = changed and self._auto.enabled
        if wanted:
            self._auto_reading = True
            self.read_requested.emit(self._mode)
        elif changed and self._auto.enabled and self._mode in MTK_MODES:
            self.console.say("Not read automatically: it may be restarting. "
                             "Press Read Info to read it.")

    def expect_restart(self) -> None:
        self._auto.expect_restart()

    def set_auto_read(self, enabled: bool) -> None:
        self._auto_box.setChecked(enabled)

    def _toggle_auto(self, enabled: bool) -> None:
        self._auto.enabled = enabled
        self.auto_read_changed.emit(enabled)

    @Slot(object)
    def show_driver_lines(self, lines) -> None:
        for working, text in lines:
            self.console.say(text, "OK" if working else "WARN")

    @Slot(int)
    def show_progress(self, percent: int) -> None:
        pct = max(0, min(100, int(percent)))
        self._progress_bar.setValue(pct)
        self._progress_bar.show()
        self.console.say(f"… {pct}%")

    def current_device(self) -> str:
        return self._device_fp

    def current_mode(self):
        return self._mode

    def current_platform(self):
        return self._platform

    def current_info(self):
        return self._info

    def ownership_confirmed(self) -> bool:
        return self._confirm_box.isChecked()

    def set_device_info(self, info) -> None:
        mode = getattr(info, "mode", None)
        extra = getattr(info, "extra", None) or {}
        status = extra.get("status")
        if mode is not None:
            self._auto.finished(info)
        automatic, self._auto_reading = self._auto_reading, False
        if status:
            self._show_problem(info, mode, status, automatic)
            return
        self._last_problem = None
        platform = _MODE_TO_PLATFORM.get(mode)
        if platform is not None and platform != self._platform:
            self._enter(platform, mode)
        if self._platform is None:
            return
        self._info = info
        mtk_eng = getattr(self.engines, "mtk", None) if self.engines is not None else None
        if mtk_eng is not None:
            if getattr(info, "brand", None) and hasattr(mtk_eng, "set_brand"):
                mtk_eng.set_brand(info.brand)
            if getattr(info, "model", None) and hasattr(mtk_eng, "set_model"):
                mtk_eng.set_model(info.model)
        self._device_fp = device_fingerprint_for(self._platform, info)
        if self._platform == cat.MTK:
            self._same_phone_until = time.monotonic() + AutoConnect.SETTLE
        soc = extra.get("soc_platform")
        chip = getattr(info, "chipset", None) or (format_soc_display(soc) if soc else None)
        model = getattr(info, "model", None)
        if chip:
            self._chip_value.setText(str(chip))
        elif model:
            self._chip_value.setText(str(model))
        if model:
            self._model_known = True
            self._model_button.setVisible(False)
            self._rebuild_ops()
        self._rebuild_rows(*self._usb_ids)
        if mode is not None:
            for line in info_lines(info):
                self.console.say(line)
        if extra.get("loader_error"):
            self.console.say(
                "عُرف المعالج، لكن لا يوجد ملف DA/Firehose مناسب له. "
                "أضفه من Settings ثم أعد توصيل الهاتف.", "WARN")
            return
        self.console.say("Device read; license binding updated", "OK")

    def _show_problem(self, info, mode, status: str, automatic: bool) -> None:
        advice = {
            "unauthorized": "الهاتف غير مُصرَّح — اقبل «السماح بتصحيح USB / RSA» على شاشة "
                            "الهاتف. فعّل «السماح دائماً من هذا الحاسوب».",
            "offline": "الهاتف غير جاهز (offline). افصله وأعد توصيله وتأكّد من تفعيل "
                       "تصحيح USB.",
            "none": "لا يوجد هاتف ADB مُصرَّح. فعّل «تصحيح USB» على الهاتف واقبل RSA.",
        }
        if mode in (None, DeviceMode.ADB) and status in advice:
            lines = [advice[status]]
        elif status == "none":
            lines = [str((info.extra or {}).get("error") or "لا يوجد هاتف.")]
        else:
            lines = info_lines(info)
        if automatic and lines == self._last_problem:
            return
        self._last_problem = lines
        for line in lines:
            self.console.say(line, "INFO" if status == "cancelled" else "WARN")

    def _chip_for(self, mode) -> str:
        return {
            DeviceMode.MTK_BROM: "MediaTek (BROM)",
            DeviceMode.MTK_PRELOADER: "MediaTek (Preloader)",
            DeviceMode.QUALCOMM_EDL: "Qualcomm (EDL 9008)",
            DeviceMode.SPD_DOWNLOAD: "Unisoc (SPD)",
            DeviceMode.SAMSUNG_DOWNLOAD: "Samsung (Download)",
            DeviceMode.ADB: "ADB",
            DeviceMode.FASTBOOT: "Fastboot",
            DeviceMode.MTP: "MTP (File transfer)",
        }.get(mode, "—")

    def _rebuild_rows(self, vid: int, pid: int) -> None:
        _clear(self._rows_box)
        self._usb_ids = (vid, pid)
        rows = [("Mode", self._mode.name if self._mode else "—"),
                ("USB id", f"{vid:04X}:{pid:04X}" if vid else "—")]
        info = self._info
        if info is not None:
            extra = getattr(info, "extra", None) or {}
            battery = getattr(info, "battery", None)
            build = getattr(info, "build", None)
            bit = parse_samsung_bit(build)
            soc = extra.get("soc_platform")
            chip_txt = getattr(info, "chipset", None) or (format_soc_display(soc) if soc else None)
            rows += [(name, str(value)) for name, value in (
                ("Brand", getattr(info, "brand", None)),
                ("Model", getattr(info, "model", None)),
                ("Chipset", chip_txt),
                ("HW Code", extra.get("hwcode") or extra.get("hwid")),
                ("Android", getattr(info, "android_version", None)),
                ("Build", build),
                ("Samsung BIT", f"BIT {bit}" if bit is not None else None),
                ("Security Patch", getattr(info, "security_patch", None)),
                ("Storage", getattr(info, "storage", None)),
                ("Battery", None if battery is None else f"{battery}%"),
                ("Bootloader", extra.get("bootloader_state")),
                ("IMEI", getattr(info, "imei", None)),
                ("Serial", extra.get("serial_no") or extra.get("serial")),
                ("Port", extra.get("port")),
                ("Loader", extra.get("loader_files")),
                ("USB id", extra.get("usb") if not vid else None),
            ) if value]
        for key, value in rows:
            line = QFrame()
            line.setObjectName("WsRow")
            lr = QHBoxLayout(line)
            lr.setContentsMargins(10, 5, 10, 5)
            left = QLabel(key)
            left.setObjectName("WsMuted")
            right = QLabel(value)
            right.setObjectName("WsRowValue")
            right.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lr.addWidget(left)
            lr.addStretch(1)
            lr.addWidget(right)
            self._rows_box.addWidget(line)

    def _confirm_model(self) -> None:
        self._model_known = True
        self._model_button.setVisible(False)
        self.console.say("Model confirmed", "OK")
        self._rebuild_ops()
        self._select_current()

    def _rebuild_tabs(self) -> None:
        _clear(self._tab_row)
        self._tab_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for category in cat.categories_for(self._platform):
            glyph = _CAT_GLYPH.get(category, "•")
            button = QPushButton(f"{glyph}  {cat.CATEGORY_LABELS[category]}")
            button.setObjectName("WsTab")
            button.setCheckable(True)
            button.setChecked(category == self._category)
            button.clicked.connect(lambda _c=False, k=category: self._choose_category(k))
            group.addButton(button)
            self._tab_row.addWidget(button, 1)
            self._tab_buttons[category] = button

    def _choose_category(self, category: str) -> None:
        self._category = category
        self._rebuild_ops()

    def _category_ops(self) -> tuple:
        if self._category == cat.SECURITY and self._runner is not None:
            built = []
            for profile in self._runner.profiles_for(self._platform):
                level = cat.CONFIRM if self._runner.needs_confirmation(profile) else cat.SAFE
                op = cat.Operation(
                    key=profile.id, label=profile.label, category=cat.SECURITY,
                    platforms=frozenset({self._platform}), level=level,
                    needs_model=False, note=getattr(profile, "description", ""))
                self._dynamic[op.key] = op
                built.append(op)
            if built:
                return tuple(built)
        return cat.by_category(self._platform, self._category)

    def _lookup(self, key):
        if not key:
            return None
        return self._dynamic.get(key) or cat.BY_KEY.get(key)

    def _rebuild_ops(self) -> None:
        _clear(self._ops_box)
        self._op_buttons: dict[str, QPushButton] = {}
        self._dynamic = {}
        ops = self._category_ops()
        if self._op_key not in {o.key for o in ops}:
            self._op_key = ops[0].key if ops else None

        glyph = _CAT_GLYPH.get(self._category, "•")
        for idx, op in enumerate(ops):
            locked = cat.is_locked(op, self._model_known)
            lvl_name = "muted" if locked else _LEVEL_COLOR[op.level]
            button = QPushButton()
            button.setObjectName("WsOp")
            button.setProperty("selected", op.key == self._op_key)
            button.setProperty("danger", op.level == cat.CONFIRM)
            button.setProperty("level", lvl_name)
            button.setEnabled(not locked)

            card_lay = QVBoxLayout(button)
            card_lay.setContentsMargins(16, 12, 16, 12)
            card_lay.setSpacing(6)

            top_row = QHBoxLayout()
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.setSpacing(8)
            icon_lbl = QLabel(glyph)
            icon_lbl.setObjectName("WsOpIcon")
            icon_lbl.setProperty("level", lvl_name)
            name = QLabel(op.label)
            name.setObjectName("WsOpName")
            name.setWordWrap(True)
            top_row.addWidget(icon_lbl)
            top_row.addWidget(name, 1)

            tag = QLabel("🔒 Needs model" if locked else op.tag())
            tag.setObjectName("WsOpTag")
            tag.setProperty("level", lvl_name)

            card_lay.addLayout(top_row)
            card_lay.addWidget(tag)
            button.setMinimumHeight(74)
            button.clicked.connect(lambda _c=False, k=op.key: self._select(k))

            r, c = divmod(idx, 2)
            self._ops_box.addWidget(button, r, c)
            self._op_buttons[op.key] = button

        self._select_current()

    def _select(self, key: str) -> None:
        self._op_key = key
        self._select_current()

    def _select_current(self) -> None:
        for key, button in getattr(self, "_op_buttons", {}).items():
            button.setProperty("selected", key == self._op_key)
            button.style().unpolish(button)
            button.style().polish(button)
        op = self._lookup(self._op_key)
        if op is None:
            self._sel_title.setText("—")
            self._sel_note.setText("")
            self._sel_badge.setText("IDLE")
            self._confirm_box.setVisible(False)
            self._start_button.setEnabled(False)
            return
        locked = cat.is_locked(op, self._model_known)
        lvl_name = "muted" if locked else _LEVEL_COLOR[op.level]
        self._sel_badge.setText("LOCKED · اختر الموديل" if locked else op.tag().upper())
        self._sel_badge.setProperty("level", lvl_name)
        self._sel_badge.style().unpolish(self._sel_badge)
        self._sel_badge.style().polish(self._sel_badge)
        self._sel_title.setText(op.label)
        self._sel_note.setText(op.note or op.tag())
        self._confirm_box.setVisible(cat.requires_confirmation(op))
        self._confirm_box.setChecked(False)
        self._refresh_start()

    def _refresh_start(self) -> None:
        op = self._lookup(self._op_key)
        if op is None:
            self._start_button.setEnabled(False)
            return
        locked = cat.is_locked(op, self._model_known)
        needs_ok = cat.requires_confirmation(op)
        ok = self._confirm_box.isChecked()
        self._start_button.setEnabled(
            not self._op_busy and not locked and (ok or not needs_ok))
        self._start_button.setText(f"▶  Start · {op.label}")
        self._start_button.setProperty("danger", needs_ok)
        self._start_button.style().unpolish(self._start_button)
        self._start_button.style().polish(self._start_button)

    def set_operation_busy(self, busy: bool, stoppable: bool = False) -> None:
        self._op_busy = busy
        self._stoppable = busy and stoppable
        self._stop_button.setVisible(self._stoppable)
        self._wait_button.setEnabled(not busy)
        self._install_drivers_button.setEnabled(not busy)
        if hasattr(self, '_driver_fix_button'):
            self._driver_fix_button.setEnabled(not busy)
        self._update_button.setEnabled(not busy)
        self._console_status.setText("● RUNNING · قيد التنفيذ" if busy else "● READY · جاهز")
        self._console_status.setProperty("busy", busy)
        self._console_status.style().unpolish(self._console_status)
        self._console_status.style().polish(self._console_status)
        if busy:
            self._progress_bar.setValue(0)
            self._progress_bar.show()
        else:
            self._progress_bar.hide()
        self._refresh_start()
        self.busy_changed.emit(busy)
        if not busy:
            if self._closing:
                QTimer.singleShot(0, self.close)
            elif self._follow_later:
                QTimer.singleShot(0, self._follow)

    def stop_refused(self) -> None:
        self._closing = False
        self.console.say("بدأ العمل على الهاتف ولا يمكن إيقافه الآن.", "WARN")

    def share_with(self, page) -> None:
        def on_busy(busy: bool) -> None:
            if not busy:
                self.expect_restart()
            self.set_operation_busy(busy)

        page.busy_changed.connect(on_busy)
        self.busy_changed.connect(
            lambda busy: None if page.busy else page.set_device_busy(busy))

    def closeEvent(self, event) -> None:
        if self._op_busy:
            event.ignore()
            if self._stoppable:
                self._closing = True
                self.stop_requested.emit()
            else:
                self.console.say("عملية جارية على الهاتف — انتظر انتهاءها قبل الإغلاق.", "WARN")
            return
        event.accept()
        self.closed.emit()

    def operation_busy(self) -> bool:
        return self._op_busy

    def _start(self) -> None:
        if self._op_busy:
            self.console.say("عملية جارية — انتظر انتهاءها قبل بدء أخرى", "WARN")
            return
        if self._op_key is None or not self._start_button.isEnabled():
            return
        op = self._lookup(self._op_key)
        if op is None:
            return
        self.console.say(f"{op.label}: requested")
        self.run_operation.emit(op.key)
        if callable(self._run):
            self._run(op.key)

    def _set_theme(self, name: str) -> None:
        self._theme = name
        self._apply_theme()

    def _apply_theme(self) -> None:
        self.setStyleSheet(self._qss(THEMES[self._theme]))

    def _qss(self, t: dict) -> str:
        return f"""
        QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: 'Segoe UI'; font-size: 13px; }}
        QLabel, QCheckBox {{ background: transparent; }}
        #WsHeader, #WsSide {{ background: {t['panel']}; }}
        #WsHeader {{ border-bottom: 1px solid {t['line']}; }}
        #WsSide {{ border-left: 1px solid {t['line']}; border-right: 1px solid {t['line']}; }}
        #WsEmblem {{ background: {t['accent']}; color: {t['on']}; border-radius: 7px; font-size: 16px; font-weight: 900; }}
        #WsLogo {{ font-size: 17px; font-weight: 900; letter-spacing: 1px; }}
        #WsVersionPill {{ background: {t['accent']}; color: {t['on']}; padding: 3px 8px; border-radius: 7px; font-size: 11px; font-weight: 800; }}
        #WsPill {{ background: {t['pill_bg']}; color: {t['muted']}; padding: 4px 10px; border-radius: 9px; font-size: 12px; font-weight: 600; }}
        #WsRadarRing {{ font-size: 64px; color: {t['accent']}; padding-bottom: 4px; }}
        #WsFoundBanner {{ background: {t['card']}; color: {t['warn']}; border: 1px solid {t['line']}; border-radius: 10px; padding: 10px 16px; font-weight: 600; }}
        #WsConnectStrip {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 10px; }}
        #WsMutedCheck {{ color: {t['muted']}; font-size: 12px; }}
        #WsH1 {{ font-size: 22px; font-weight: 800; }}
        #WsH2 {{ font-size: 17px; font-weight: 800; }}
        #WsSectionCap {{ color: {t['muted']}; font-size: 11px; font-weight: 800; letter-spacing: 0.8px; }}
        #WsDeviceHero {{ background: {t['card']}; border: 1px solid {t['line']}; border-radius: 12px; }}
        #WsConnBadge {{ color: {t['good']}; font-size: 11px; font-weight: 800; letter-spacing: 0.6px; }}
        #WsChip {{ font-size: 19px; font-weight: 900; }}
        #WsMuted {{ color: {t['muted']}; }}
        #WsGood {{ color: {t['good']}; font-weight: 700; }}
        #WsRow {{ background: {t['card']}; border: 1px solid {t['line']}; border-radius: 8px; }}
        #WsRowValue {{ font-weight: 700; }}
        #WsActionCard {{ background: {t['card']}; border: 1px solid {t['line']}; border-radius: 12px; }}
        #WsGhost {{ background: transparent; color: {t['text']}; border: 1px solid {t['line']};
                    border-radius: 8px; padding: 6px 12px; font-weight: 600; }}
        #WsGhost:hover {{ background: {t['card_hover']}; border-color: {t['accent']}; }}
        #WsUpdateBtn {{ background: {t['badge_ok_bg']}; color: {t['good']}; border: 1px solid {t['good']};
                        border-radius: 8px; padding: 6px 12px; font-weight: 700; }}
        #WsUpdateBtn:hover {{ background: {t['good']}; color: #FFFFFF; }}
        #WsStopBtn {{ background: {t['redbtn']}; color: #FFFFFF; border: 0;
                      border-radius: 8px; padding: 6px 13px; font-weight: 800; }}
        #WsAccent, #WsStart {{ background: {t['accent']}; color: {t['on']}; border: 0;
                    border-radius: 10px; padding: 10px 16px; font-weight: 800; }}
        #WsStart {{ padding: 14px; font-size: 15px; }}
        #WsStart:disabled {{ background: {t['card']}; color: {t['muted']}; border: 1px solid {t['line']}; }}
        #WsStart[danger="true"] {{ background: {t['redbtn']}; color: #FFFFFF; }}
        #WsSwatch {{ border-radius: 11px; border: 2px solid {t['muted']}; background: {t['card']}; }}
        #WsTab {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['line']}; border-radius: 10px;
                  padding: 10px 14px; font-weight: 700; }}
        #WsTab:hover {{ background: {t['card_hover']}; }}
        #WsTab:checked {{ background: {t['accent']}; color: {t['on']}; border-color: {t['accent']}; }}
        #WsOp {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['line']};
                 border-left: 4px solid {t['good']}; border-radius: 12px; text-align: left; }}
        #WsOp:hover {{ background: {t['card_hover']}; }}
        #WsOp[level="warn"] {{ border-left: 4px solid {t['warn']}; }}
        #WsOp[level="red"] {{ border-left: 4px solid {t['red']}; }}
        #WsOp[level="muted"] {{ border-left: 4px solid {t['line']}; }}
        #WsOp[selected="true"] {{ background: {t['sel']}; border: 2px solid {t['accent']}; border-left: 5px solid {t['accent']}; }}
        #WsOp:disabled {{ color: {t['muted']}; }}
        #WsOpIcon {{ font-size: 15px; font-weight: 800; color: {t['accent']}; }}
        #WsOpIcon[level="good"] {{ color: {t['good']}; }}
        #WsOpIcon[level="warn"] {{ color: {t['warn']}; }}
        #WsOpIcon[level="red"] {{ color: {t['red']}; }}
        #WsOpName {{ font-size: 14px; font-weight: 700; }}
        #WsOpTag {{ font-size: 11px; font-weight: 700; }}
        #WsOpTag[level="good"] {{ color: {t['good']}; }}
        #WsOpTag[level="warn"] {{ color: {t['warn']}; }}
        #WsOpTag[level="red"] {{ color: {t['red']}; }}
        #WsOpTag[level="muted"] {{ color: {t['muted']}; }}
        #WsLevelBadge {{ padding: 3px 9px; border-radius: 7px; font-size: 10px; font-weight: 800; letter-spacing: 0.6px; }}
        #WsLevelBadge[level="good"] {{ background: {t['badge_ok_bg']}; color: {t['good']}; }}
        #WsLevelBadge[level="warn"] {{ background: {t['badge_warn_bg']}; color: {t['warn']}; }}
        #WsLevelBadge[level="red"] {{ background: {t['badge_red_bg']}; color: {t['red']}; }}
        #WsLevelBadge[level="muted"] {{ background: {t['pill_bg']}; color: {t['muted']}; }}
        #WsProgress {{ background: {t['card']}; border: 1px solid {t['line']}; border-radius: 8px; height: 22px; text-align: center; font-weight: 700; }}
        #WsProgress::chunk {{ background: {t['accent']}; border-radius: 7px; }}
        #WsConfirm {{ color: {t['text']}; font-weight: 600; }}
        #WsDriverBanner {{ background: {t.get('badge_warn_bg', t['card'])}; border-bottom: 1px solid {t['warn']}; }}
        #WsDriverBannerText {{ color: {t['warn']}; font-weight: 700; }}
        #WsConsoleWrap {{ background: {t['con']}; border-top: 2px solid {t['line']}; }}
        #WsConsoleBar {{ background: {t['panel']}; border-bottom: 1px solid {t['line']}; }}
        #WsConsoleStatus {{ color: {t['good']}; font-size: 11px; font-weight: 800; }}
        #WsConsoleStatus[busy="true"] {{ color: {t['warn']}; }}
        #WsConsoleTitle {{ color: {t['muted']}; font-size: 12px; font-weight: 700; }}
        #WsMiniBtn {{ background: {t['card']}; color: {t['text']}; border: 1px solid {t['line']}; border-radius: 6px; padding: 2px 10px; font-size: 11px; font-weight: 600; }}
        #WsMiniBtn:hover {{ border-color: {t['accent']}; }}
        """
