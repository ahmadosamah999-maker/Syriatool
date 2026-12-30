"""One Qt stylesheet for the whole app: navy, blue and silver."""

_NAVY = "#0a2247"
_NAVY_SOFT = "#1d4273"
_BLUE = "#0660bf"
_BLUE_LIGHT = "#0b78da"
_RED = "#be2430"
_BG = "#ced9ec"
_PANEL = "#edf2fc"
_LINE = "#a9bbd8"
_FIELD_LINE = "#94a7c6"
_TEXT = "#10213f"
_MUTED = "#5b6c88"


def _down(top: str, bottom: str) -> str:
    return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bottom})"


_HEAD = _down(_NAVY_SOFT, _NAVY)
_DARK_TAB = _down("#26364f", "#101d32")
_BLUE_FILL = _down(_BLUE_LIGHT, _BLUE)

STYLESHEET = f"""
* {{ font-family: "Segoe UI", "Tahoma", sans-serif; font-size: 14px; color: {_TEXT}; }}
QMainWindow, #Body {{ background: {_BG}; }}
QLabel, QCheckBox {{ background: transparent; }}

#Header {{ background: {_HEAD}; }}
#Header QLabel {{ color: #ffffff; }}
#Header #AppName {{ font-size: 27px; font-weight: 800; color: #edf2fa; }}
#Header #Ready {{ color: #7beb8a; font-weight: 600; }}
#Brands {{ background: {_down("#2b4c7e", "#14305a")}; }}

/* Tabs: brands, chips and operations */
#BrandTab, #ChipTab, #OperationTab {{
    background: {_DARK_TAB}; color: #ffffff; border: 1px solid #3a5278;
    border-radius: 6px; padding: 6px 7px; font-size: 13px; font-weight: 600;
}}
#BrandTab {{ font-size: 13px; padding: 6px 4px; }}
#OperationTab {{ border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
#BrandTab:hover, #ChipTab:hover, #OperationTab:hover {{ border-color: #4ba8ff; }}
#BrandTab:checked, #ChipTab:checked, #OperationTab:checked {{
    background: {_down("#0a78e4", "#055ccb")}; border-color: #4ba8ff;
}}

/* Connection box */
#Connection, #Panel {{ background: {_PANEL}; border: 1px solid {_LINE}; }}
#Connection {{ border-radius: 7px; }}
#Panel > QWidget {{ background: {_PANEL}; }}
#BoxTitle {{ background: {_HEAD}; color: #ffffff; font-size: 17px; font-weight: 600;
    padding: 8px 14px; border-top-left-radius: 7px; border-top-right-radius: 7px; }}
#Controls {{ background: #dfe8f6; border: 1px solid {_LINE}; border-radius: 6px;
    margin: 0 8px; }}
#Device {{ background: #ffffff; border: 1px solid {_FIELD_LINE}; border-radius: 5px;
    padding: 6px; font-weight: 600; }}
#WorkIdle {{ background: transparent; }}
#ConnectTitle {{ font-size: 23px; font-weight: 600; color: #0b7a16; }}
#ConnectSteps {{ font-size: 16px; }}
#WorkLog {{ background: #f7f9fe; border: 1px solid {_LINE}; border-radius: 6px;
    margin: 0 8px; font-size: 15px; }}
#Connection > QProgressBar {{ margin: 0 8px; }}
#Auto {{ background: {_BLUE_FILL}; color: #ffffff; border: 1px solid {_BLUE};
    border-radius: 5px; padding: 7px 12px; font-weight: 600; }}

#PageTitle {{ font-size: 18px; font-weight: 700; color: {_NAVY}; }}

/* Buttons */
QPushButton {{
    background: {_down("#f8fafd", "#d6e0ef")}; border: 1px solid {_FIELD_LINE};
    border-radius: 5px; padding: 7px 14px;
}}
QPushButton:hover {{ border-color: {_BLUE}; }}
QPushButton:focus {{ border: 1px solid #ffb000; }}
QPushButton:disabled {{ color: {_MUTED}; background: #dde5f0; border-color: #bccadd; }}
QPushButton#Filter:checked {{ background: {_NAVY_SOFT}; color: #ffffff; font-weight: 600; }}
#BrandCard {{ background: {_down('#eaf1fc', '#dce7f8')}; border: 1px solid {_LINE}; border-radius: 8px; }}
#PipelineBar {{ background: #0f2442; border: 1px solid #2b4d7c; border-radius: 7px; }}
QLabel#StagePill {{
    background: #1b3559; color: #c9dbf2; border: 1px solid #355885;
    border-radius: 5px; padding: 4px 6px; font-size: 12px; font-weight: 600;
}}
QLabel#StagePill[stage="active"] {{ background: #0a6bd0; color: #ffffff; border-color: #60b8ff; }}
QLabel#StagePill[stage="done"] {{ background: #1c7a43; color: #ffffff; border-color: #5ce08e; }}
QLabel#StagePill[stage="error"] {{ background: #b91c1c; color: #ffffff; border-color: #f87171; }}
#PreflightCard {{
    background: #e6f2ff; color: #0c2c56; border: 1px solid #7ab2ec;
    border-radius: 6px; padding: 7px 10px; font-weight: 600;
}}
QLabel#SectionSubTitle {{ font-size: 15px; font-weight: 700; color: {_NAVY}; }}
QPushButton#SubTab {{
    background: #dce6f5; color: {_NAVY}; border: 1px solid {_FIELD_LINE};
    border-radius: 6px; padding: 6px 10px; font-size: 13px; font-weight: 600;
}}
QPushButton#SubTab:hover {{ border-color: {_BLUE}; background: #eaf2fd; }}
QPushButton#SubTab:checked {{
    background: {_BLUE_FILL}; color: #ffffff; border-color: #0a4ba0;
}}
QPushButton#Primary {{ background: {_BLUE_FILL}; color: #ffffff; border-color: #0a4ba0;
    font-weight: 600; }}
QPushButton#Primary:hover {{ background: {_down("#1a86e6", "#0a6bd0")}; }}
QPushButton#Danger {{ background: {_down("#d93a45", _RED)}; color: #ffffff;
    border-color: #a81d28; font-weight: 600; }}
QPushButton#Danger:hover {{ background: {_RED}; }}
QPushButton#Primary:disabled {{ background: #b9cbe4; color: #46597a; border-color: #a3b7d4; }}
QPushButton#Danger:disabled {{ background: #ebcfd2; color: #7a3a3e; border-color: #dcb6ba; }}
QPushButton#Quiet {{ background: transparent; color: #ffffff; border: 1px solid #3f69a5; }}
QPushButton#Quiet:hover {{ background: #14386f; }}

QLabel#Danger {{ color: {_RED}; font-weight: 600; }}

/* Console */
#Console {{ background: #0d1b31; border: 1px solid {_NAVY}; }}
#ConsoleHead {{ background: {_HEAD}; }}
#ConsoleTitle {{ color: #ffffff; font-weight: 600; }}
#ConsoleView {{ background: #0d1b31; color: #eaf1fb; border: none; border-radius: 0; }}
#Ask {{ background: #fff3d6; border-top: 2px solid #e5a32b; }}
#Ask QLabel {{ color: #4a3200; font-weight: 600; }}

QListWidget, QTableWidget, QPlainTextEdit, QComboBox, QLineEdit {{
    background: #ffffff; border: 1px solid {_FIELD_LINE}; border-radius: 5px; padding: 5px;
}}
QListWidget::item {{ padding: 5px; }}
QListWidget::item:selected {{ background: #d3e5fa; color: {_NAVY}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}

QGroupBox {{
    background: #f7f9fe; border: 1px solid {_LINE}; border-radius: 7px;
    margin-top: 14px; padding: 12px 10px 10px 10px; font-weight: 600; color: {_NAVY};
}}
#Auto::indicator {{ width: 13px; height: 13px; border: 2px solid #ffffff; border-radius: 3px;
    background: transparent; }}
#Auto::indicator:checked {{ background: #7beb8a; }}
QGroupBox QLabel {{ font-weight: 400; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 0 8px; }}

QProgressBar {{ border: 1px solid {_FIELD_LINE}; border-radius: 6px; background: #ffffff;
    text-align: center; min-height: 22px; font-weight: 600; }}
QProgressBar::chunk {{ background: #8fd79b; border-radius: 5px; }}

QCheckBox {{ padding: 4px; spacing: 8px; }}
QLabel a {{ color: {_BLUE}; }}
QStatusBar {{ background: #0c4c9f; }}
QStatusBar, QStatusBar QLabel {{ color: #ffffff; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {_FIELD_LINE}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

RTL_EXTRA = "QGroupBox::title { subcontrol-position: top right; }"
