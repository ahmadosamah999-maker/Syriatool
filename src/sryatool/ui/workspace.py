"""Workspace window: the approved auto-detect + single-screen operations layout.

Flow: the window starts on a "Connect a phone" screen. When a device event
arrives (``handle_event``) it switches to the workspace: a left device panel, a
centre column of category tabs with the operations as a vertical list of
buttons, a right action panel (with an ownership-confirmation gate for
security operations), and a large log console across the bottom.

``MainWindow`` stays behind it for the settings; ``app.main`` shows
it unless ``SRYATOOL_UI=classic`` is set. Operation dispatch is exposed through the
``run_operation(key)`` signal and the optional ``run`` callback: wire those to
the existing engines/workers to execute real operations. The operation
catalogue, platform filtering, model gating and confirmation come from
``workspace_catalog`` and are unit-tested in ``tests/test_workspace_catalog.py``.
"""

from __future__ import annotations

import time

from PySide6.QtCore import QSize, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from sryatool.core.types import DeviceMode
from sryatool.core.licensing import device_fingerprint, device_fingerprint_for
from sryatool.ui.console import Console
from sryatool.ui.present import (
    MTK_MODES,
    AutoConnect,
    DevicePresence,
    format_soc_display,
    info_lines,
)
from sryatool.ui import workspace_catalog as cat

AUTO_CHECK_MS = 1000
# Read as soon as they appear. SPD, Qualcomm and Samsung are left to the button: their
# download session starts once per connection, and a read here would use it up.
_AUTO_MODES = (*MTK_MODES, DeviceMode.ADB, DeviceMode.FASTBOOT)

# DeviceMode -> catalogue platform code.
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
# Modes that already expose the exact model (so no "Confirm model" is needed).
_MODE_KNOWS_MODEL = {cat.ADB, cat.FASTBOOT, cat.SAMSUNG, cat.MTP}

# Three colour themes, matching the approved design.
THEMES = {
    "Black": {"bg": "#0E0F13", "panel": "#16171D", "card": "#1F2028", "sel": "#343640",
              "text": "#F4F5F8", "muted": "#9CA0AC", "line": "#2A2C36", "accent": "#F4BC3C",
              "on": "#17130A", "good": "#4FD69B", "warn": "#FFC368", "red": "#FF8E82",
              "redbtn": "#C6372A", "con": "#0A0B0E", "swatch": "#000000"},
    "Blue": {"bg": "#09245C", "panel": "#0F2E72", "card": "#1A3E8C", "sel": "#2B5BB8",
             "text": "#FFFFFF", "muted": "#C3D4F2", "line": "#2A4A96", "accent": "#8CC6FF",
             "on": "#06183F", "good": "#8DEBC0", "warn": "#FFD08A", "red": "#FFB3A9",
             "redbtn": "#C33A5A", "con": "#061640", "swatch": "#1B55C4"},
    "Light": {"bg": "#EDF0F5", "panel": "#FFFFFF", "card": "#F3F6FA", "sel": "#DBE6FB",
              "text": "#141821", "muted": "#5A6170", "line": "#DEE3EB", "accent": "#1F5FD6",
              "on": "#FFFFFF", "good": "#0B7445", "warn": "#8A4A00", "red": "#B0240F",
              "redbtn": "#B0240F", "con": "#151A22", "swatch": "#FFFFFF"},
}

_LEVEL_COLOR = {cat.SAFE: "good", cat.CAUTION: "warn", cat.CONFIRM: "red"}


def _clear(layout) -> None:
    """Remove and delete every widget in a layout."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


class WorkspaceWindow(QMainWindow):
    """Self-contained workspace shell. All dependencies are passed in."""

    run_operation = Signal(str)  # operation key
    adb_scan = Signal()
    com_scan = Signal()
    mtp_scan = Signal()
    install_drivers = Signal()  # install bundled USB drivers (UsbDk etc.)
    read_requested = Signal(object)  # DeviceMode: read this phone now
    wait_mtk = Signal()  # start mtk before the phone is plugged in
    stop_requested = Signal()
    settings_requested = Signal()
    update_requested = Signal()
    auto_read_changed = Signal(bool)
    busy_changed = Signal(bool)
    closed = Signal()

    def __init__(self, engines=None, logbus=None, run=None, runner=None, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.logbus = logbus
        self._run = run
        self._runner = runner          # WorkspaceRunner: Security -> real profiles
        self._dynamic: dict = {}        # op key -> Operation built from a profile
        self._theme = "Black"
        self._platform: str | None = None
        self._mode = None               # DeviceMode of the connected phone
        self._info = None               # last DeviceInfo from a read
        self._device_fp = ""            # license binding for the connected phone
        self._model_known = False
        self._category = cat.INFO
        self._op_key: str | None = None
        self._op_busy = False           # an operation (or its authorize) is running
        self._stoppable = False         # ...and nothing is at risk if it stops
        self._closing = False
        self.presence = DevicePresence()
        self._auto = AutoConnect()
        self._auto.enabled = True
        self._follow_later = False      # the phone changed during an operation
        self._same_phone_until = 0.0    # after an mtk read it returns with the DA's ids
        self._last_problem = None
        self._auto_reading = False      # the read in progress was not asked for

        self.setWindowTitle("Syriatool")
        self.resize(1320, 860)
        self.setMinimumSize(1040, 680)

        self.console = Console()
        central = QWidget()
        column = QVBoxLayout(central)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_header())

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_connect())  # index 0
        self._pages.addWidget(self._build_work())      # index 1
        column.addWidget(self._pages, 1)
        # Below both screens: the scans, the driver install and the waiting all start
        # on the connect screen, so their results must be readable there.
        console_wrap = QFrame()
        console_wrap.setObjectName("WsConsoleWrap")
        console_wrap.setFixedHeight(214)
        cwl = QVBoxLayout(console_wrap)
        cwl.setContentsMargins(0, 0, 0, 0)
        cwl.addWidget(self.console)
        column.addWidget(console_wrap)
        self.setCentralWidget(central)

        self._apply_theme()
        self._show_connect()
        self._timer = QTimer(self)  # an unauthorized phone sends no event when allowed
        self._timer.timeout.connect(lambda: self._consider(changed=False))
        self._timer.start(AUTO_CHECK_MS)

    # --- header -----------------------------------------------------------
    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("WsHeader")
        header.setFixedHeight(52)
        logo = QLabel("Syriatool")
        logo.setObjectName("WsLogo")
        licence = QLabel("Trial · وضع تجريبي")
        licence.setObjectName("WsPill")
        self._adb_button = QPushButton("ADB Scan")
        self._adb_button.setObjectName("WsGhost")
        self._adb_button.clicked.connect(self.adb_scan.emit)
        self._com_button = QPushButton("COM Scan")
        self._com_button.setObjectName("WsGhost")
        self._com_button.clicked.connect(self.com_scan.emit)
        self._mtp_button = QPushButton("MTP Scan")
        self._mtp_button.setObjectName("WsGhost")
        self._mtp_button.setToolTip("Read a running phone that has USB debugging off "
                                    "(File transfer / MTP).")
        self._mtp_button.clicked.connect(self.mtp_scan.emit)
        self._update_button = QPushButton("تحديث · Update")
        self._update_button.setObjectName("WsGhost")
        self._update_button.setToolTip(
            "Check & download the newest Syriatool release at max speed (8 connections + resume).")
        self._update_button.clicked.connect(self.update_requested.emit)
        self._settings_button = QPushButton("Settings")
        self._settings_button.setObjectName("WsGhost")
        self._settings_button.clicked.connect(self.settings_requested.emit)
        self._stop_button = QPushButton("Stop")
        self._stop_button.setObjectName("WsGhost")
        self._stop_button.clicked.connect(self.stop_requested.emit)
        self._stop_button.hide()

        self._theme_buttons: dict[str, QPushButton] = {}
        theme_group = QButtonGroup(self)
        theme_group.setExclusive(True)
        theme_row = QHBoxLayout()
        theme_row.setSpacing(2)
        for name in THEMES:
            dot = QPushButton()
            dot.setObjectName("WsSwatch")
            dot.setCheckable(True)
            dot.setFixedSize(QSize(26, 26))
            dot.setChecked(name == self._theme)
            dot.setToolTip(name)
            # Each dot wears its own theme's colour so the switcher reads at a
            # glance (the shared qss can only paint them all one colour).
            swatch = THEMES[name]["swatch"]
            dot.setStyleSheet(
                f"#WsSwatch {{ background: {swatch}; border-radius: 13px;"
                f" border: 2px solid rgba(255,255,255,0.35); }}"
                f"#WsSwatch:checked {{ border: 3px solid #FFFFFF; }}"
            )
            dot.clicked.connect(lambda _checked=False, n=name: self._set_theme(n))
            theme_group.addButton(dot)
            theme_row.addWidget(dot)
            self._theme_buttons[name] = dot

        row = QHBoxLayout(header)
        row.setContentsMargins(16, 0, 16, 0)
        row.setSpacing(10)
        row.addWidget(logo)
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

    # --- connect screen ---------------------------------------------------
    def _build_connect(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.addStretch(1)
        card = QFrame()
        card.setObjectName("WsCard")
        card.setMaximumWidth(600)
        box = QVBoxLayout(card)
        box.setContentsMargins(34, 30, 34, 30)
        box.setSpacing(10)
        title = QLabel("Connect a phone")
        title.setObjectName("WsH1")
        intro = QLabel("Syriatool detects the phone, reads it, and opens the tasks it supports.")
        intro.setObjectName("WsMuted")
        intro.setWordWrap(True)
        hint = QLabel("First time? Install the USB drivers below (needed for MediaTek BROM). "
                      "If a phone does not appear, use ADB Scan or COM Scan above.")
        hint.setObjectName("WsMuted")
        hint.setWordWrap(True)
        self._install_drivers_button = QPushButton("Install USB drivers / تثبيت تعريفات USB")
        self._install_drivers_button.clicked.connect(self.install_drivers.emit)
        self._found_label = QLabel()
        self._found_label.setObjectName("WsGood")
        self._found_label.setWordWrap(True)
        self._wait_button = QPushButton("Wait for MediaTek (powered off)")
        self._wait_button.setObjectName("WsAccent")
        self._wait_button.clicked.connect(self.wait_mtk.emit)
        self._auto_box = QCheckBox("Read the phone automatically when it connects")
        self._auto_box.setObjectName("WsConfirm")
        self._auto_box.setChecked(True)
        self._auto_box.toggled.connect(self._toggle_auto)
        box.addWidget(title)
        box.addWidget(intro)
        box.addSpacing(8)
        box.addWidget(self._found_label)
        box.addWidget(hint)
        box.addSpacing(6)
        box.addWidget(self._auto_box)
        box.addWidget(self._wait_button)
        box.addWidget(self._install_drivers_button)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card, 2)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        return page

    # --- work screen ------------------------------------------------------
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
        panel.setFixedWidth(264)
        box = QVBoxLayout(panel)
        box.setContentsMargins(20, 20, 20, 20)
        box.setSpacing(14)
        self._conn_label = QLabel("Connected")
        self._conn_label.setObjectName("WsGood")
        self._chip_cap = QLabel("Chipset")
        self._chip_cap.setObjectName("WsMuted")
        self._chip_value = QLabel("—")
        self._chip_value.setObjectName("WsChip")
        self._chip_value.setWordWrap(True)
        self._rows_box = QVBoxLayout()
        self._rows_box.setSpacing(0)
        self._model_button = QPushButton("Confirm model")
        self._model_button.setObjectName("WsAccent")
        self._model_button.clicked.connect(self._confirm_model)
        box.addWidget(self._conn_label)
        box.addWidget(self._chip_cap)
        box.addWidget(self._chip_value)
        box.addLayout(self._rows_box)
        box.addWidget(self._model_button)
        box.addStretch(1)
        disconnect = QPushButton("Disconnect")
        disconnect.setObjectName("WsGhost")
        disconnect.clicked.connect(lambda: self._show_connect())
        box.addWidget(disconnect)
        return panel

    def _build_center(self) -> QWidget:
        center = QWidget()
        box = QVBoxLayout(center)
        box.setContentsMargins(22, 20, 22, 16)
        box.setSpacing(14)
        self._tab_row = QHBoxLayout()
        self._tab_row.setSpacing(6)
        box.addLayout(self._tab_row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        self._ops_box = QVBoxLayout(inner)
        self._ops_box.setContentsMargins(0, 0, 4, 0)
        self._ops_box.setSpacing(8)
        self._ops_box.addStretch(1)
        scroll.setWidget(inner)
        box.addWidget(scroll, 1)
        return center

    def _build_action_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("WsSide")
        panel.setFixedWidth(300)
        box = QVBoxLayout(panel)
        box.setContentsMargins(20, 20, 20, 20)
        box.setSpacing(12)
        cap = QLabel("Selected operation")
        cap.setObjectName("WsMuted")
        self._sel_title = QLabel("—")
        self._sel_title.setObjectName("WsH2")
        self._sel_title.setWordWrap(True)
        self._sel_note = QLabel("")
        self._sel_note.setObjectName("WsMuted")
        self._sel_note.setWordWrap(True)
        self._confirm_box = QCheckBox(
            "I confirm the customer owns this phone and agrees to this operation.")
        self._confirm_box.setObjectName("WsConfirm")
        self._confirm_box.toggled.connect(lambda _on: self._refresh_start())
        self._start_button = QPushButton("Start")
        self._start_button.setObjectName("WsStart")
        self._start_button.clicked.connect(self._start)
        box.addWidget(cap)
        box.addWidget(self._sel_title)
        box.addWidget(self._sel_note)
        box.addSpacing(4)
        box.addWidget(self._confirm_box)
        box.addWidget(self._start_button)
        box.addStretch(1)
        return panel

    # --- state transitions ------------------------------------------------
    def _show_connect(self) -> None:
        """No phone is being worked on: nothing read from one may stay behind."""
        self._platform = None
        self._mode = None
        self._info = None
        self._device_fp = ""
        self._model_known = False
        self._last_problem = None
        self._auto.should_read(None, changed=True)  # forget pending retries
        self.console.withdraw()
        mode, vid, pid = self.presence.target or (None, 0, 0)
        self._found_label.setText(
            "" if mode is not DeviceMode.UNKNOWN else
            f"USB {vid:04X}:{pid:04X} connected, but not in a service mode. "
            "If this is a running phone, press MTP Scan to read it over File transfer, "
            "or turn on USB debugging, or enter the download mode.")
        self._found_label.setVisible(mode is DeviceMode.UNKNOWN)
        self._pages.setCurrentIndex(0)

    def _show_work(self) -> None:
        self._pages.setCurrentIndex(1)

    def handle_event(self, event) -> None:
        self.handle_events([event])

    def handle_events(self, events) -> None:
        """Take one poll's events together: a phone that changes its ids leaves and
        returns in the same batch, and must not look unplugged in between."""
        if any([self.presence.update(event) for event in events]):
            self._follow()

    @Slot()
    def _follow(self) -> None:
        """Show the phone that is connected now, if it is not the one shown."""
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
        """Start afresh on a phone; nothing carries over from the one before."""
        self._platform = platform
        self._mode = mode
        self._info = None
        self._last_problem = None
        # Coarse binding from the connection; strengthened to IMEI/model after a read.
        self._device_fp = device_fingerprint(
            platform, f"{vid:04x}:{pid:04x}:{getattr(mode, 'name', '')}")
        self._model_known = platform in _MODE_KNOWS_MODEL
        self._chip_value.setText(self._chip_for(mode))
        self._rebuild_rows(vid, pid)
        self._model_button.setVisible(not self._model_known)
        self._category = cat.categories_for(platform)[0]
        self._rebuild_tabs()
        self._rebuild_ops()
        self._show_work()
        self.console.say(f"Device ready on {platform.upper()} ({mode.name})", "OK")

    def _consider(self, changed: bool) -> None:
        """Ask for a read when this phone should be read without being told to."""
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
        """From the saved settings."""
        self._auto_box.setChecked(enabled)

    def _toggle_auto(self, enabled: bool) -> None:
        self._auto.enabled = enabled
        self.auto_read_changed.emit(enabled)

    @Slot(object)
    def show_driver_lines(self, lines) -> None:
        """(working, text) for each driver Windows reports for a new device."""
        for working, text in lines:
            self.console.say(text, "OK" if working else "WARN")

    @Slot(int)
    def show_progress(self, percent: int) -> None:
        self.console.say(f"… {percent}%")

    def current_device(self) -> str:
        """The current phone's license binding (device fingerprint)."""
        return self._device_fp

    def current_mode(self):
        """The DeviceMode of the connected phone, for picking the right engine."""
        return self._mode

    def current_platform(self):
        """The platform code (mtk/spd/qcom/...) of the connected phone, or None."""
        return self._platform

    def current_info(self):
        """The last DeviceInfo read from the phone, or None."""
        return self._info

    def ownership_confirmed(self) -> bool:
        """Whether the technician ticked the customer-ownership box."""
        return self._confirm_box.isChecked()

    def set_device_info(self, info) -> None:
        """Apply a read result: say plainly why a read failed, and on a good one show
        this exact phone and bind the license to it."""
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
            # Read without being seen on USB (ADB Scan, or waiting for MediaTek).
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
        if chip:
            self._chip_value.setText(str(chip))
        if getattr(info, "model", None):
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
        # The advice above is about adb; other engines bring their own explanation.
        if mode in (None, DeviceMode.ADB) and status in advice:
            lines = [advice[status]]
        elif status == "none":
            lines = [str((info.extra or {}).get("error") or "لا يوجد هاتف.")]
        else:
            lines = info_lines(info)
        if automatic and lines == self._last_problem:
            return  # an automatic retry with the same outcome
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
            rows += [(name, str(value)) for name, value in (
                ("Brand", getattr(info, "brand", None)),
                ("Model", getattr(info, "model", None)),
                ("Android", getattr(info, "android_version", None)),
                ("Storage", getattr(info, "storage", None)),
                ("Battery", None if battery is None else f"{battery}%"),
                ("Bootloader", extra.get("bootloader_state")),
                ("Serial", extra.get("serial_no") or extra.get("serial")),
                ("Port", extra.get("port")),
                ("USB id", extra.get("usb") if not vid else None),  # avoid a 2nd USB-id row
            ) if value]
        for key, value in rows:
            line = QFrame()
            line.setObjectName("WsRow")
            lr = QHBoxLayout(line)
            lr.setContentsMargins(0, 0, 0, 0)
            left = QLabel(key)
            left.setObjectName("WsMuted")
            right = QLabel(value)
            right.setObjectName("WsRowValue")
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

    # --- tabs & operation buttons ----------------------------------------
    def _rebuild_tabs(self) -> None:
        _clear(self._tab_row)
        self._tab_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for category in cat.categories_for(self._platform):
            button = QPushButton(cat.CATEGORY_LABELS[category])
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
        """Operations for the current category. Security is driven by the real
        maintenance profiles when a runner is supplied; everything else, and any
        platform with no profiles, uses the static catalogue."""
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
        """An Operation by key, dynamic (profile-built) first, then the catalogue."""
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
        for op in ops:
            locked = cat.is_locked(op, self._model_known)
            button = QPushButton()
            button.setObjectName("WsOp")
            button.setProperty("selected", op.key == self._op_key)
            button.setProperty("danger", op.level == cat.CONFIRM)
            button.setEnabled(not locked)
            name = QLabel(op.label)
            name.setObjectName("WsOpName")
            tag = QLabel("Needs model" if locked else op.tag())
            tag.setObjectName("WsOpTag")
            tag.setProperty("level", "muted" if locked else _LEVEL_COLOR[op.level])
            inner = QHBoxLayout(button)
            inner.setContentsMargins(16, 0, 16, 0)
            inner.addWidget(name)
            inner.addStretch(1)
            inner.addWidget(tag)
            button.setFixedHeight(46)  # tighter, denser list (less empty space)
            button.clicked.connect(lambda _c=False, k=op.key: self._select(k))
            self._ops_box.addWidget(button)
            self._op_buttons[op.key] = button
        self._ops_box.addStretch(1)
        self._select_current()

    # --- selection & run --------------------------------------------------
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
            self._confirm_box.setVisible(False)
            self._start_button.setEnabled(False)
            return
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
        self._start_button.setText(f"Start · {op.label}")
        self._start_button.setProperty("danger", needs_ok)
        self._start_button.style().unpolish(self._start_button)
        self._start_button.style().polish(self._start_button)

    def set_operation_busy(self, busy: bool, stoppable: bool = False) -> None:
        """Lock the window while an operation (or its authorize) runs, so a
        second click can't overwrite the live worker/thread and crash."""
        self._op_busy = busy
        self._stoppable = busy and stoppable
        self._stop_button.setVisible(self._stoppable)
        self._wait_button.setEnabled(not busy)
        self._install_drivers_button.setEnabled(not busy)
        self._update_button.setEnabled(not busy)
        self._refresh_start()  # still locked if the model or the ownership is missing
        self.busy_changed.emit(busy)
        if not busy:
            if self._closing:
                QTimer.singleShot(0, self.close)
            elif self._follow_later:
                QTimer.singleShot(0, self._follow)

    def stop_refused(self) -> None:
        """The operation is past the point where it may be interrupted."""
        self._closing = False
        self.console.say("بدأ العمل على الهاتف ولا يمكن إيقافه الآن.", "WARN")

    def share_with(self, page) -> None:
        """Let a device page and this window take turns with the phone."""
        def on_busy(busy: bool) -> None:
            if not busy:
                self.expect_restart()
            self.set_operation_busy(busy)

        page.busy_changed.connect(on_busy)
        self.busy_changed.connect(
            lambda busy: None if page.busy else page.set_device_busy(busy))

    def closeEvent(self, event) -> None:
        """Quitting mid-operation would kill the program while it drives the phone."""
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

    # --- theme ------------------------------------------------------------
    def _set_theme(self, name: str) -> None:
        self._theme = name
        self._apply_theme()

    def _apply_theme(self) -> None:
        self.setStyleSheet(self._qss(THEMES[self._theme]))

    def _qss(self, t: dict) -> str:
        return f"""
        QWidget {{ background: {t['bg']}; color: {t['text']}; font-family: 'Segoe UI'; font-size: 14px; }}
        QLabel, QCheckBox {{ background: transparent; }}
        #WsHeader, #WsSide {{ background: {t['panel']}; }}
        #WsHeader {{ border-bottom: 1px solid {t['line']}; }}
        #WsSide {{ border: 1px solid {t['line']}; }}
        #WsLogo {{ font-size: 20px; font-weight: 800; }}
        #WsPill {{ background: {t['card']}; color: {t['muted']}; padding: 5px 12px; border-radius: 12px; }}
        #WsH1 {{ font-size: 28px; font-weight: 800; }}
        #WsH2 {{ font-size: 20px; font-weight: 800; }}
        #WsChip {{ font-size: 22px; font-weight: 800; }}
        #WsMuted {{ color: {t['muted']}; }}
        #WsGood {{ color: {t['good']}; font-weight: 700; }}
        #WsRowValue {{ font-weight: 700; }}
        #WsCard {{ background: {t['panel']}; border: 1px solid {t['line']}; border-radius: 18px; }}
        #WsGhost {{ background: transparent; color: {t['text']}; border: 1px solid {t['line']};
                    border-radius: 10px; padding: 9px 16px; font-weight: 600; }}
        #WsAccent, #WsStart {{ background: {t['accent']}; color: {t['on']}; border: 0;
                    border-radius: 11px; padding: 10px 16px; font-weight: 800; }}
        #WsStart {{ padding: 16px; font-size: 16px; }}
        #WsStart:disabled {{ background: {t['card']}; color: {t['muted']}; }}
        #WsStart[danger="true"] {{ background: {t['redbtn']}; color: #FFFFFF; }}
        #WsSwatch {{ border-radius: 13px; border: 2px solid {t['muted']}; background: {t['card']}; }}
        #WsSwatch:checked {{ border: 3px solid {t['accent']}; }}
        #WsTab {{ background: {t['card']}; color: {t['text']}; border: 0; border-radius: 11px;
                  padding: 12px 16px; font-weight: 700; }}
        #WsTab:checked {{ background: {t['accent']}; color: {t['on']}; }}
        #WsOp {{ background: {t['card']}; color: {t['text']}; border: 2px solid transparent;
                 border-radius: 12px; text-align: left; }}
        #WsOp[danger="true"] {{ background: {t['panel']}; }}
        #WsOp[selected="true"] {{ background: {t['sel']}; border: 2px solid {t['accent']}; }}
        #WsOp:disabled {{ color: {t['muted']}; }}
        #WsOpName {{ font-size: 15px; font-weight: 700; }}
        #WsOpTag {{ font-size: 12px; font-weight: 600; }}
        #WsOpTag[level="good"] {{ color: {t['good']}; }}
        #WsOpTag[level="warn"] {{ color: {t['warn']}; }}
        #WsOpTag[level="red"] {{ color: {t['red']}; }}
        #WsOpTag[level="muted"] {{ color: {t['muted']}; }}
        #WsConfirm {{ color: {t['text']}; }}
        #WsConsoleWrap {{ background: {t['con']}; border-top: 1px solid {t['line']}; }}
        """
