"""Exact DFT Pro Dark Obsidian theme: Segoe UI 10pt typography, pure radio operation lists & zero overlap.

Three themes share one source: "blue" is this base verbatim; "black" and "light" are
generated from it by a deterministic per-colour transform (no second stylesheet to drift).
"""

import colorsys
import re

_BG_DARK = "#0f141b"
_TOPBAR = "#0a0e14"
_DOCK = "#131922"
_CARD = "#161d27"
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


_BASE = f"""
* {{ font-family: "Segoe UI", "Tahoma", "Noto Sans Arabic", sans-serif; font-size: 10pt; color: {_TEXT}; }}
QMainWindow, QDialog, #Body {{ background-color: {_BG_DARK}; }}
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}

/* Top Bar (Exact DFT Pro Style) */
#Header {{ background-color: {_TOPBAR}; border-bottom: 1px solid #1e293b; }}
#Header QLabel {{ color: #f8fafc; }}
#Header #AppName {{ font-size: 13pt; font-weight: 700; color: {_CYAN_BRIGHT}; }}
#Header #VersionPill {{
    background-color: #1e293b; color: #7dd3fc; border: 1px solid #334155;
    border-radius: 4px; padding: 2px 7px; font-size: 8.5pt; font-weight: 700;
}}
#Header #Ready {{
    background-color: #132a1e; color: #4ade80; border: 1px solid #166534;
    border-radius: 10px; padding: 3px 11px; font-weight: 700; font-size: 9pt;
}}
#Header #Ready[busy="true"] {{
    background-color: #3b2a0c; color: #facc15; border-color: #a16207;
}}

/* Brand Isolation Strip */
#Brands {{ background-color: #111824; border-bottom: 1px solid {_BORDER}; }}

/* Tabs: Brands, Chips, Operations */
#BrandTab, #ChipTab, #OperationTab {{
    background-color: #18202c; color: #cbd5e1; border: 1px solid {_BORDER};
    border-radius: 4px; padding: 5px 6px; font-size: 9.5pt; font-weight: 600;
}}
#BrandTab {{ min-height: 26px; padding: 4px 6px; }}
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
#Connection, #Panel {{ background-color: {_DOCK}; border: 1px solid {_BORDER}; border-radius: 5px; }}
#Panel > QWidget {{ background-color: {_DOCK}; }}
#BoxTitle {{
    background-color: {_TOPBAR}; color: {_CYAN_BRIGHT}; font-size: 10.5pt; font-weight: 700;
    padding: 6px 10px; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 5px; border-top-right-radius: 5px;
}}
#Controls {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 5px;
    margin: 0 4px;
}}
#Device {{
    background-color: {_INPUT}; color: #f1f5f9; border: 1px solid {_BORDER_HI};
    border-radius: 4px; padding: 5px 6px; font-weight: 700; font-size: 9.5pt;
}}
#WorkIdle {{ background: transparent; }}
#ConnectTitle {{ font-size: 13pt; font-weight: 700; color: #4ade80; }}
#ConnectSteps {{ font-size: 9.5pt; color: {_MUTED}; }}
#WorkLog {{
    background-color: #090d12; color: #e2e8f0; border: 1px solid #1e293b;
    border-radius: 4px; margin: 0 4px; font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 9.5pt;
}}
#Connection > QProgressBar {{ margin: 0 4px; }}
#Auto {{
    background-color: #1e3a5f; color: #e0f2fe; border: 1px solid {_CYAN};
    border-radius: 4px; padding: 4px 8px; font-weight: 700; font-size: 9pt;
}}

#PageTitle {{ font-size: 11pt; font-weight: 700; color: #f8fafc; }}
QLabel#SectionSubTitle {{ font-size: 10pt; font-weight: 700; color: {_CYAN_BRIGHT}; }}
QLabel#MutedHint {{ font-size: 9pt; color: {_MUTED}; }}

/* Standard Buttons */
QPushButton {{
    background-color: #243042; color: #f8fafc; border: 1px solid #334155;
    border-radius: 4px; padding: 5px 10px; font-weight: 600;
}}
QPushButton:hover {{ background-color: #334155; border-color: {_CYAN_BRIGHT}; }}
QPushButton:focus {{ border: 1px solid #f59e0b; }}
QPushButton:disabled {{ background-color: #161c25; color: #526075; border-color: #1e293b; }}
QPushButton#Filter:checked {{ background-color: {_CYAN}; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}

/* Brand Header Card & Sub-Branch Segmented Tabs */
#BrandCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 5px;
}}
#ReadinessCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 5px;
}}
#ReadinessCard[state="ready"] {{ border-left: 4px solid #22c55e; background-color: #11221a; }}
#ReadinessCard[state="warn"] {{ border-left: 4px solid #eab308; background-color: #241e0d; }}
#ReadinessCard[state="missing"] {{ border-left: 4px solid #ef4444; background-color: #261317; }}
#SubTabBar {{
    background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 4px;
}}
QPushButton#SubTab {{
    background-color: transparent; color: {_MUTED}; border: 1px solid transparent;
    border-radius: 4px; padding: 5px 11px; font-size: 9.5pt; font-weight: 600;
}}
QPushButton#SubTab:hover {{ background-color: #1a2331; color: #ffffff; }}
QPushButton#SubTab:checked {{
    background-color: #1e293b; color: {_CYAN_BRIGHT};
    border-bottom: 2px solid {_CYAN_BRIGHT};
}}

/* EXACT DFT PRO PURE RADIO OPERATION LIST (Operation Name + Radio Circle ONLY!) */
QRadioButton[opTile="true"] {{
    background-color: transparent;
    color: #cbd5e1;
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 5px 8px;
    spacing: 9px;
    font-size: 10pt;
    font-weight: 400;
}}
QRadioButton[opTile="true"]:hover {{
    background-color: #1d2736;
    color: #ffffff;
}}
QRadioButton[opTile="true"]:checked {{
    background-color: #12263b;
    border-color: #1d4e78;
    color: #ffffff;
    font-weight: 600;
}}
QRadioButton[opTile="true"]:disabled {{
    color: #4d5c72;
}}
QRadioButton[opTile="true"]::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 8px;
    border: 2px solid #52637a;
    background-color: {_INPUT};
}}
QRadioButton[opTile="true"]::indicator:hover {{
    border-color: {_CYAN_BRIGHT};
}}
QRadioButton[opTile="true"]::indicator:checked {{
    border: 2px solid {_CYAN_BRIGHT};
    background-color: {_CYAN};
}}
QRadioButton[opTile="true"][opDanger="true"]::indicator {{
    border-color: #7f3d44;
}}
QRadioButton[opTile="true"][opDanger="true"]:checked {{
    background-color: #2b161e;
    border-color: #7f2933;
    color: #ffffff;
}}
QRadioButton[opTile="true"][opDanger="true"]::indicator:checked {{
    border: 2px solid #f87171;
    background-color: {_RED};
}}
QRadioButton[opTile="true"]::indicator:disabled {{
    border-color: #283344;
    background-color: #11161f;
}}

/* DFT Pro Action Footer & Signature Green Start Button */
#StartBar {{
    background-color: {_CARD}; border: 1px solid {_BORDER_HI}; border-radius: 5px;
}}
#SelectedOpBadge {{
    color: #7dd3fc; font-weight: 600; font-size: 9.5pt; padding: 2px 6px;
}}
QPushButton#StartBtn {{
    background-color: {_GREEN}; border: 1px solid #22c55e; color: #ffffff;
    font-size: 10.5pt; font-weight: 700; padding: 7px 26px; min-width: 145px; border-radius: 4px;
}}
QPushButton#StartBtn:hover {{ background-color: {_GREEN_HOVER}; }}
QPushButton#StartBtn:disabled {{
    background-color: #16261e; color: #4e6b5c; border-color: #1e3529;
}}

/* Live 5-Stage Pipeline Bar */
#PipelineBar {{ background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 4px; }}
QLabel#StagePill {{
    background-color: #182232; color: #94a3b8; border: 1px solid #263449;
    border-radius: 4px; padding: 3px 4px; font-size: 8.5pt; font-weight: 600;
}}
QLabel#StagePill[stage="active"] {{ background-color: {_CYAN}; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}
QLabel#StagePill[stage="done"] {{ background-color: #15803d; color: #ffffff; border-color: #4ade80; }}
QLabel#StagePill[stage="error"] {{ background-color: {_RED_HOVER}; color: #ffffff; border-color: #f87171; }}

#PreflightCard {{
    background-color: #12253a; color: #bae6fd; border: 1px solid #0284c7;
    border-radius: 4px; padding: 6px 9px; font-weight: 600; font-size: 9.5pt;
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
    padding: 4px 9px; font-size: 9pt;
}}
QPushButton#Quiet:hover {{ background-color: #1e293b; color: #ffffff; border-color: {_CYAN_BRIGHT}; }}

QLabel#Danger {{ color: #f87171; font-weight: 700; }}

/* Console & Dial DIAG Codes Dock */
#Console {{ background-color: #090d12; border: 1px solid {_BORDER}; border-radius: 5px; }}
#ConsoleHead {{
    background-color: {_TOPBAR}; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 4px; border-top-right-radius: 4px;
}}
#ConsoleTitle {{ color: {_CYAN_BRIGHT}; font-weight: 700; font-size: 9.5pt; }}
#ConsoleView {{
    background-color: #090d12; color: #e2e8f0; border: none; border-radius: 0;
    font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 9.5pt;
}}
#DiagCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 4px;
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
    padding: 4px 6px; font-weight: 700; font-size: 9pt;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {_DOCK}; color: #f1f5f9; selection-background-color: {_CYAN};
}}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}

/* Zero-Overlap Dark GroupBox (DFT Pro Card Header) */
QGroupBox {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 5px;
    margin-top: 11px; padding: 14px 8px 8px 8px; font-weight: 700; font-size: 9.5pt; color: {_CYAN_BRIGHT};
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
    color: #ffffff; text-align: center; min-height: 16px; font-weight: 700; font-size: 8.5pt;
}}
QProgressBar::chunk {{ background-color: #0ea5e9; border-radius: 3px; }}

QCheckBox {{ padding: 2px; spacing: 7px; }}
QLabel a {{ color: {_CYAN_BRIGHT}; }}
QStatusBar {{ background-color: {_TOPBAR}; border-top: 1px solid {_BORDER}; }}
QStatusBar, QStatusBar QLabel {{ color: #94a3b8; font-size: 8.5pt; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #334155; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #475569; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""

THEMES = ("blue", "black", "light")
_HEX = re.compile(r"#([0-9a-fA-F]{6})")


def _shift(hex6: str, theme: str) -> str:
    """Transform one #rrggbb for the chosen theme; 'blue' returns it unchanged."""
    r = int(hex6[0:2], 16) / 255
    g = int(hex6[2:4], 16) / 255
    b = int(hex6[4:6], 16) / 255
    h, lightness, s = colorsys.rgb_to_hls(r, g, b)
    if theme == "light":
        lightness = 1.0 - lightness          # invert: dark panels -> light, light text -> dark
    elif theme == "black":
        if lightness < 0.35:                 # push only dark backgrounds toward pure black
            lightness *= 0.40
    # 'blue' (default): no change
    lightness = min(1.0, max(0.0, lightness))
    nr, ng, nb = colorsys.hls_to_rgb(h, lightness, s)
    return "#%02x%02x%02x" % (round(nr * 255), round(ng * 255), round(nb * 255))


def stylesheet(theme: str = "blue") -> str:
    """The full app stylesheet for the given theme (blue | black | light)."""
    if theme not in THEMES or theme == "blue":
        return _BASE
    return _HEX.sub(lambda m: _shift(m.group(1), theme), _BASE)


# Backward-compatible default (blue), kept for existing imports.
STYLESHEET = _BASE

RTL_EXTRA = "QGroupBox::title { subcontrol-position: top right; right: 10px; left: auto; }"
