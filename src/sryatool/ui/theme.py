"""DFT Pro Dark Obsidian theme for SryaTool: crisp contrast, zero overlap, minimal margins."""

_BG_DARK = "#0f141b"
_TOPBAR = "#0a0e14"
_DOCK = "#131922"
_CARD = "#161d27"
_CARD_ALT = "#1a2331"
_INPUT = "#0c1118"
_BORDER = "#243042"
_BORDER_HI = "#33445c"
_CYAN = "#0284c7"
_CYAN_BRIGHT = "#38bdf8"
_GREEN = "#16a34a"
_GREEN_HOVER = "#15803d"
_RED = "#dc2626"
_RED_HOVER = "#b91c1c"
_TEXT = "#e2e8f0"
_MUTED = "#94a3b8"


def _down(top: str, bottom: str) -> str:
    return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bottom})"


STYLESHEET = f"""
* {{ font-family: "Segoe UI", "Tahoma", sans-serif; font-size: 13px; color: {_TEXT}; }}
QMainWindow, QDialog, #Body {{ background-color: {_BG_DARK}; }}
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}

/* Top Bar (DFT Pro) */
#Header {{ background-color: {_TOPBAR}; border-bottom: 1px solid #1e293b; }}
#Header QLabel {{ color: #f8fafc; }}
#Header #AppName {{ font-size: 18px; font-weight: 800; color: {_CYAN_BRIGHT}; }}
#Header #VersionPill {{
    background-color: #1e293b; color: #7dd3fc; border: 1px solid #334155;
    border-radius: 4px; padding: 2px 7px; font-size: 11px; font-weight: 700;
}}
#Header #Ready {{
    background-color: #132a1e; color: #4ade80; border: 1px solid #166534;
    border-radius: 10px; padding: 3px 10px; font-weight: 700; font-size: 12px;
}}
#Header #Ready[busy="true"] {{
    background-color: #3b2a0c; color: #facc15; border-color: #a16207;
}}

/* Brand Isolation Strip */
#Brands {{ background-color: #111824; border-bottom: 1px solid {_BORDER}; }}

/* Tabs: Brands, Chips, Operations */
#BrandTab, #ChipTab, #OperationTab {{
    background-color: #18202c; color: #cbd5e1; border: 1px solid {_BORDER};
    border-radius: 5px; padding: 5px 6px; font-size: 12px; font-weight: 600;
}}
#BrandTab {{ min-height: 26px; padding: 4px 5px; }}
#ChipTab {{ min-height: 24px; padding: 4px 8px; }}
#OperationTab {{
    min-height: 26px; padding: 5px 7px;
    border-bottom-left-radius: 0; border-bottom-right-radius: 0;
}}
#BrandTab:hover, #ChipTab:hover, #OperationTab:hover {{
    background-color: #222d3d; border-color: {_CYAN_BRIGHT}; color: #ffffff;
}}
#BrandTab:checked, #ChipTab:checked, #OperationTab:checked {{
    background-color: {_CYAN}; color: #ffffff; border-color: #0ea5e9;
}}

/* Splitter & Dock Panels */
QSplitter::handle {{ background-color: #1e293b; }}
#Connection, #Panel {{ background-color: {_DOCK}; border: 1px solid {_BORDER}; border-radius: 6px; }}
#Panel > QWidget {{ background-color: {_DOCK}; }}
#BoxTitle {{
    background-color: {_TOPBAR}; color: {_CYAN_BRIGHT}; font-size: 14px; font-weight: 700;
    padding: 6px 10px; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 5px; border-top-right-radius: 5px;
}}
#Controls {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 6px;
    margin: 0 4px;
}}
#Device {{
    background-color: {_INPUT}; color: #f1f5f9; border: 1px solid {_BORDER_HI};
    border-radius: 4px; padding: 5px 6px; font-weight: 700; font-size: 12px;
}}
#WorkIdle {{ background: transparent; }}
#ConnectTitle {{ font-size: 18px; font-weight: 700; color: #4ade80; }}
#ConnectSteps {{ font-size: 13px; color: {_MUTED}; }}
#WorkLog {{
    background-color: #090d12; color: #e2e8f0; border: 1px solid #1e293b;
    border-radius: 5px; margin: 0 4px; font-family: "Consolas", "Segoe UI", monospace; font-size: 12px;
}}
#Connection > QProgressBar {{ margin: 0 4px; }}
#Auto {{
    background-color: #1e3a5f; color: #e0f2fe; border: 1px solid {_CYAN};
    border-radius: 4px; padding: 4px 8px; font-weight: 700; font-size: 12px;
}}

#PageTitle {{ font-size: 15px; font-weight: 700; color: #f8fafc; }}
QLabel#SectionSubTitle {{ font-size: 13px; font-weight: 700; color: {_CYAN_BRIGHT}; }}
QLabel#MutedHint {{ font-size: 11.5px; color: {_MUTED}; }}

/* Standard Buttons */
QPushButton {{
    background-color: #243042; color: #f8fafc; border: 1px solid #334155;
    border-radius: 5px; padding: 5px 10px; font-weight: 600;
}}
QPushButton:hover {{ background-color: #334155; border-color: {_CYAN_BRIGHT}; }}
QPushButton:focus {{ border: 1px solid #f59e0b; }}
QPushButton:disabled {{ background-color: #161c25; color: #526075; border-color: #1e293b; }}
QPushButton#Filter:checked {{ background-color: {_CYAN}; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}

/* Brand Header Card & Sub-Branch Segmented Bar */
#BrandCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 6px;
}}
#SubTabBar {{
    background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 5px;
}}
QPushButton#SubTab {{
    background-color: transparent; color: {_MUTED}; border: 1px solid transparent;
    border-radius: 4px; padding: 5px 10px; font-size: 12px; font-weight: 700;
}}
QPushButton#SubTab:hover {{ background-color: #1a2331; color: #ffffff; }}
QPushButton#SubTab:checked {{
    background-color: #1e293b; color: {_CYAN_BRIGHT};
    border-bottom: 2px solid {_CYAN_BRIGHT};
}}

/* DFT Pro Single-Operation Selectable Tiles (Zero Accidental Clicks!) */
QPushButton[opTile="true"] {{
    background-color: {_CARD_ALT}; color: #e2e8f0;
    border: 1px solid #2b3a50; border-radius: 6px;
    padding: 6px 10px; text-align: left; font-weight: 600;
}}
QPushButton[opTile="true"]:hover {{
    background-color: #212e42; border-color: {_CYAN_BRIGHT}; color: #ffffff;
}}
QPushButton[opTile="true"]:checked {{
    background-color: #0d2b45; color: #ffffff;
    border: 2px solid {_CYAN_BRIGHT}; font-weight: 700;
}}
QPushButton[opTile="true"][opDanger="true"] {{
    border-left: 3px solid {_RED};
}}
QPushButton[opTile="true"][opDanger="true"]:checked {{
    background-color: #311722; border: 2px solid #f87171; color: #ffffff;
}}
QPushButton[opTile="true"]:disabled {{
    background-color: #121821; color: #475569; border-color: #1c2534;
}}

/* DFT Pro Action Footer & Signature Green Start Button */
#StartBar {{
    background-color: {_CARD}; border: 1px solid {_BORDER_HI}; border-radius: 6px;
}}
#SelectedOpBadge {{
    color: #7dd3fc; font-weight: 700; font-size: 12.5px; padding: 2px 6px;
}}
QPushButton#StartBtn {{
    background-color: {_GREEN}; border: 1px solid #22c55e; color: #ffffff;
    font-size: 13.5px; font-weight: 800; padding: 7px 22px; border-radius: 5px;
}}
QPushButton#StartBtn:hover {{ background-color: {_GREEN_HOVER}; }}
QPushButton#StartBtn:disabled {{
    background-color: #16261e; color: #4e6b5c; border-color: #1e3529;
}}

/* Live 5-Stage Pipeline Bar */
#PipelineBar {{ background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 5px; }}
QLabel#StagePill {{
    background-color: #182232; color: #94a3b8; border: 1px solid #263449;
    border-radius: 4px; padding: 3px 4px; font-size: 11px; font-weight: 600;
}}
QLabel#StagePill[stage="active"] {{ background-color: {_CYAN}; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}
QLabel#StagePill[stage="done"] {{ background-color: #15803d; color: #ffffff; border-color: #4ade80; }}
QLabel#StagePill[stage="error"] {{ background-color: {_RED_HOVER}; color: #ffffff; border-color: #f87171; }}

#PreflightCard {{
    background-color: #12253a; color: #bae6fd; border: 1px solid #0284c7;
    border-radius: 5px; padding: 6px 9px; font-weight: 600; font-size: 12px;
}}

QPushButton#Primary {{
    background-color: #1e3a5f; color: #f0f9ff; border: 1px solid {_CYAN};
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background-color: #0369a1; }}
QPushButton#Danger {{
    background-color: {_RED}; color: #ffffff; border: 1px solid #ef4444;
    font-weight: 700;
}}
QPushButton#Danger:hover {{ background-color: {_RED_HOVER}; }}
QPushButton#Primary:disabled {{ background-color: #162130; color: #4f647d; border-color: #1e2d40; }}
QPushButton#Danger:disabled {{ background-color: #2c161a; color: #7f4348; border-color: #3f1d22; }}
QPushButton#Quiet {{
    background-color: transparent; color: #cbd5e1; border: 1px solid #2c3a4f;
    padding: 4px 9px; font-size: 12px;
}}
QPushButton#Quiet:hover {{ background-color: #1e293b; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}

QLabel#Danger {{ color: #f87171; font-weight: 700; }}

/* Console & Dial DIAG Codes Dock */
#Console {{ background-color: #090d12; border: 1px solid {_BORDER}; border-radius: 6px; }}
#ConsoleHead {{
    background-color: {_TOPBAR}; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 5px; border-top-right-radius: 5px;
}}
#ConsoleTitle {{ color: {_CYAN_BRIGHT}; font-weight: 700; font-size: 12.5px; }}
#ConsoleView {{
    background-color: #090d12; color: #e2e8f0; border: none; border-radius: 0;
    font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 12px;
}}
#DiagCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 5px;
}}
#Ask {{ background-color: #2c2008; border-top: 2px solid #eab308; }}
#Ask QLabel {{ color: #fef08a; font-weight: 700; }}

/* Inputs, Lists & Tables */
QListWidget, QTableWidget, QPlainTextEdit, QComboBox, QLineEdit {{
    background-color: {_INPUT}; color: #f1f5f9; border: 1px solid {_BORDER_HI};
    border-radius: 4px; padding: 4px 6px;
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {_CYAN_BRIGHT}; }}
QListWidget::item {{ padding: 4px; }}
QListWidget::item:selected {{ background-color: #0c3354; color: #ffffff; }}
QTableWidget {{ gridline-color: #1e293b; }}
QHeaderView::section {{
    background-color: {_CARD}; color: #7dd3fc; border: 1px solid {_BORDER};
    padding: 4px 6px; font-weight: 700; font-size: 12px;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {_DOCK}; color: #f1f5f9; selection-background-color: {_CYAN};
}}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}

/* Zero-Overlap Dark GroupBox */
QGroupBox {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 6px;
    margin-top: 10px; padding: 13px 6px 6px 6px; font-weight: 700; color: {_CYAN_BRIGHT};
}}
QGroupBox QLabel {{ font-weight: 400; color: {_TEXT}; }}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left; left: 10px;
    padding: 1px 8px; background-color: {_BG_DARK}; color: {_CYAN_BRIGHT};
    border: 1px solid {_BORDER}; border-radius: 4px;
}}

#Auto::indicator {{
    width: 13px; height: 13px; border: 2px solid #7dd3fc; border-radius: 3px;
    background: {_INPUT};
}}
#Auto::indicator:checked {{ background: #22c55e; border-color: #4ade80; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border: 2px solid #475569; border-radius: 3px;
    background: {_INPUT};
}}
QCheckBox::indicator:checked {{ background: {_CYAN}; border-color: {_CYAN_BRIGHT}; }}

QProgressBar {{
    border: 1px solid {_BORDER}; border-radius: 4px; background-color: {_INPUT};
    color: #ffffff; text-align: center; min-height: 18px; font-weight: 700; font-size: 11.5px;
}}
QProgressBar::chunk {{ background-color: #0ea5e9; border-radius: 3px; }}

QCheckBox {{ padding: 2px; spacing: 7px; }}
QLabel a {{ color: {_CYAN_BRIGHT}; }}
QStatusBar {{ background-color: {_TOPBAR}; border-top: 1px solid {_BORDER}; }}
QStatusBar, QStatusBar QLabel {{ color: #94a3b8; font-size: 11.5px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #334155; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #475569; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

RTL_EXTRA = (
    "QGroupBox::title { subcontrol-position: top right; right: 10px; left: auto; }"
    "QPushButton[opTile='true'] { text-align: right; }"
    "QPushButton[opTile='true'][opDanger='true'] { border-left: 1px solid #2b3a50; border-right: 3px solid #dc2626; }"
)
