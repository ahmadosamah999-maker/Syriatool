"""One Qt stylesheet for the whole app, in the icon's teal identity."""

# Palette (matches assets/icon.svg)
_TEAL = "#0f8f7d"       # primary actions
_TEAL_DEEP = "#0a4f5c"  # titles, pressed
_TEAL_DARK = "#0c5f68"  # sidebar
_AMBER = "#e8a33d"      # selected-tab accent
_DANGER = "#c0392b"     # flashing and other writes
_BG = "#eef1f2"
_PANEL = "#ffffff"
_TEXT = "#1f2d2f"
_MUTED = "#8aa0a3"
_BORDER = "#d4dcde"

STYLESHEET = f"""
* {{ font-family: "Segoe UI", "Tahoma", sans-serif; font-size: 14px; color: {_TEXT}; }}
QMainWindow, QWidget {{ background: {_BG}; }}
QLabel, #Plain {{ background: transparent; }}

/* Sidebar (sits on the right in RTL) */
#Sidebar {{ background: {_TEAL_DARK}; }}
#Sidebar QPushButton {{
    background: transparent; color: #e9f3f2; border: none; border-radius: 0;
    padding: 13px 20px; font-size: 15px; text-align: right;
    min-width: 125px;  /* room for the longest label in bold, when checked */
}}
#Sidebar QPushButton:hover {{ background: rgba(255, 255, 255, 0.10); }}
#Sidebar QPushButton:checked {{
    background: {_TEAL_DEEP}; color: #ffffff; font-weight: 600;
    border-left: 4px solid {_AMBER};
}}

#PageTitle {{ font-size: 21px; font-weight: 700; color: {_TEAL_DEEP}; padding-bottom: 6px; }}

/* Buttons in the content area */
QPushButton {{
    background: {_PANEL}; border: 1px solid #c3cfd1; border-radius: 8px; padding: 8px 16px;
}}
QPushButton:hover {{ border-color: {_TEAL}; }}
QPushButton:disabled {{ color: {_MUTED}; background: #f1f4f4; border-color: #dde4e5; }}
QPushButton#Filter:checked {{
    background: {_TEAL_DEEP}; color: #ffffff; border-color: {_TEAL_DEEP}; font-weight: 600;
}}
QPushButton#Primary {{ background: {_TEAL}; color: #ffffff; border: none; font-weight: 600; }}
QPushButton#Primary:hover {{ background: #0c7d6d; }}
QPushButton#Primary:disabled {{ background: #a9d3cc; color: #eef7f5; }}
QPushButton#Danger {{ background: {_DANGER}; color: #ffffff; border: none; font-weight: 600; }}
QPushButton#Danger:hover {{ background: #a93226; }}
QPushButton#Danger:disabled {{ background: #e0b4ae; color: #ffffff; }}

QLabel#Danger {{ color: {_DANGER}; font-weight: 600; }}

QListWidget, QTableWidget, QPlainTextEdit, QComboBox, QLineEdit {{
    background: {_PANEL}; border: 1px solid {_BORDER}; border-radius: 8px; padding: 6px;
}}
QListWidget::item {{ padding: 6px; border-radius: 4px; }}
QListWidget::item:selected {{ background: #d8ecea; color: {_TEAL_DEEP}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}

QGroupBox {{
    background: {_PANEL}; border: 1px solid {_BORDER}; border-radius: 10px;
    margin-top: 14px; padding: 14px 12px 12px 12px; font-weight: 600; color: {_TEAL_DEEP};
}}
QGroupBox QLabel {{ background: transparent; font-weight: 400; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top right;
    padding: 0 8px; }}

QProgressBar {{ border: 1px solid {_BORDER}; border-radius: 8px; background: {_PANEL};
    text-align: center; min-height: 20px; }}
QProgressBar::chunk {{ background: {_TEAL}; border-radius: 7px; }}

QCheckBox, QRadioButton {{ padding: 4px; spacing: 8px; }}
/* Drawn here: the native mark is white, so the chosen option looked unmarked. */
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 9px;
    border: 2px solid {_MUTED}; background: {_PANEL}; }}
QRadioButton::indicator:checked {{ border: 5px solid {_TEAL}; width: 8px; height: 8px; }}
QLabel a {{ color: {_TEAL}; }}
QStatusBar, QStatusBar QLabel {{ background: {_TEAL_DEEP}; color: #ffffff; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #c3cfd1; border-radius: 6px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""
