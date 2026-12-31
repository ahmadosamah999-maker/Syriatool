"""Syriatool "Indigo Nebula" theme: a modern dark redesign — indigo accent,
pill tabs, rounded cards, accent-bar operation rows; Segoe UI typography.

Three themes share one source: "blue" is this base verbatim; "black" and "light"
are generated from it by a deterministic per-colour transform (no second
stylesheet to drift).
"""

import colorsys
import re

# --- Indigo Nebula palette --------------------------------------------------
_BG_DARK = "#0b0f1a"     # app background (deep slate)
_TOPBAR = "#0d1222"      # header / rails
_DOCK = "#141b2e"        # side dock panels
_CARD = "#192138"        # cards / group boxes
_INPUT = "#0a0f1c"       # inputs / consoles
_BORDER = "#283457"      # standard border
_BORDER_HI = "#3b4c7a"   # emphasised border
_ACCENT = "#6366f1"      # indigo (primary accent)
_ACCENT_HI = "#a5b4fc"   # bright indigo (highlights / text-on-dark)
_ACCENT_DEEP = "#4f46e5" # pressed / deep indigo
_GREEN = "#16a34a"       # signature "go" / Start
_GREEN_HOVER = "#15803d"
_RED = "#dc2626"
_RED_HOVER = "#b91c1c"
_TEXT = "#e5e9f5"
_MUTED = "#9aa6c4"


def _down(top: str, bottom: str) -> str:
    return f"qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bottom})"


_BASE = f"""
* {{ font-family: "Segoe UI", "Tahoma", "Noto Sans Arabic", sans-serif; font-size: 10pt; color: {_TEXT}; }}
QMainWindow, QDialog, #Body {{ background-color: {_BG_DARK}; }}
QLabel, QCheckBox, QRadioButton {{ background: transparent; }}

/* Top Bar */
#Header {{ background-color: {_down('#111733', _TOPBAR)}; border-bottom: 1px solid {_BORDER}; }}
#Header QLabel {{ color: #f4f6fd; }}
#Header #AppName {{ font-size: 14pt; font-weight: 800; color: {_ACCENT_HI}; }}
#Header #VersionPill {{
    background-color: #1b2545; color: {_ACCENT_HI}; border: 1px solid {_BORDER_HI};
    border-radius: 9px; padding: 2px 9px; font-size: 8.5pt; font-weight: 700;
}}
#Header #Ready {{
    background-color: #0f2a1d; color: #4ade80; border: 1px solid #166534;
    border-radius: 12px; padding: 3px 13px; font-weight: 700; font-size: 9pt;
}}
#Header #Ready[busy="true"] {{
    background-color: #3b2a0c; color: #facc15; border-color: #a16207;
}}

/* Brand Isolation Strip */
#Brands {{ background-color: #0f1526; border-bottom: 1px solid {_BORDER}; }}

/* Tabs: Brands, Chips, Operations — pill shaped */
#BrandTab, #ChipTab, #OperationTab {{
    background-color: #161e34; color: #c3cbe4; border: 1px solid {_BORDER};
    border-radius: 13px; padding: 5px 10px; font-size: 9.5pt; font-weight: 600;
}}
#BrandTab {{ min-height: 26px; padding: 4px 10px; }}
#ChipTab {{ min-height: 24px; padding: 4px 12px; }}
#OperationTab {{ min-height: 26px; padding: 5px 11px; }}
#BrandTab:hover, #ChipTab:hover, #OperationTab:hover {{
    background-color: #1f2a49; border-color: {_ACCENT_HI}; color: #ffffff;
}}
#BrandTab:checked, #ChipTab:checked, #OperationTab:checked {{
    background-color: {_down(_ACCENT, _ACCENT_DEEP)}; color: #ffffff; border-color: {_ACCENT_HI};
}}

/* Splitter & Dock Panels */
QSplitter::handle {{ background-color: #1b2340; }}
#Connection, #Panel {{ background-color: {_DOCK}; border: 1px solid {_BORDER}; border-radius: 10px; }}
#Panel > QWidget {{ background-color: {_DOCK}; }}
#BoxTitle {{
    background-color: {_TOPBAR}; color: {_ACCENT_HI}; font-size: 10.5pt; font-weight: 700;
    padding: 7px 12px; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 10px; border-top-right-radius: 10px;
}}
#Controls {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 10px;
    margin: 0 4px;
}}
#Device {{
    background-color: {_INPUT}; color: #f1f5f9; border: 1px solid {_BORDER_HI};
    border-radius: 8px; padding: 6px 8px; font-weight: 700; font-size: 9.5pt;
}}
#WorkIdle {{ background: transparent; }}
#ConnectTitle {{ font-size: 13pt; font-weight: 700; color: #4ade80; }}
#ConnectSteps {{ font-size: 9.5pt; color: {_MUTED}; }}
#WorkLog {{
    background-color: #070b14; color: #e5e9f5; border: 1px solid {_BORDER};
    border-radius: 8px; margin: 0 4px; font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 9.5pt;
}}
#Connection > QProgressBar {{ margin: 0 4px; }}
#Auto {{
    background-color: #1e2a57; color: #e0e7ff; border: 1px solid {_ACCENT};
    border-radius: 9px; padding: 4px 10px; font-weight: 700; font-size: 9pt;
}}

#PageTitle {{ font-size: 11pt; font-weight: 700; color: #f4f6fd; }}
QLabel#SectionSubTitle {{ font-size: 10pt; font-weight: 700; color: {_ACCENT_HI}; }}
QLabel#MutedHint {{ font-size: 9pt; color: {_MUTED}; }}

/* Standard Buttons */
QPushButton {{
    background-color: #212c49; color: #f4f6fd; border: 1px solid {_BORDER_HI};
    border-radius: 8px; padding: 6px 12px; font-weight: 600;
}}
QPushButton:hover {{ background-color: #2a3864; border-color: {_ACCENT_HI}; }}
QPushButton:focus {{ border: 1px solid {_ACCENT_HI}; }}
QPushButton:disabled {{ background-color: #141a2b; color: #566089; border-color: #1e2742; }}
QPushButton#Filter:checked {{ background-color: {_ACCENT}; color: #ffffff; border-color: {_ACCENT_HI}; }}

/* Brand Header Card & Sub-Branch Segmented Tabs */
#BrandCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 10px;
}}
#ReadinessCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 10px;
}}
#ReadinessCard[state="ready"] {{ border-left: 4px solid #22c55e; background-color: #11221a; }}
#ReadinessCard[state="warn"] {{ border-left: 4px solid #eab308; background-color: #241e0d; }}
#ReadinessCard[state="missing"] {{ border-left: 4px solid #ef4444; background-color: #261317; }}
#SubTabBar {{
    background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 10px;
}}
QPushButton#SubTab {{
    background-color: transparent; color: {_MUTED}; border: 1px solid transparent;
    border-radius: 8px; padding: 5px 13px; font-size: 9.5pt; font-weight: 600;
}}
QPushButton#SubTab:hover {{ background-color: #1a2440; color: #ffffff; }}
QPushButton#SubTab:checked {{
    background-color: {_ACCENT}; color: #ffffff; border-color: {_ACCENT_HI};
}}

/* Pure radio operation list — accent bar on the selected row */
QRadioButton[opTile="true"] {{
    background-color: transparent;
    color: #c3cbe4;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 8px;
    padding: 6px 10px;
    spacing: 9px;
    font-size: 10pt;
    font-weight: 400;
}}
QRadioButton[opTile="true"]:hover {{
    background-color: #1a2440;
    color: #ffffff;
}}
QRadioButton[opTile="true"]:checked {{
    background-color: #1b2347;
    border-color: {_ACCENT};
    border-left: 3px solid {_ACCENT_HI};
    color: #ffffff;
    font-weight: 600;
}}
QRadioButton[opTile="true"]:disabled {{
    color: #525c80;
}}
QRadioButton[opTile="true"]::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 8px;
    border: 2px solid #55628a;
    background-color: {_INPUT};
}}
QRadioButton[opTile="true"]::indicator:hover {{
    border-color: {_ACCENT_HI};
}}
QRadioButton[opTile="true"]::indicator:checked {{
    border: 2px solid {_ACCENT_HI};
    background-color: {_ACCENT};
}}
QRadioButton[opTile="true"][opDanger="true"]::indicator {{
    border-color: #7f3d44;
}}
QRadioButton[opTile="true"][opDanger="true"]:checked {{
    background-color: #2b161e;
    border-color: #7f2933;
    border-left: 3px solid #f87171;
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

/* Action Footer & signature green Start button */
#StartBar {{
    background-color: {_CARD}; border: 1px solid {_BORDER_HI}; border-radius: 10px;
}}
#SelectedOpBadge {{
    color: {_ACCENT_HI}; font-weight: 600; font-size: 9.5pt; padding: 2px 6px;
}}
QPushButton#StartBtn {{
    background-color: {_GREEN}; border: 1px solid #22c55e; color: #ffffff;
    font-size: 10.5pt; font-weight: 700; padding: 8px 28px; min-width: 145px; border-radius: 9px;
}}
QPushButton#StartBtn:hover {{ background-color: {_GREEN_HOVER}; }}
QPushButton#StartBtn:disabled {{
    background-color: #16261e; color: #4e6b5c; border-color: #1e3529;
}}

/* Live 5-Stage Pipeline Bar */
#PipelineBar {{ background-color: {_TOPBAR}; border: 1px solid {_BORDER}; border-radius: 9px; }}
QLabel#StagePill {{
    background-color: #182138; color: {_MUTED}; border: 1px solid #263355;
    border-radius: 9px; padding: 3px 7px; font-size: 8.5pt; font-weight: 600;
}}
QLabel#StagePill[stage="active"] {{ background-color: {_ACCENT}; color: #ffffff; border-color: {_ACCENT_HI}; }}
QLabel#StagePill[stage="done"] {{ background-color: #15803d; color: #ffffff; border-color: #4ade80; }}
QLabel#StagePill[stage="error"] {{ background-color: {_RED_HOVER}; color: #ffffff; border-color: #f87171; }}

#PreflightCard {{
    background-color: #1a2347; color: #c7d2fe; border: 1px solid {_ACCENT};
    border-radius: 9px; padding: 7px 10px; font-weight: 600; font-size: 9.5pt;
}}

QPushButton#Primary {{
    background-color: {_down('#2a3a6b', '#1e2a57')}; color: #eef2ff; border: 1px solid {_ACCENT};
    font-weight: 600;
}}
QPushButton#Primary:hover {{ background-color: {_ACCENT_DEEP}; }}
QPushButton#Danger {{
    background-color: {_RED}; color: #ffffff; border: 1px solid #ef4444;
    font-weight: 700;
}}
QPushButton#Danger:hover {{ background-color: {_RED_HOVER}; }}
QPushButton#Primary:disabled {{ background-color: #162036; color: #525f85; border-color: #1f2b49; }}
QPushButton#Danger:disabled {{ background-color: #2c161a; color: #7f4348; border-color: #3f1d22; }}
QPushButton#Quiet {{
    background-color: transparent; color: #c3cbe4; border: 1px solid #2c3858;
    padding: 5px 10px; font-size: 9pt; border-radius: 8px;
}}
QPushButton#Quiet:hover {{ background-color: #1a2440; color: #ffffff; border-color: {_ACCENT_HI}; }}

QLabel#Danger {{ color: #f87171; font-weight: 700; }}

/* Console & DIAG Codes Dock */
#Console {{ background-color: #070b14; border: 1px solid {_BORDER}; border-radius: 10px; }}
#ConsoleHead {{
    background-color: {_TOPBAR}; border-bottom: 1px solid {_BORDER};
    border-top-left-radius: 9px; border-top-right-radius: 9px;
}}
#ConsoleTitle {{ color: {_ACCENT_HI}; font-weight: 700; font-size: 9.5pt; }}
#ConsoleView {{
    background-color: #070b14; color: #e5e9f5; border: none; border-radius: 0;
    font-family: "Consolas", "DejaVu Sans Mono", monospace; font-size: 9.5pt;
}}
#DiagCard {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 9px;
}}
#Ask {{ background-color: #2c2008; border-top: 2px solid #eab308; }}
#Ask QLabel {{ color: #fef08a; font-weight: 700; }}

/* Inputs, Lists & Tables */
QListWidget, QTableWidget, QPlainTextEdit, QComboBox, QLineEdit {{
    background-color: {_INPUT}; color: #f1f5f9; border: 1px solid {_BORDER_HI};
    border-radius: 8px; padding: 5px 7px;
}}
QLineEdit:focus, QComboBox:focus {{ border-color: {_ACCENT_HI}; }}
QListWidget::item {{ padding: 4px; }}
QListWidget::item:selected {{ background-color: {_ACCENT_DEEP}; color: #ffffff; }}
QTableWidget {{ gridline-color: #1e293b; }}
QHeaderView::section {{
    background-color: {_CARD}; color: {_ACCENT_HI}; border: 1px solid {_BORDER};
    padding: 4px 6px; font-weight: 700; font-size: 9pt;
}}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{
    background-color: {_DOCK}; color: #f1f5f9; selection-background-color: {_ACCENT};
}}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}

/* GroupBox card */
QGroupBox {{
    background-color: {_CARD}; border: 1px solid {_BORDER}; border-radius: 10px;
    margin-top: 11px; padding: 14px 8px 8px 8px; font-weight: 700; font-size: 9.5pt; color: {_ACCENT_HI};
}}
QGroupBox QLabel {{ font-weight: 400; color: {_TEXT}; }}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left; left: 10px;
    padding: 1px 8px; background-color: {_BG_DARK}; color: {_ACCENT_HI};
    border: 1px solid {_BORDER}; border-radius: 8px;
}}

#Auto::indicator {{
    width: 13px; height: 13px; border: 2px solid {_ACCENT_HI}; border-radius: 4px;
    background: {_INPUT};
}}
#Auto::indicator:checked {{ background: #22c55e; border-color: #4ade80; }}
QCheckBox::indicator {{
    width: 14px; height: 14px; border: 2px solid #4a5578; border-radius: 4px;
    background: {_INPUT};
}}
QCheckBox::indicator:checked {{ background: {_ACCENT}; border-color: {_ACCENT_HI}; }}

QProgressBar {{
    border: 1px solid {_BORDER}; border-radius: 8px; background-color: {_INPUT};
    color: #ffffff; text-align: center; min-height: 16px; font-weight: 700; font-size: 8.5pt;
}}
QProgressBar::chunk {{ background-color: {_down(_ACCENT_HI, _ACCENT)}; border-radius: 7px; }}

QCheckBox {{ padding: 2px; spacing: 7px; }}
QLabel a {{ color: {_ACCENT_HI}; }}
QStatusBar {{ background-color: {_TOPBAR}; border-top: 1px solid {_BORDER}; }}
QStatusBar, QStatusBar QLabel {{ color: {_MUTED}; font-size: 8.5pt; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #313c5f; border-radius: 5px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {_ACCENT}; }}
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
